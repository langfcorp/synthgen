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
"""Loads one named world from synthgen.conf -- hosts, users, cohorts, lookups
and schedule -- and derives each person's working day deterministically from a seed.

Authored by Claude.
"""

import bisect
import csv
import datetime
import hashlib
import os
import struct
import sys


def _raise_csv_field_limit():
    limit = sys.maxsize
    while True:
        try:
            csv.field_size_limit(limit)
            return
        except OverflowError:
            limit //= 10


_raise_csv_field_limit()


def _rand(seed, *parts):
    key = "\x1f".join([str(seed)] + [str(p) for p in parts]).encode("utf-8")
    digest = hashlib.blake2b(key, digest_size=8).digest()
    return struct.unpack("<Q", digest)[0] / float(1 << 64)


def _gauss(seed, parts, mean, sd, lo=None, hi=None):
    u = sum(_rand(seed, *([*list(parts), i])) for i in range(3)) / 3.0
    value = mean + (u - 0.5) * 3.4641016 * sd
    if lo is not None:
        value = max(lo, value)
    if hi is not None:
        value = min(hi, value)
    return value


_SCHEDULE_DEFAULTS = {
    "start_mean": 8.3,
    "start_sd": 0.55,
    "start_min": 6.6,
    "start_max": 10.2,
    "end_mean": 17.3,
    "end_sd": 0.75,
    "end_min": 15.4,
    "end_max": 19.6,
    "day_start_sd": 0.42,
    "day_start_min": 5.9,
    "day_start_max": 11.5,
    "day_end_sd": 0.55,
    "day_end_min": 14.6,
    "day_end_max": 21.5,
    "weekend_start_mean": 10.0,
    "weekend_start_sd": 1.4,
    "weekend_start_min": 7.0,
    "weekend_start_max": 15.0,
    "weekend_len_mean": 3.2,
    "weekend_len_sd": 1.1,
    "weekend_len_min": 0.8,
    "weekend_len_max": 7.0,
    "min_session_hours": 1,
    "weekday_absence": 0.06,
    "weekend_odds_privileged": 0.30,
    "weekend_odds_staff": 0.04,
    "afterhours_privileged": 0.45,
    "afterhours_staff": 0.05,
}


def _home_overrides(stanza):
    """The `home.<usercohort> = <cohort>` keys of a [world:<id>] stanza, in
    stanza order, as (user cohort, host cohort) pairs."""
    pairs = []
    for key, value in (stanza or {}).items():
        if key.startswith("home.") and str(value).strip():
            pairs.append((key[len("home.") :].strip(), str(value).strip()))
    return pairs


def _schedule(stanza):
    out = {}
    for key, default in _SCHEDULE_DEFAULTS.items():
        raw = stanza.get(key) if stanza else None
        out[key] = type(default)(raw) if raw not in (None, "") else default
    return out


def _host_type(host):
    if host is None:
        return ""
    try:
        return (host.type or "").lower()
    except AttributeError:
        return ""


def _field_map(spec):
    names = [n.strip() for n in (spec or "").split(",") if n.strip()]
    return dict((i + 1, name) for i, name in enumerate(names))


HOST_KINDS = ("endpoint", "server", "dc", "jump", "priv")

_RESERVED = frozenset(
    (
        "id",
        "seed",
        "schedule",
        "lookups",
        "host_fields",
        "user_fields",
        "host_cohorts",
        "user_cohorts",
        "apps_root",
    )
)


def _validate_scoping(world_conf):
    for stanza_name in world_conf:
        parts = stanza_name.split(":")
        kind = parts[0]
        if kind in ("world", "schedule") and len(parts) == 2 and parts[1]:
            continue
        if kind in ("lookup", "cohort", "usercohort") and len(parts) == 3 and parts[1] and parts[2]:
            continue
        if kind in ("lookup", "cohort", "usercohort"):
            example = "[{}:<world>:{}]".format(kind, parts[-1] or "name")
        else:
            example = f"[{kind}:<world>]"
        raise ValueError(
            f"unscoped stanza [{stanza_name}] in synthgen.conf -- world config "
            f"must be scoped to a world id, e.g. {example}"
        )


