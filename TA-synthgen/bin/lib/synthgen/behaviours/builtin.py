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
The engine's six built-in behaviours. The first five were lifted from the old planner.py's
`_session` / `_rate` / `_fleet` / `_window`, with `name` (the old dict-key
source name) replaced everywhere by `source.identity` -- the hash input and
PlannedEvent.key component must not move when a source pack's stanza prefix
changes. A source pack that needs a shape none of these give ships its own
behaviour module; see `behaviours/__init__.py`.

  session   Fires once per user session, at its edge. A logon source fires at
            the moment that person actually arrived; a logoff source at the
            moment they left. Because both come off the same session, 4624
            and 4634 pair up and session duration is a real number.

  presence  A rate per logged-on user per hour. Volume follows the population
            actually at their desks, so the morning ramp, the lunch dip and
            the evening drain all fall out of the schedule rather than being
            drawn as a curve. Nobody browses the web at 4am unless they are
            genuinely still logged on.

  admin     Like presence, but over privileged accounts, and it keeps a tail
            outside working hours -- the change window at 22:00 is the point
            of this source, not noise to be smoothed away.

  fleet     Every host in a cohort, every cycle, with a per-host phase offset
            so 157 machines do not all check in on the same second. This is
            what guarantees coverage: it is a property of iterating the
            inventory, not of a random draw.

  window    A fixed daily window -- vulnerability scans overnight, inventory
            pushes early morning. Spread over the window, cohort-wide.

  derived   Follows another activity's events: one child record a delay after
            each parent record, with the parent's user and host, and with the
            parent's rendered text available to `parent` tokens. This is how
            a login is followed by its verification, or a vault session by
            the logon it opens on the target.
