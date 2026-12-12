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
"""
The registry of source behaviours: the "when does this source fire" half of
what used to be baked into planner.py's SOURCES dispatch.

A behaviour is a pure function of (world, source, day) -- see `Behaviour`
below. Six are built in (session, presence, admin, fleet, window, derived). A
source pack that needs a shape none of them provide ships its own module at
`<app>/bin/synthgen_behaviours.py`:

    from synthgen.behaviours import Behaviour, register
    from synthgen.planner import PlannedEvent

    @register
    class MyShape(Behaviour):
        name = "my_shape"
        ...

`load_plugins(apps_root)` imports every such module found under the apps
directory, once per process; `@register` runs on import exactly as it does
for the engine's own `builtin`. Discovery is a plain directory walk -- the
same "every app dir under apps_root" the conf merge does -- because splunkd
puts nothing but the running app's own `bin/` on `sys.path`, so an
`@register` in another app is never reached otherwise. A plugin module must
import with only the standard library and `synthgen.*` available (a pack has
no vendored `lib/`), and its `name` must not collide with a built-in or
another pack's. An edit to a plugin takes effect on the modular input's next
scheduled run -- each run is a fresh process that re-imports it. It is `bin/`
Python, not conf, so a `_reload` (or a pack's `reload.*` triggers) does
nothing for it; a process that outlives one run, if there ever is one, holds
the first import until it exits.
"""

import importlib.util
import os
import re
import sys

from ..log import log

_REGISTRY = {}


class Behaviour:
    """One way a source can be scheduled across a day.

    Subclasses set `name` (the string a source's `behaviour = ` key names),
    `params` (the [activity:...] keys this behaviour's `plan` reads,
    as `((key, description), ...)`, for spec and documentation generation)
    and implement `plan`.
    """

    name = None
    params = ()

    def plan(self, ctx, source, day):
        """Every PlannedEvent this source produces on this local date.

        `ctx` carries `.world`, `.seed` and `.scale`; `source` is a
        `catalogue.Activity`. Read a key only this behaviour uses with
        `source.get("key", default)`.
        """
        raise NotImplementedError


def register(cls):
    """Class decorator: add a Behaviour subclass to the registry."""
    if not cls.name:
        raise ValueError(f"{cls.__name__} must set `name`")
    if cls.name in _REGISTRY:
        # Built-ins register first (import of `builtin` below); plugins after.
        # A name already taken means a pack is trying to shadow a built-in or
        # another pack -- which stanza it would then apply to depends on app
        # load order, so refuse it instead. load_plugins() catches this and
        # skips just that pack.
        raise ValueError(
            f"behaviour {cls.name!r} is already registered -- a plugin cannot replace "
            "a built-in or another pack's behaviour"
        )
    _REGISTRY[cls.name] = cls()
    return cls


def get(name):
    try:
        return _REGISTRY[name]
    except KeyError:
        raise KeyError("unknown behaviour {!r} (known: {})".format(name, ", ".join(known())))


def known():
    return sorted(_REGISTRY)


def describe():
    """[(name, docstring-first-line, params), ...] for every registered
    behaviour, for spec and documentation generation."""
    out = []
    for name in known():
        behaviour = _REGISTRY[name]
        doc = (behaviour.__class__.__doc__ or "").strip()
        first_line = doc.splitlines()[0].strip() if doc else ""
        out.append((name, first_line, behaviour.params))
    return out


# Relative to an app directory: where a source pack puts its own behaviours.
_PLUGIN_FILE = os.path.join("bin", "synthgen_behaviours.py")

# Absolute paths already exec'd in this process, so a process that calls
# load_plugins() more than once (the CLI writers, any future long-lived
# worker) imports each file just once. The modular input is a fresh process
# per scheduled run, so it re-imports every run -- that is how a plugin edit
# takes effect without a restart. Recorded before the import runs, so a module
# that raises is not retried on every Generator.load() either.
_loaded = set()


def load_plugins(apps_root):
    """Import every `<app>/bin/synthgen_behaviours.py` under `apps_root`.

    Each such module's `@register` calls run on import, exactly as `builtin`'s
    do for the engine. Discovery is a plain directory walk because splunkd
    puts only the running app's own `bin/` on `sys.path`.

    Isolated per pack: a module that raises on import (a name collision with a
    built-in is one such case -- see `register`) is logged and skipped, and
    its sources then fail per-source in the planner rather than taking the
    whole run down.
    """
    try:
        apps = sorted(os.listdir(apps_root))
    except OSError:
        return

    for app in apps:
        if app.startswith("."):
            continue
        path = os.path.join(apps_root, app, _PLUGIN_FILE)
        if not os.path.isfile(path):
            continue
        path = os.path.abspath(path)
        if path in _loaded:
            continue
        _loaded.add(path)

        mod_name = "synthgen_pack_" + re.sub(r"\W", "_", app)
        try:
            spec = importlib.util.spec_from_file_location(mod_name, path)
            module = importlib.util.module_from_spec(spec)
            # Registered before exec so the module can find itself (dataclasses,
            # typing.get_type_hints); never put on sys.path, so two packs
            # shipping `synthgen_behaviours.py` cannot collide on import.
            sys.modules[mod_name] = module
            spec.loader.exec_module(module)
        except Exception as exc:
            sys.modules.pop(mod_name, None)
            log(
                "WARN",
                f"behaviour plugin {path} failed to load: {type(exc).__name__}: {exc}",
            )


# Populate the registry with the built-ins as a side effect of importing this
# package, so `behaviours.get("session")` works without the caller needing to
# know builtin.py exists.
from . import builtin  # noqa: E402,F401
