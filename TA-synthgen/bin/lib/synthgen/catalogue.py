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
"""Activity wraps one [activity:...] stanza; load_catalogue() resolves its world, format spec, sample, template events and (for a derived activity) its parent, skipping stanzas that are disabled, unscoped or unusable.

Authored by Claude.
"""

import math
import os
import re

from .conf import strip_kind
from .formats import parse_offset
from .render import load_template


def _truthy(value):
    return str(value).strip().lower() in ("1", "true", "yes")


def _float(value, default):
    number = float(value) if value not in (None, "") else default
    if not math.isfinite(number):
        raise ValueError(f"expected a finite number, got {value!r}")
    return number


def _positive_int(value):
    number = int(value)
    if number <= 0:
        raise ValueError(f"expected a positive integer, got {value!r}")
    return number


def _burst(value):
    low, high = map(_positive_int, value.split(","))
    if low > high:
        raise ValueError(f"burst minimum exceeds maximum in {value!r}")
    return low, high


def activity_identity(name, stanza):
    return stanza.get("identity") or strip_kind(name).split(":", 1)[-1]


class Activity:
    def __init__(self, name, identity, app, stanza):
        self.name = name
        self.identity = identity
        self.app = app
        self._raw = stanza

        self.world = stanza.get("world")

        self.behaviour = stanza.get("behaviour")
        self.sample = None
        self.format = None
        self.disabled = _truthy(stanza.get("disabled", "0"))
        self.label = stanza.get("label") or identity

        self.edge = stanza.get("edge")
        self.host_kind = stanza.get("host_kind")
        self.users = stanza.get("users")
        self.cohort = stanza.get("cohort")
        burst = stanza.get("burst")
        self.burst = _burst(burst) if burst else None
        self.only = stanza.get("only")
        self.per_user_hour = _float(stanza.get("per_user_hour"), 1.0)
        self.always_on = _truthy(stanza.get("always_on", "0"))
        self.floor = _float(stanza.get("floor"), 0.0)
        self.host_from_user = _truthy(stanza.get("host_from_user", "1"))
        self.cycle = _positive_int(stanza.get("cycle") or "1800")
        self.all_variants = _truthy(stanza.get("all_variants", "0"))
        self.start = _float(stanza.get("start"), 1.0)
        self.end = _float(stanza.get("end"), 4.0)
        self.per_pass = _positive_int(stanza.get("per_pass") or "1")

        # derived: the activity this one follows. `parent` is the stanza
        # name as written; `parent_activity`, `parent_only` (compiled) and
        # `delay` ((low, high) seconds) are filled in by `_link_parents`.
        self.parent = (stanza.get("parent") or "").strip() or None
        self.parent_activity = None
        self.parent_only = None
        self.delay = None
        self.chance = _float(stanza.get("chance"), 1.0)

        self.template_events = []

    def get(self, key, default=None):
        return self._raw.get(key, default)

    def __repr__(self):
        return f"Activity({self.identity}, {self.behaviour}, {self.label})"


def load_catalogue(activities_conf, specs, apps_root, log, world_id, known_worlds):
    catalogue = []
    template_cache = {}
    identities = {}

    for name, stanza in activities_conf.items():
        if _truthy(stanza.get("disabled", "0")):
            continue

        scoped = strip_kind(name)
        if ":" not in scoped:
            raise ValueError(
                f"activity stanza [{name}] is not scoped to a world "
                f"(expected [activity:<world>:{scoped}]) -- without a world its "
                "identity could collide with a same-named stanza from a "
                "different source pack"
            )

        explicit_world = (stanza.get("world") or "").strip()
        prefix = scoped.split(":", 1)[0]
        if explicit_world:
            resolved_world = explicit_world
        elif prefix in known_worlds:
            resolved_world = prefix
        elif len(known_worlds) == 1:
            resolved_world = known_worlds[0]
        else:
            resolved_world = None

        if resolved_world is None:
            log(
                "WARN",
                "skipping",
                name,
                "(no world: set `world = ` to one of {})".format(", ".join(known_worlds)),
            )
            continue
        if resolved_world not in known_worlds:
            log("WARN", "skipping", name, f"(unknown world {resolved_world!r})")
            continue
        if resolved_world != world_id:
            continue

        identity = activity_identity(name, stanza)
        app = stanza.app

        format_name = stanza.get("format")
        spec = specs.get(format_name) if format_name else None
        if spec is None:
            log("skipping", name, f"(no format stanza {format_name})")
            continue

        if not spec.sample:
            log("skipping", name, f"(no sample on {format_name})")
            continue
        sample_app = spec.sample_app or spec.app or app
        sample_path = os.path.join(apps_root, sample_app, "samples", spec.sample)
        if not os.path.exists(sample_path):
            log("skipping", name, f"(no sample {sample_path})")
            continue

        cache_key = (sample_path, spec.breaker, spec.sampletype)
        if cache_key not in template_cache:
            template_cache[cache_key] = load_template(sample_path, spec.breaker, spec.sampletype)
        events = template_cache[cache_key]

        try:
            activity = Activity(name, identity, app, stanza)
            only = stanza.get("only")
            if only:
                pattern = re.compile(only)
                events = [e for e in events if pattern.search(e)]
        except (ValueError, re.error) as exc:
            log("WARN", "skipping", name, f"(invalid activity settings: {exc})")
            continue
        if not events:
            log(
                "skipping",
                name,
                "(no template events%s)" % (" matching `only`" if only else ""),
            )
            continue

        if identity in identities:
            raise ValueError(
                f"duplicate activity identity {identity!r} in world {world_id!r}: "
                f"[{identities[identity]}] and [{name}]"
            )
        identities[identity] = name
        activity.world = resolved_world
        activity.format = spec
        activity.sample = spec.sample
        activity.template_events = events
        catalogue.append(activity)

    return _link_parents(catalogue, log)