def cohort_errors(world_id, hosts, users):
    for kind, names, required in (
        ("cohort", hosts, "endpoints"),
        ("usercohort", users, "interactive"),
    ):
        if required not in names:
            yield f"[{kind}:{world_id}:{required}] is required for device assignment"
    for name in sorted(set(hosts).intersection(users)):
        yield f"cohort and usercohort cannot share the name {name!r} in world {world_id!r}"


def list_worlds(world_conf):
    _validate_scoping(world_conf)
    out = []
    for stanza_name, stanza in world_conf.items():
        if stanza_name.startswith("world:"):
            world_id = stanza_name.split(":", 1)[1]
            out.append((world_id, stanza.app, stanza))
    out.sort(key=lambda w: w[0])
    return out


class Row:
    __slots__ = ("_cohorts", "fields", "row")

    def __init__(self, row, fields):
        self.row = row
        self.fields = fields
        self._cohorts = set()

    def __getattr__(self, name):
        for col, fname in self.fields.items():
            if fname == name:
                return self.row[col - 1]
        raise AttributeError(name)

    def get(self, name):
        return getattr(self, name)

    def in_cohort(self, name):
        return name in self._cohorts


class Host(Row):
    __slots__ = ()

    @property
    def is_endpoint(self):
        return self.in_cohort("endpoints")

    @property
    def is_server(self):
        return self.in_cohort("servers")

    def __repr__(self):
        return f"<Host {self.machinename}>"


class User(Row):
    __slots__ = (
        "afterhours",
        "desk",
        "desk2",
        "end_mean",
        "home",
        "home2",
        "start_mean",
        "wfh_bias",
    )

    def __init__(self, row, fields):
        super().__init__(row, fields)
        self.home = None
        self.home2 = None
        # The devices the hashed assignment gave this person, kept when a
        # `home.<usercohort>` key on the world moves their sessions elsewhere.
        self.desk = None
        self.desk2 = None
        self.start_mean = 8.25
        self.end_mean = 17.4
        self.wfh_bias = 0.0
        self.afterhours = 0.0

    @property
    def is_privileged(self):
        return self.in_cohort("privileged")

    @property
    def is_service(self):
        return self.in_cohort("services")

    @property
    def is_interactive(self):
        return self.in_cohort("interactive")

    def __repr__(self):
        return f"<User {self.user_id}>"


class _CohortResolver:
    def __init__(self, defs, rows):
        self.defs = defs
        self.rows = rows
        self.cache = {}
        self._resolving = set()

    def resolve(self, name):
        if name in self.cache:
            return self.cache[name]
        if name not in self.defs:
            raise KeyError(f"unknown cohort @{name}")
        if name in self._resolving:
            raise ValueError(f"cohort cycle involving @{name}")
        self._resolving.add(name)
        match = self.defs[name]
        members = [row for row in self.rows if self._matches(row, match)]
        self._resolving.discard(name)
        self.cache[name] = members
        return members

    def _matches(self, row, match):
        for group in match.split(" or "):
            atoms = [a.strip() for a in group.split(" and ") if a.strip()]
            if atoms and all(self._atom(row, atom) for atom in atoms):
                return True
        return False

    def _atom(self, row, atom):
        if atom == "*":
            return True
        if atom.startswith("not "):
            return not self._atom(row, atom[4:].strip())
        if atom.startswith("@"):
            return row in self.resolve(atom[1:].strip())
        if " in " in atom:
            field, _, rest = atom.partition(" in ")
            return row.get(field.strip()) in rest.split("|")
        if " contains " in atom:
            field, _, sub = atom.partition(" contains ")
            return sub.strip() in row.get(field.strip())
        if "!=" in atom:
            field, _, value = atom.partition("!=")
            return row.get(field.strip()) != value.strip()
        if "==" in atom:
            field, _, value = atom.partition("==")
            return row.get(field.strip()) == value.strip()
        raise ValueError(f"unrecognised predicate atom: {atom!r}")


