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
"""Planner.plan_day() runs each catalogue source's behaviour for a date, gathers the PlannedEvents, sorts them by time, and quarantines sources that keep raising.

Authored by Claude.
"""

from .log import log


class PlannedEvent:
    __slots__ = ("host", "key", "parent", "root", "source", "user", "variant", "when")

    def __init__(self, when, source, host, user, key, variant=None, parent=None):
        self.when = when
        self.source = source
        self.host = host
        self.user = user
        self.key = key
        self.variant = variant
        # The event this one follows, for a `derived` activity; None for a
        # root. `root` is the start of the chain -- itself, for a root -- and
        # is the key every lookup draw along the chain shares.
        self.parent = parent
        self.root = self if parent is None else parent.root

    def __repr__(self):
        return "<{} {} {} {}>".format(
            self.when.strftime("%H:%M:%S"),
            self.source,
            self.host.machinename if self.host else "-",
            self.user.user_id if self.user else "-",
        )


class _Ctx:
    __slots__ = ("plan_of", "render_text", "scale", "seed", "world")

    def __init__(self, world, seed, scale, plan_of=None, render_text=None):
        self.world = world
        self.seed = seed
        self.scale = scale
        # plan_of(identity, day): another activity's planned events for a
        # date -- what a `derived` behaviour follows. render_text(planned):
        # that event's rendered text, for `parent_only`.
        self.plan_of = plan_of
        self.render_text = render_text


class Planner:
    MAX_STRIKES = 3
    #: How many days of per-activity plans the memo keeps. A derived activity
    #: asks for its parent's plan on the day it lands and the days before it
    #: that a delay can reach back from, so planning consecutive days reuses
    #: the previous day's answers instead of recomputing them.
    MEMO_DAYS = 8

    def __init__(self, world, catalogue, scale=1.0, render_text=None, emit=None):
        """`catalogue` is every activity to plan. `emit`, when given, is the
        set of identities whose events are returned: the rest are planned
        only so that activities derived from them can follow (hidden
        ancestors). `render_text(planned)` is what `parent_only` reads."""
        self.world = world
        self.catalogue = catalogue
        self.scale = scale
        self.seed = world.seed
        self.emit = None if emit is None else set(emit)
        self.ctx = _Ctx(world, world.seed, scale, plan_of=self.plan_of, render_text=render_text)
        self._by_identity = {s.identity: s for s in catalogue}
        self._strikes = {}
        self._quarantined = set()
        self._memo = {}

    def plan_of(self, identity, day):
        """One activity's PlannedEvents for a date, memoised per (identity,
        day). The same objects come back on every call, so a child planned
        on the day after its parent's event still follows that one event."""
        memo_key = (identity, day)
        hit = self._memo.get(memo_key)
        if hit is not None:
            return hit
        source = self._by_identity.get(identity)
        if source is None:
            raise KeyError(f"no activity {identity!r} in this world's catalogue")
        if identity in self._quarantined:
            raise RuntimeError(f"activity {identity} is quarantined")
        from . import behaviours

        behaviour = behaviours.get(source.behaviour)
        planned = list(behaviour.plan(self.ctx, source, day))
        self._prune(day)
        self._memo[memo_key] = planned
        return planned

    def _prune(self, day):
        if len(self._memo) <= len(self._by_identity) * self.MEMO_DAYS:
            return
        for memo_key in [k for k in self._memo if abs((k[1] - day).days) >= self.MEMO_DAYS]:
            del self._memo[memo_key]

    def plan_day(self, day, only=None):
        """Every emitted PlannedEvent for a date, sorted by time.

        `only`, a set of identities, narrows the result further than the
        planner's own `emit` set; ancestors are still planned, so a derived
        activity in `only` follows its parent whether or not the parent is.
        """
        out = []
        wanted = self.emit
        if only is not None:
            wanted = set(only) if wanted is None else wanted & set(only)
        for source in self.catalogue:
            if source.identity in self._quarantined:
                continue
            if wanted is not None and source.identity not in wanted:
                continue
            try:
                out.extend(self.plan_of(source.identity, day))
            except Exception as exc:
                strikes = self._strikes.get(source.identity, 0) + 1
                self._strikes[source.identity] = strikes
                log(f"source {source.identity} raised ({strikes}): {exc}")
                if strikes >= self.MAX_STRIKES:
                    self._quarantined.add(source.identity)
                    log("WARN", f"quarantining {source.identity} after {strikes} failures")
        out.sort(key=lambda e: e.when)
        return out