def _derived_problem(activity, by_name):
    """Why this derived activity cannot run, or None. Fills in the parsed
    keys on the way."""
    raw = activity._raw
    if not activity.parent:
        return "no `parent =`: a derived activity names the activity it follows"
    parent = by_name.get(activity.parent)
    if parent is None:
        return (
            f"parent [{activity.parent}] is not in this world's catalogue -- "
            "it is misspelt, disabled, in another world, or was itself skipped"
        )
    if parent is activity:
        return "its parent is itself"
    activity.parent_activity = parent

    delay_text = (raw.get("delay") or "").strip()
    if delay_text:
        delay = parse_offset(delay_text)
        if delay is None:
            return f"delay {delay_text!r} is not a duration such as 30s or a range such as 10s:600s"
        if delay[0] < 0:
            return f"delay {delay_text!r} is negative -- a child never lands before its parent"
        activity.delay = delay
    else:
        activity.delay = (0, 0)

    only = raw.get("parent_only")
    if only not in (None, ""):
        try:
            activity.parent_only = re.compile(only)
        except re.error as exc:
            return f"parent_only {only!r} is not a valid regex ({exc})"

    if not 0.0 <= activity.chance <= 1.0:
        return f"chance {raw.get('chance')!r} is not between 0 and 1"
    return None


def _link_parents(catalogue, log):
    """Resolve every derived activity's parent, and drop the ones that
    cannot follow anything: a missing or malformed key, a parent that is not
    in the catalogue, an ancestor that was dropped, or a loop. Dropping is
    transitive -- an activity derived from a skipped one is skipped too, so
    nothing ever plans against a parent that will not fire -- and each one
    says why at load time, the way every other skip here does."""
    by_name = {a.name: a for a in catalogue}
    broken = {}
    for activity in catalogue:
        if activity.behaviour != "derived":
            continue
        problem = _derived_problem(activity, by_name)
        if problem:
            broken[activity.name] = problem

    for activity in catalogue:
        if activity.behaviour != "derived" or activity.name in broken:
            continue
        chain = [activity.name]
        current = activity.parent_activity
        while current is not None and current.behaviour == "derived":
            if current.name in broken:
                broken[activity.name] = f"its ancestor [{current.name}] was skipped"
                break
            if current.name in chain:
                for name in chain:
                    broken[name] = "it is part of a parent loop: " + " -> ".join(
                        [*chain, current.name]
                    )
                break
            chain.append(current.name)
            current = current.parent_activity

    if not broken:
        return catalogue
    # One pass is not enough when a chain's break is found after one of its
    # descendants was walked; repeat until nothing new is dropped.
    while True:
        newly = {}
        for activity in catalogue:
            if activity.behaviour != "derived" or activity.name in broken:
                continue
            if activity.parent in broken:
                newly[activity.name] = f"its parent [{activity.parent}] was skipped"
        if not newly:
            break
        broken.update(newly)

    for name, problem in broken.items():
        log("skipping", name, f"(derived: {problem}; everything derived from it is skipped too)")
    return [a for a in catalogue if a.name not in broken]