"""

import datetime
import hashlib
import struct

from . import Behaviour, register
from ..planner import PlannedEvent

DAY_SECONDS = 86400


def _u(seed, *parts):
    key = "\x1f".join([str(seed)] + [str(p) for p in parts]).encode("utf-8")
    return struct.unpack("<Q", hashlib.blake2b(key, digest_size=8).digest())[0] / float(1 << 64)


def _poisson(mean, seed, *parts):
    """Small-mean Poisson draw by inversion. Deterministic."""
    if mean <= 0:
        return 0
    if mean > 60:
        # Normal approximation keeps the loop bounded for busy sources.
        u = sum(_u(seed, *([*list(parts), i])) for i in range(6)) / 6.0
        value = mean + (u - 0.5) * 3.4641016 * (mean**0.5)
        return max(0, round(value))
    import math

    limit = math.exp(-mean)
    k, p = 0, 1.0
    while True:
        p *= _u(seed, *([*list(parts), "p", k]))
        if p <= limit or k > 500:
            return k
        k += 1


def _tail(hour):
    """How much out-of-hours admin work happens in this hour.

    Weighted to the evening change window and the very early morning, which is
    when maintenance actually runs -- not smeared flat across the night.
    """
    if 19 <= hour <= 23:
        return 1.0
    if 0 <= hour <= 2:
        return 0.55
    if 3 <= hour <= 5:
        return 0.25
    return 0.15


def _host_kind(source):
    cohort = source.cohort or "endpoints"
    return {"servers": "server", "dcs": "dc", "jump": "jump", "priv_hosts": "priv"}.get(
        cohort, "endpoint"
    )


# ------------------------------------------------------------------
# session: fires at the edge of a real logon session
# ------------------------------------------------------------------


@register
class Session(Behaviour):
    """Fires once per user session, at its edge.

    A logon source fires at the moment that person actually arrived; a
    logoff source at the moment they left. Choose this for anything
    inherently paired with a real session (logon/logoff, VPN
    connect/disconnect, ticket issue/expiry): because both ends come off
    the same session draw, they pair up and session duration is a real
    number rather than two independent rates.
    """

    name = "session"
    #: (key, "what it does") for every [activity:...] key this reads
    params = (
        ("edge", "logon or logoff -- which end of the session to fire at"),
        (
            "host_kind",
            "which host pool `world.host_for` draws the session's "
            "machine from: endpoint, server, dc, jump or priv (default: endpoint)",
        ),
        ("users", "which world cohort of people to iterate (default: interactive)"),
        (
            "burst",
            "min,max how many events fire at the session edge, e.g. "
            "credential-validation/ticket/session-creation landing within a "
            "few seconds of each other (default: 1,1)",
        ),
    )

    def plan(self, ctx, source, day):
        world = ctx.world
        identity = source.identity
        users = getattr(world, source.users or "interactive")
        edge = source.edge or "logon"
        lo, hi = source.burst or (1, 1)
        out = []
        for user in users:
            start = world.logon_at(user, day)
            if start is None:
                continue
            anchor = start if edge == "logon" else world.logoff_at(user, day)
            host = world.host_for(user, anchor, source.host_kind or "endpoint")
            n = lo + int(_u(ctx.seed, identity, user.user_id, day, "n") * (hi - lo + 1))
            for i in range(max(1, n)):
                # A logon is not one event: credential validation, ticket,
                # session creation and the profile load land within a few
                # seconds of each other, in that order.
                offset = i * 2 + int(_u(ctx.seed, identity, user.user_id, day, i) * 7)
                when = anchor + datetime.timedelta(seconds=offset)
                out.append(
                    PlannedEvent(
                        when,
                        identity,
                        host,
                        user,
                        (identity, user.user_id, day.isoformat(), i),
                    )
                )
        return out


# ------------------------------------------------------------------
# presence / admin: a rate over whoever is logged on
# ------------------------------------------------------------------


def _rate(ctx, source, day, is_admin):
    world = ctx.world
    identity = source.identity
    users = getattr(world, source.users or "interactive")
    cohort = getattr(world, source.cohort or "endpoints")
    if not users:
        return []
    per_hour = source.per_user_hour * ctx.scale
    always_on = source.always_on
    floor = source.floor * ctx.scale
    out = []

    # Ten-minute buckets, not hourly ones. At an hour's resolution the
    # 08:00-09:00 slot is either fully staffed or empty, which turns the
    # morning arrival into a step change; people trickle in over about
    # ninety minutes and the curve should show that.
    slots_per_hour = 6
    slot_seconds = 3600 // slots_per_hour

    for slot in range(24 * slots_per_hour):
        slot_start = datetime.datetime(day.year, day.month, day.day) + datetime.timedelta(
            seconds=slot * slot_seconds
        )
        mid = slot_start + datetime.timedelta(seconds=slot_seconds // 2)
        hour = slot_start.hour

        if always_on:
            active = list(users)
        else:
            active = [u for u in users if world.present(u, mid)]

        expected = per_hour * len(active) / slots_per_hour
        if is_admin:
            # Admin work does not stop when the admin logs off their
            # workstation: a residual rate carries the change window.
            idle = [u for u in users if u not in active]
            expected += sum(per_hour * u.afterhours * _tail(hour) for u in idle) / slots_per_hour
        expected += floor / slots_per_hour

        n = _poisson(expected, ctx.seed, identity, day.isoformat(), slot)
        pool = active or users
        for i in range(n):
            second = int(_u(ctx.seed, identity, day, slot, i, "s") * slot_seconds)
            when = slot_start + datetime.timedelta(seconds=second)
            user = pool[int(_u(ctx.seed, identity, day, slot, i, "u") * len(pool)) % len(pool)]
            if source.host_from_user and not always_on:
                host = world.host_for(user, when, _host_kind(source))
            else:
                host = (
                    cohort[
                        int(_u(ctx.seed, identity, day, slot, i, "h") * len(cohort)) % len(cohort)
                    ]
                    if cohort
                    else None
                )
            out.append(
                PlannedEvent(when, identity, host, user, (identity, day.isoformat(), slot, i))
            )
    return out


_RATE_PARAMS = (
    (
        "cohort",
        "host pool a rate event's machine is drawn from when "
        "host_from_user is not set (default: endpoints)",
    ),
    (
        "users",
        "which world cohort of people the rate applies to (default: interactive)",
    ),
    (
        "per_user_hour",
        "expected events per logged-on user per hour, before ctx.scale (default: 1.0)",
    ),
    (
        "always_on",
        "treat every user as present all day instead of following "
        "logon/logoff -- for service accounts (default: off)",
    ),
    (
        "floor",
        "a baseline rate added on top of the population-driven one, "
        "regardless of who is logged on (default: 0.0)",
    ),
    (
        "host_from_user",
        "draw the event's host from the acting user's own "
        "machine rather than from `cohort` (default: on)",
    ),
)


@register
class Presence(Behaviour):
    """A rate per logged-on user per hour.

    Choose this for anything a person generates just by being at their
    desk (web proxy hits, badge reads, endpoint telemetry): volume follows
    the population actually logged on, so the morning ramp, the lunch dip
    and the evening drain fall out of the schedule rather than being drawn
    as a curve.
    """

    name = "presence"
    params = _RATE_PARAMS

    def plan(self, ctx, source, day):
        return _rate(ctx, source, day, is_admin=False)


@register
class Admin(Behaviour):
    """Like presence, but over privileged accounts, with an after-hours tail.

    Choose this for anything admins do that ordinary staff do not: the
    after-hours change window is the point of this source, not noise to be
    smoothed away.
    """

    name = "admin"
    params = _RATE_PARAMS

    def plan(self, ctx, source, day):
        return _rate(ctx, source, day, is_admin=True)


# ------------------------------------------------------------------
# fleet: every host in the cohort, every cycle
# ------------------------------------------------------------------


@register
class Fleet(Behaviour):
    """Every host in a cohort, every cycle.

    A per-host phase offset means the whole estate does not check in on
    the same second. Choose this for anything that comes from the machine
    itself rather than from a person (heartbeats, inventory pushes, agent
    check-ins): it is what guarantees coverage, because it is a property
    of iterating the inventory, not of a random draw.
    """

    name = "fleet"
    params = (
        ("cohort", "which world cohort of hosts checks in (default: hosts)"),
        ("cycle", "seconds between one host's check-ins (default: 1800)"),
        (
            "all_variants",
            "emit the whole template variant list per pass "
            "instead of one line of it -- for a services or version snapshot "
            "source (default: off)",
        ),
    )

    def plan(self, ctx, source, day):
        world = ctx.world
        identity = source.identity
        cohort = getattr(world, source.cohort or "hosts")
        cycle = source.cycle
        if not cohort or cycle <= 0:
            return []
        out = []
        passes = max(1, 86400 // cycle)
        for host in cohort:
            # Phase each host inside the cycle so the whole estate does not
            # check in on the same second, and keep that phase stable per host.
            phase = int(_u(ctx.seed, identity, host.machinename, "phase") * cycle)
            for p in range(passes):
                offset = p * cycle + phase
                if offset >= 86400:
                    continue
                when = datetime.datetime(day.year, day.month, day.day) + datetime.timedelta(
                    seconds=offset
                )
                if source.all_variants:
                    # A services or version snapshot is the whole list, not
                    # one line of it.
                    out.append(
                        PlannedEvent(
                            when,
                            identity,
                            host,
                            None,
                            (identity, host.machinename, day.isoformat(), p),
                            variant="all",
                        )
                    )
                else:
                    out.append(
                        PlannedEvent(
                            when,
                            identity,
                            host,
                            None,
                            (identity, host.machinename, day.isoformat(), p),
                        )
                    )
        return out


# ------------------------------------------------------------------
# window: a fixed daily window, spread across a cohort
# ------------------------------------------------------------------


@register
class Window(Behaviour):
    """A fixed daily window, spread across a cohort or a user population.

    Choose this for anything that runs on a schedule rather than on
    presence or on the machine's own clock (overnight vulnerability scans,
    early-morning inventory pushes): events land somewhere inside
    [start, end), local time, every day, whether or not anyone is logged
    on. With `all_variants` it is also the shape of a baseline dump -- an
    AD admon sync emits the whole directory once, at the hour it is
    scheduled for, not one object at a time all day.
    """

    name = "window"
    params = (
        ("start", "local hour the window opens (default: 1.0)"),
        ("end", "local hour the window closes (default: 4.0)"),
        ("cohort", "iterate a host cohort instead of a user population, when set"),
        (
            "users",
            "which world cohort of people to iterate when `cohort` "
            "is not set (default: interactive)",
        ),
        (
            "per_pass",
            "how many events per target inside the window, before ctx.scale (default: 1)",
        ),
        (
            "all_variants",
            "emit the whole template variant list per pass "
            "instead of one line of it -- for a baseline or snapshot source "
            "that dumps its whole sample each time it runs (default: off)",
        ),
    )

    def plan(self, ctx, source, day):
        world = ctx.world
        identity = source.identity
        start_h = source.start
        end_h = source.end
        per_pass = source.per_pass
        out = []

        if source.cohort:
            cohort = getattr(world, source.cohort)
            targets = [(h, None) for h in cohort]
        else:
            users = getattr(world, source.users or "interactive")
            targets = [(None, u) for u in users]
        if not targets:
            return []

        span = max(60.0, (end_h - start_h) * 3600.0)
        base = datetime.datetime(day.year, day.month, day.day) + datetime.timedelta(hours=start_h)
        total = len(targets) * max(1, int(per_pass * ctx.scale + 0.5))
        i = 0
        for host, user in targets:
            for p in range(max(1, int(per_pass * ctx.scale + 0.5))):
                ident = host.machinename if host else user.user_id
                jitter = _u(ctx.seed, identity, ident, day.isoformat(), p) * 60.0
                when = base + datetime.timedelta(seconds=(span * i / max(1, total)) + jitter)
                if source.all_variants:
                    # A baseline sync is the whole directory in one pass, not
                    # one object drawn from it.
                    out.append(
                        PlannedEvent(
                            when,
                            identity,
                            host,
                            user,
                            (identity, ident, day.isoformat(), p),
                            variant="all",
                        )
                    )
                else:
                    out.append(
                        PlannedEvent(
                            when,
                            identity,
                            host,
                            user,
                            (identity, ident, day.isoformat(), p),
                        )
                    )
                i += 1
        return out


# ------------------------------------------------------------------
# derived: one record following another
# ------------------------------------------------------------------


@register
class Derived(Behaviour):
    """Follows a parent activity's events, one child a delay after each.

    Choose this for a record that only exists because another record
    did: a verification after a login, a session on a target after the
    vault opened it, a disconnect after a connect. The child has the
    parent event's user and host (or a host redrawn from `cohort`), and
    its format can copy values out of the parent's rendered text with
    `parent` tokens, so an id or an address passes hop by hop. Every
    draw hashes the parent event's key, so a given parent event is
    always followed the same way, and every lookup along a chain draws
    with the chain root's key, so one occurrence agrees on its site or
    node. Delays are non-negative: the root is the earliest record.
    """

    name = "derived"
    params = (
        (
            "parent",
            "the full stanza name of the activity this one follows, "
            "e.g. activity:e8:sfdc_loginhistory@direct (required)",
        ),
        (
            "parent_only",
            "regex: only parent events whose rendered text matches it are "
            'followed, e.g. "Status": "Success" (default: every parent event)',
        ),
        (
            "delay",
            "how long after the parent event the child lands: a duration such "
            "as 30s or a range such as 10s:600s drawn per event, never "
            "negative (default: 0s)",
        ),
        (
            "chance",
            "probability 0..1 that a qualifying parent event is followed at all (default: 1)",
        ),
        (
            "burst",
            "min,max how many child events follow one parent event, each "
            "with its own delay draw (default: 1,1)",
        ),
        (
            "cohort",
            "redraw the child's host per event from this host cohort instead "
            "of inheriting the parent event's -- the PSM target rather than "
            "the admin's workstation (default: inherit)",
        ),
    )

    def plan(self, ctx, source, day):
        world = ctx.world
        identity = source.identity
        parent = source.parent_activity
        if parent is None:
            raise ValueError(f"{identity}: no parent activity is linked")
        lo, hi = source.delay or (0, 0)
        blo, bhi = source.burst or (1, 1)
        only = source.parent_only
        if only is not None and ctx.render_text is None:
            raise ValueError(f"{identity}: parent_only needs a renderer to read the parent")
        cohort = getattr(world, source.cohort) if source.cohort else None
        # A delay can carry a child across midnight, so the day's children
        # come from the parent's events today and on the days a delay can
        # reach back from. Planned on the day it lands, so nothing is lost.
        lookback = (hi + DAY_SECONDS - 1) // DAY_SECONDS
        out = []
        for back in range(lookback, -1, -1):
            parent_day = day - datetime.timedelta(days=back)
            for event in ctx.plan_of(parent.identity, parent_day):
                if only is not None and not only.search(ctx.render_text(event)):
                    continue
                if (
                    source.chance < 1.0
                    and _u(ctx.seed, identity, event.key, "chance") >= source.chance
                ):
                    continue
                n = blo + int(_u(ctx.seed, identity, event.key, "n") * (bhi - blo + 1))
                for i in range(max(1, n)):
                    if lo == hi:
                        delay = lo
                    else:
                        delay = lo + int(
                            _u(ctx.seed, identity, event.key, i, "delay") * (hi - lo + 1)
                        )
                    when = event.when + datetime.timedelta(seconds=min(delay, hi))
                    if when.date() != day:
                        continue
                    host = event.host
                    if cohort:
                        host = cohort[
                            int(_u(ctx.seed, identity, event.key, i, "h") * len(cohort))
                            % len(cohort)
                        ]
                    out.append(
                        PlannedEvent(
                            when,
                            identity,
                            host,
                            event.user,
                            (identity, event.key, i),
                            parent=event,
                        )
                    )
        return out
