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
"""`| synthgen <mode> [option=value ...]`

A search command to access reports the synthgen engine CLI can produce.

    | synthgen behaviours
    | synthgen volume world=e8
    | synthgen preview world=demo count=10
    | synthgen cohorts
"""

import os
import sys
from typing import ClassVar

_BIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_BIN, "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(_BIN), "lib"))

from splunklib.searchcommands import (  # noqa: E402
    Configuration,
    GeneratingCommand,
    Option,
    dispatch,
)
from splunklib.searchcommands.validators import Integer  # noqa: E402

from synthgen import tabular  # noqa: E402
from synthgen.runner import _apps_root  # noqa: E402


#: Upper bounds on what a search may ask for. The command is readable by every
#: role, so without them one search could hold a search head's memory.
MAX_SCALE = 100.0
MAX_COUNT = 10000


@Configuration()
class SynthgenCommand(GeneratingCommand):
    world = Option(doc="Which [world:<id>] to report on. Default: every one.")
    date = Option(doc="Plan for this YYYY-MM-DD instead of today.")
    seed = Option(doc="Draw seed. Must match the input's to reproduce it.")
    scale = Option(doc="Volume multiplier, as the input's `scale` argument.")
    apps = Option(doc="Comma-separated apps to read config from.")
    count = Option(
        doc="preview only: how many events to render.",
        validate=Integer(0, MAX_COUNT),
    )

    ACCEPTS: ClassVar[dict] = {
        "behaviours": (),
        "worlds": ("apps",),
        "activities": ("world", "scale", "seed", "apps"),
        "volume": ("world", "date", "scale", "seed", "apps"),
        "hourly": ("world", "date", "scale", "seed", "apps"),
        "cohorts": ("world", "scale", "seed", "apps"),
        "preview": ("world", "date", "scale", "seed", "apps", "count"),
    }

    def _mode(self):
        """The positional argument, validated against the dispatch table."""
        names = list(self.fieldnames or [])
        if len(names) != 1:
            raise ValueError(
                "usage: | synthgen <mode> [option=value ...] -- one mode, "
                "one of: " + ", ".join(tabular.MODES)
            )
        mode = names[0]
        if mode not in tabular.DISPATCH:
            raise ValueError(
                f"no such mode {mode!r} -- expected one of: {', '.join(tabular.MODES)}"
            )
        return mode

    def _kwargs(self, mode):
        """The options this mode takes, defaulted, with the rest refused."""
        given = {
            name: getattr(self, name)
            for name in ("world", "date", "scale", "seed", "apps", "count")
            if getattr(self, name) is not None
        }
        accepted = self.ACCEPTS[mode]
        extra = sorted(set(given) - set(accepted))
        if extra:
            accepted_str = ", ".join(accepted) or "no options"
            raise ValueError(
                f"mode {mode!r} does not take {', '.join(extra)} (it takes: {accepted_str})"
            )

        kwargs = {}
        if "world" in accepted:
            kwargs["world"] = given.get("world")
        if "date" in accepted:
            kwargs["date"] = given.get("date")
        if "scale" in accepted:
            # Every mode that takes scale plans the whole day in memory, and
            # any role can run this command, so the multiplier is bounded.
            try:
                scale = float(given.get("scale", 1.0))
            except ValueError:
                raise ValueError(f"scale {given['scale']!r} is not a number") from None
            if not 0 < scale <= MAX_SCALE:
                raise ValueError(f"scale must be above 0 and at most {MAX_SCALE:g}")
            kwargs["scale"] = scale
        if "seed" in accepted:
            kwargs["seed"] = given.get("seed", "synthgen")
        if "apps" in accepted:
            raw = given.get("apps")
            kwargs["apps"] = [a.strip() for a in raw.split(",") if a.strip()] if raw else None
        if "count" in accepted:
            kwargs["count"] = int(given.get("count", 25))
        return kwargs

    def generate(self):
        mode = self._mode()
        kwargs = self._kwargs(mode)
        rows = tabular.DISPATCH[mode](_apps_root(), **kwargs)

        if mode == "preview" and kwargs.get("world") and len(rows) < kwargs["count"]:
            self.write_info(
                f"world {kwargs['world']} renders {len(rows)} event(s) for "
                f"{kwargs.get('date') or 'today'}, fewer than the {kwargs['count']} "
                "asked for -- that is the whole day, not a truncation."
            )

        yield from rows


dispatch(SynthgenCommand, sys.argv, sys.stdin, sys.stdout, __name__)
