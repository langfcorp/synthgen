#
# Copyright 2026 Tom Langford
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""Generator.load() wires config into a world, format specs, catalogue, renderer and planner; render() expands a PlannedEvent into event envelopes; render_text() is what a derived event's children read; plan_day() lists a date's events.

Authored by Claude.
"""

import datetime
import hashlib
import struct
from collections import OrderedDict

from . import conf as C
from .formats import load_specs
from .catalogue import load_catalogue
from .log import log as _default_log
from .output import envelope
from .planner import Planner
from .render import Renderer
from .world import World, list_worlds


def stable_index(key):
    digest = hashlib.blake2b(repr(key).encode("utf-8"), digest_size=8).digest()
    return struct.unpack("<Q", digest)[0]


class Generator:
    def __init__(
        self,
        apps_root,
        scale=1.0,
        seed="synthgen",
        apps=None,
        world=None,
        overlay=None,
        only=None,
        log=None,
    ):
        self.apps_root = apps_root
        self.scale = scale
        self.seed = seed
        self.apps = apps
        self.world_id = world

        self.overlay = overlay
        self.only = only
        self.log = log or _default_log

        self.world = None
        self.worlds = None
        self.specs = None
        self.catalogue = None
        self.renderer = None
        self.planner = None
        self.templates = {}
        self.by_identity = {}
        #: Activities planned only so that the ones in `catalogue` can be
        #: derived from them -- the ancestors of an `only` selection. Never
        #: emitted.
        self.hidden = []
        self._parent_text = OrderedDict()

    #: How many parents' rendered text is kept for their children to read.
    #: A chain's children are planned and rendered close behind their parent,
    #: so a few thousand covers a day's worth of roots on a busy world.
    PARENT_TEXT_CACHE = 4096

    def world_index(self):
        world_conf, _, _ = C.load_synthgen(self.apps_root, self.apps)
        return list_worlds(world_conf)

    def load(self):
        merged = C.load_merged(self.apps_root, C.CONF_NAME, self.apps)

        if self.overlay:
            merged.update(self.overlay.get(C.CONF_NAME, {}))

        world_conf, activities_conf, formats_conf = C.partition(merged)

        from . import behaviours

        behaviours.load_plugins(self.apps_root)

        self.worlds = list_worlds(world_conf)
        ids = [w[0] for w in self.worlds]
        if self.world_id is None:
            if len(ids) == 1:
                self.world_id = ids[0]
            elif ids:
                raise ValueError(
                    "no world selected (configured: {}) -- pass --world".format(", ".join(ids))
                )

        self.world = World(world_conf, self.apps_root, self.world_id, seed=self.seed)
        self.specs = load_specs(formats_conf, self.world)
        self.catalogue = load_catalogue(
            activities_conf, self.specs, self.apps_root, self.log, self.world_id, ids
        )
        self.hidden = []
        if self.only is not None:
            wanted = set(self.only)
            kept = [s for s in self.catalogue if s.name in wanted]
            # A derived activity cannot be previewed without its ancestors:
            # keep them in the plan, out of the output.
            ancestors = OrderedDict()
            for source in kept:
                parent = source.parent_activity
                while parent is not None and parent.name not in wanted:
                    ancestors[parent.name] = parent
                    parent = parent.parent_activity
            self.hidden = list(ancestors.values())
            self.catalogue = kept

        self.templates = {}
        self.by_identity = {}
        self._parent_text = OrderedDict()
        for source in [*self.catalogue, *self.hidden]:
            self.templates[source.identity] = source.template_events
            self.by_identity[source.identity] = source

        seen = set()
        for source in self.catalogue:
            spec = source.format
            if spec is None or id(spec) in seen:
                continue
            seen.add(id(spec))
            for message in spec.warnings:
                self.log("WARN", message)

        templates_for_spec = {}
        for source in self.catalogue:
            if source.format is None:
                continue
            templates_for_spec.setdefault(source.format.name, []).extend(
                source.template_events or []
            )

        suspect = {}
        for spec_name, events in templates_for_spec.items():
            spec = self.specs.get(spec_name)
            if spec is None or not events:
                continue
            for binding in spec.tokens:
                if not any(binding.regex.search(e) for e in events):
                    suspect[(spec_name, binding.token)] = (binding.label(), len(events))

        self.renderer = Renderer(self.world, suspect=suspect)
        self.planner = Planner(
            self.world,
            [*self.catalogue, *self.hidden],
            scale=self.scale,
            render_text=self.render_text,
            emit=[s.identity for s in self.catalogue] if self.hidden else None,
        )
        return self

    def _chosen_templates(self, planned):
        variants = self.templates[planned.source]
        if planned.variant == "all":
            return variants
        if isinstance(planned.variant, int):
            return [variants[planned.variant % len(variants)]]
        return [variants[stable_index(planned.key) % len(variants)]]

    def _render_texts(self, planned, quiet=False):
        """[(when, text), ...] for each template this event renders. A
        derived event reads its parent's text and keys its lookups on the
        chain root; a root event renders exactly as it always has."""
        spec = self.by_identity[planned.source].format
        parent_text = self.render_text(planned.parent) if planned.parent is not None else None
        lookup_key = (planned.root.key, 0) if planned.parent is not None else None
        out = []
        for i, template in enumerate(self._chosen_templates(planned)):
            when = planned.when + datetime.timedelta(milliseconds=i * 40)
            text = self.renderer.render(
                spec,
                template,
                when,
                host=planned.host,
                user=planned.user,
                key=(planned.key, i),
                parent_text=parent_text,
                lookup_key=lookup_key,
                quiet=quiet,
            )
            out.append((when, text))
        return out

    def render_text(self, planned):
        """The rendered text of one planned event, as its children see it:
        the templates it renders joined by newlines. Rendered quietly, so an
        audit tracing a child's tokens does not see the parent's, and cached,
        because every child of a parent asks for the same text."""
        cache = self._parent_text
        hit = cache.get(planned.key)
        if hit is not None:
            cache.move_to_end(planned.key)
            return hit
        text = "\n".join(text for _when, text in self._render_texts(planned, quiet=True))
        cache[planned.key] = text
        while len(cache) > self.PARENT_TEXT_CACHE:
            cache.popitem(last=False)
        return text

    def render(self, planned):
        source = self.by_identity[planned.source]
        spec = source.format

        out = []
        for when, text in self._render_texts(planned):
            host_field = self._host_field(spec, planned)
            if spec.emit_lines:
                for line in text.split("\n"):
                    if line.strip():
                        out.append(
                            envelope(
                                line,
                                when,
                                host_field,
                                spec.source,
                                spec.sourcetype,
                                spec.index,
                            )
                        )
            else:
                out.append(
                    envelope(text, when, host_field, spec.source, spec.sourcetype, spec.index)
                )
        return out

    def _host_field(self, spec, planned):
        if spec.host_authoritative and spec.host:
            return spec.host
        if planned.host is not None:
            return planned.host.machinename
        if planned.user is not None and planned.user.home is not None:
            return planned.user.home.machinename
        return spec.host or "synthgen"

    def plan_day(self, day, only=None):
        """The day's emitted events. `only` narrows to a set of identities;
        their ancestors are still planned so derived ones can follow."""
        return [p for p in self.planner.plan_day(day, only=only) if p.source in self.templates]