class World:
    def __init__(self, world_conf, apps_root, world_id, seed="synthgen"):
        self.id = world_id
        self.seed = seed

        _validate_scoping(world_conf)

        world_stanza = world_conf.get("world:" + world_id)
        if world_stanza is None:
            ids = sorted(n.split(":", 1)[1] for n in world_conf if n.startswith("world:"))
            if not ids:
                raise ValueError("no [world:<id>] stanza in the merged synthgen.conf")
            raise ValueError("unknown world {!r} (configured: {})".format(world_id, ", ".join(ids)))
        app_dir = os.path.join(apps_root, world_stanza.app)

        self.host_fields = _field_map(world_stanza.get("host_fields"))
        self.user_fields = _field_map(world_stanza.get("user_fields"))
        self.hosts_file = os.path.join(app_dir, world_stanza["hosts"])
        self.users_file = os.path.join(app_dir, world_stanza["users"])

        self.hosts = [
            Host(r, self.host_fields) for r in _read_csv(self.hosts_file, self.host_fields)
        ]
        self.users = [
            User(r, self.user_fields) for r in _read_csv(self.users_file, self.user_fields)
        ]

        self.schedule = _schedule(world_conf.get("schedule:" + world_id, {}))
        self.home_overrides = _home_overrides(world_stanza)

        lookup_prefix = "lookup:" + world_id + ":"
        self.lookups = {}
        for stanza_name, stanza in world_conf.items():
            if not stanza_name.startswith(lookup_prefix):
                continue
            name = stanza_name[len(lookup_prefix) :]
            path = os.path.join(apps_root, stanza.app, stanza["file"])
            fields = _field_map(stanza.get("fields"))
            rows = _read_csv(path, fields)
            self.lookups[name] = {
                "file": path,
                "fields": fields,
                "rows": rows,
                "cumulative": _cumulative_weights(fields, rows, path),
            }

        cohort_prefix = "cohort:" + world_id + ":"
        usercohort_prefix = "usercohort:" + world_id + ":"
        host_defs = {}
        user_defs = {}
        for stanza_name, stanza in world_conf.items():
            if stanza_name.startswith(cohort_prefix):
                host_defs[stanza_name[len(cohort_prefix) :]] = stanza.get("match", "*")
            elif stanza_name.startswith(usercohort_prefix):
                user_defs[stanza_name[len(usercohort_prefix) :]] = stanza.get("match", "*")

        errors = list(cohort_errors(world_id, host_defs, user_defs))
        if errors:
            raise ValueError(", ".join(errors))

        host_resolver = _CohortResolver(host_defs, self.hosts)
        user_resolver = _CohortResolver(user_defs, self.users)
        host_cohorts = {name: host_resolver.resolve(name) for name in host_defs}
        user_cohorts = {name: user_resolver.resolve(name) for name in user_defs}

        for name, members in host_cohorts.items():
            for h in members:
                h._cohorts.add(name)
        for name, members in user_cohorts.items():
            for u in members:
                u._cohorts.add(name)

        self.host_cohorts = host_cohorts
        self.user_cohorts = user_cohorts

        for name, members in list(host_cohorts.items()) + list(user_cohorts.items()):
            if name in _RESERVED:
                raise ValueError(
                    "cohort {!r} collides with a World attribute; rename it (reserved: {})".format(
                        name, ", ".join(sorted(_RESERVED))
                    )
                )
            setattr(self, name, members)

        self._assign()

    def _assign(self):
        pool = self.endpoints or self.hosts
        sched = self.schedule
        taken = {}
        ordered = sorted(self.interactive, key=lambda u: u.user_id)
        for user in ordered:
            start = int(_rand(self.seed, "home", user.user_id) * len(pool))
            idx = start % len(pool)
            for step in range(len(pool)):
                probe = (start + step) % len(pool)
                if probe not in taken:
                    idx = probe
                    break
            taken[idx] = user
            user.home = pool[idx]
            user.start_mean = _gauss(
                self.seed,
                ("start", user.user_id),
                sched["start_mean"],
                sched["start_sd"],
                sched["start_min"],
                sched["start_max"],
            )
            user.end_mean = _gauss(
                self.seed,
                ("end", user.user_id),
                sched["end_mean"],
                sched["end_sd"],
                sched["end_min"],
                sched["end_max"],
            )
            user.afterhours = (
                sched["afterhours_privileged"] if user.is_privileged else sched["afterhours_staff"]
            )
            user.wfh_bias = _rand(self.seed, "wfh", user.user_id)

        self._assign_second_devices(pool, taken, ordered)
        for user in ordered:
            user.desk, user.desk2 = user.home, user.home2
        self._apply_home_overrides(ordered)

    def _apply_home_overrides(self, ordered):
        """`home.<usercohort> = <cohort>` on the world: those people's sessions
        land on that host cohort instead of the device the hash gave them --
        administrators on privileged access workstations, say.

        Applied after the ordinary assignment so that nobody else's device
        moves. The hosts are reserved: several members may share one, and
        nobody outside the user cohort keeps one as a device.
        """
        if not self.home_overrides:
            return
        moved = {}
        reserved = set()
        for user_cohort, host_cohort in self.home_overrides:
            for label, name, known in (
                ("user cohort", user_cohort, self.user_cohorts),
                ("cohort", host_cohort, self.host_cohorts),
            ):
                if name not in known:
                    raise ValueError(f"home.{user_cohort} = {host_cohort}: unknown {label} @{name}")
            pool = self.host_cohorts[host_cohort]
            if not pool:
                raise ValueError(
                    f"home.{user_cohort} = {host_cohort}: cohort @{host_cohort} is empty"
                )
            reserved.update(id(h) for h in pool)
            for user in self.user_cohorts[user_cohort]:
                if user.desk is not None and id(user) not in moved:
                    moved[id(user)] = _pick(pool, self.seed, "homeoverride", user.user_id)
        vacated = []
        for user in ordered:
            if id(user) in moved:
                vacated += [d for d in (user.desk, user.desk2) if d and id(d) not in reserved]
                user.home, user.home2 = moved[id(user)], None
        for user in ordered:
            if id(user) in moved:
                continue
            if user.home2 is not None and id(user.home2) in reserved:
                user.home2 = None
            if id(user.home) in reserved:
                user.home = vacated.pop(0) if vacated else user.home2
                if user.home is user.home2:
                    user.home2 = None
            user.desk, user.desk2 = user.home, user.home2

    def _assign_second_devices(self, pool, taken, ordered):
        spare = [i for i in range(len(pool)) if i not in taken]
        if not spare or not ordered:
            return
        spare.sort(key=lambda i: 0 if _host_type(pool[i]) == "laptop" else 1)
        seekers = [u for u in ordered if _host_type(u.home) != "laptop"]
        seekers += [u for u in ordered if _host_type(u.home) == "laptop"]
        for user, idx in zip(seekers, spare):
            user.home2 = pool[idx]

    def works_today(self, user, day):
        if user.is_service:
            return True
        sched = self.schedule
        weekday = day.weekday()
        if weekday >= 5:
            odds = (
                sched["weekend_odds_privileged"]
                if user.is_privileged
                else sched["weekend_odds_staff"]
            )
            return _rand(self.seed, "weekend", user.user_id, day.isoformat()) < odds
        return _rand(self.seed, "weekday", user.user_id, day.isoformat()) > sched["weekday_absence"]

    def logon_at(self, user, day):
        if not self.works_today(user, day):
            return None
        sched = self.schedule
        if day.weekday() >= 5:
            hour = _gauss(
                self.seed,
                ("wstart", user.user_id, day.isoformat()),
                sched["weekend_start_mean"],
                sched["weekend_start_sd"],
                sched["weekend_start_min"],
                sched["weekend_start_max"],
            )
        else:
            hour = _gauss(
                self.seed,
                ("dstart", user.user_id, day.isoformat()),
                user.start_mean,
                sched["day_start_sd"],
                sched["day_start_min"],
                sched["day_start_max"],
            )
        return _at(day, hour)

    def logoff_at(self, user, day):
        start = self.logon_at(user, day)
        if start is None:
            return None
        sched = self.schedule
        if day.weekday() >= 5:
            length = _gauss(
                self.seed,
                ("wlen", user.user_id, day.isoformat()),
                sched["weekend_len_mean"],
                sched["weekend_len_sd"],
                sched["weekend_len_min"],
                sched["weekend_len_max"],
            )
            return start + datetime.timedelta(hours=length)
        end = _gauss(
            self.seed,
            ("dend", user.user_id, day.isoformat()),
            user.end_mean,
            sched["day_end_sd"],
            sched["day_end_min"],
            sched["day_end_max"],
        )
        return max(_at(day, end), start + datetime.timedelta(hours=sched["min_session_hours"]))

    def present(self, user, when):
        if user.is_service:
            return True
        day = when.date()
        start = self.logon_at(user, day)
        if start is None:
            return False
        return start <= when <= self.logoff_at(user, day)

    def present_users(self, when):
        return [u for u in self.interactive if self.present(u, when)]

    def sessions_on(self, day):
        out = []
        for user in self.interactive:
            start = self.logon_at(user, day)
            if start is None:
                continue
            out.append((user, start, self.logoff_at(user, day)))
        out.sort(key=lambda s: s[1])
        return out

    def host_for(self, user, when, kind="endpoint"):
        if kind == "server" and self.servers:
            return _pick(self.servers, self.seed, "srv", user.user_id, when)
        if kind == "dc" and self.dcs:
            return _pick(self.dcs, self.seed, "dc", user.user_id, when)
        if kind == "jump" and self.jump:
            return _pick(self.jump, self.seed, "jmp", user.user_id, when)
        if kind == "priv" and self.priv_hosts:
            return _pick(self.priv_hosts, self.seed, "prv", user.user_id, when)
        if user.home2 is not None:
            share = min(max(user.wfh_bias, 0.25), 0.75)
            day = when.date().isoformat()
            if _rand(self.seed, "dev", user.user_id, day) < share:
                return user.home2
        return user.home or _pick(self.endpoints, self.seed, "ep", user.user_id, when)

    def lookup(self, name, key):
        table = self.lookups[name]
        rows = table["rows"]
        cumulative = table["cumulative"]
        draw = _rand(self.seed, name, key)
        if cumulative:
            idx = bisect.bisect_right(cumulative, draw * cumulative[-1])
            row = rows[min(idx, len(rows) - 1)]
        else:
            row = rows[int(draw * len(rows)) % len(rows)]
        return {fname: row[col - 1] for col, fname in table["fields"].items()}


def _pick(seq, seed, *parts):
    if not seq:
        return None
    return seq[int(_rand(seed, *parts) * len(seq)) % len(seq)]


def _at(day, hour_float):
    hour = int(hour_float)
    minute = int((hour_float - hour) * 60)
    second = int(((hour_float - hour) * 60 - minute) * 60)
    return datetime.datetime(
        day.year, day.month, day.day, min(hour, 23), min(minute, 59), min(second, 59)
    )


def _cumulative_weights(fields, rows, path):
    col = next((c for c, name in fields.items() if name == "weight"), None)
    if col is None:
        return None
    total = 0.0
    out = []
    for n, row in enumerate(rows, 1):
        raw = row[col - 1] if col <= len(row) else ""
        try:
            weight = float(raw)
        except ValueError:
            raise ValueError(f"lookup {path} row {n}: weight {raw!r} is not a number")
        if weight < 0:
            raise ValueError(f"lookup {path} row {n}: negative weight {raw!r}")
        total += weight
        out.append(total)
    if total <= 0:
        raise ValueError(f"lookup {path}: weights sum to zero")
    return out


def _read_csv(path, fields=None):
    with open(path, newline="", encoding="utf-8", errors="replace") as fh:
        rows = [r for r in csv.reader(fh) if r]
    if fields and rows:
        declared = [fields[i] for i in sorted(fields)]
        if [c.strip() for c in rows[0]] == declared:
            return rows[1:]
    return rows
