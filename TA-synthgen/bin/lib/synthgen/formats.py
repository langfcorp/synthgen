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
"""load_specs() turns [format:...] stanzas into FormatSpec objects, compiling each token.N replacement into a Binding against the world's host, user and lookup tables, or against the parent event's rendered text.

Authored by Claude.
"""

import os
import re
from collections import OrderedDict

REPLACEMENT_TYPES = (
    "file",
    "mvfile",
    "seqfile",
    "timestamp",
    "replaytimestamp",
    "utctimestamp",
    "random",
    "rated",
    "static",
    "parent",
)


TIMESTAMP_TYPES = ("timestamp", "replaytimestamp", "utctimestamp")

_DURATION = re.compile(r"^\s*([+-]?)(\d+)([smhd])\s*$")
_DURATION_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def _duration(text):
    m = _DURATION.match(text)
    if not m:
        return None
    sign, amount, unit = m.groups()
    seconds = int(amount) * _DURATION_SECONDS[unit]
    return -seconds if sign == "-" else seconds


def parse_offset(text):
    """`-3d` or a range `-12d:-1d` -> (low, high) seconds, or None if malformed.

    A timestamp token with an offset renders the event time moved by it: a
    vulnerability published a few days before the scan that found it, a feed
    version a day older than the scan. A range is drawn per event.
    """
    parts = str(text).split(":")
    if len(parts) not in (1, 2):
        return None
    bounds = [_duration(part) for part in parts]
    if any(b is None for b in bounds):
        return None
    return min(bounds), max(bounds)


class Binding:
    __slots__ = ("arg", "kind", "offset", "regex", "rtype", "token")

    def __init__(self, regex, kind, arg, token=None, rtype=None, offset=None):
        self.regex = re.compile(regex)
        self.kind = kind
        self.arg = arg
        self.token = token
        self.rtype = rtype
        self.offset = offset

    def label(self):
        return "token.{} ({})".format(
            "?" if self.token is None else self.token,
            self.rtype or self.kind,
        )

    def __repr__(self):
        return f"Binding({self.kind}, {self.arg}, {self.regex.pattern!r})"


class FormatSpec:
    __slots__ = (
        "app",
        "breaker",
        "emit_lines",
        "host",
        "host_authoritative",
        "index",
        "name",
        "sample",
        "sample_app",
        "sampletype",
        "source",
        "sourcetype",
        "tokens",
        "warnings",
    )

    def __init__(self, name, stanza):
        self.name = name
        self.app = getattr(stanza, "app", None)
        self.sample = stanza.get("sample")
        self.sample_app = stanza.get("sample_app") or self.app
        self.index = stanza.get("index") or "main"
        self.sourcetype = stanza.get("sourcetype", "eventgen")
        self.source = stanza.get("source") or "synthgen:" + name
        self.breaker = stanza.get("breaker")
        self.sampletype = stanza.get("sampletype") or "raw"
        self.host = stanza.get("host")
        self.host_authoritative = stanza.get("host_authoritative", "0") == "1"
        self.emit_lines = stanza.get("emit_lines", "0") == "1"
        self.tokens = []
        self.warnings = []

    def __repr__(self):
        return f"FormatSpec({self.name}, {self.sourcetype}, {len(self.tokens)} tokens)"


def _split_file_col(replacement):
    path, _, col = replacement.rpartition(":")
    if not path or not col.isdigit():
        return None, None
    return os.path.basename(path.replace("\\", "/")), int(col)


def _file_map(world):
    file_map = {
        os.path.basename(world.hosts_file): ("host", world.host_fields),
        os.path.basename(world.users_file): ("user", world.user_fields),
    }
    for name, table in world.lookups.items():
        file_map[os.path.basename(table["file"])] = ("lookup", (name, table["fields"]))
    return file_map


def _tokens(stanza, file_map, name="<unknown>"):
    grouped = {}
    for key, value in stanza.items():
        m = re.match(r"^token\.(\d+)\.(token|replacementType|replacement|offset)$", key)
        if m:
            grouped.setdefault(int(m.group(1)), {})[m.group(2)] = value

    out, warnings = [], []
    for n in sorted(grouped):
        t = grouped[n]
        pattern = t.get("token")
        rtype = t.get("replacementType", "")
        rep = t.get("replacement", "")
        if not pattern:
            continue

        label = f"token.{n} ({rtype or '?'})"

        offset = None
        if t.get("offset", "").strip():
            if rtype not in TIMESTAMP_TYPES:
                warnings.append(
                    f"{name} {label}: offset {t['offset']!r} only applies to "
                    f"{', '.join(TIMESTAMP_TYPES)} tokens -- it is ignored"
                )
            else:
                offset = parse_offset(t["offset"])
                if offset is None:
                    warnings.append(
                        f"{name} {label}: offset {t['offset']!r} is not a duration "
                        "such as -3d or a range such as -12d:-1d -- it is ignored "
                        "and the token renders the event's own time"
                    )

        if rtype in ("file", "mvfile", "seqfile"):
            fname, col = _split_file_col(rep)
            entry = file_map.get(fname)
            if fname is None:
                warnings.append(
                    f"{name} {label}: replacement {rep!r} is not <file>:<column> "
                    "-- the token is dropped and the field keeps "
                    "the sample's own value"
                )
            elif entry is None:
                known = ", ".join(sorted(file_map)) or "none"
                warnings.append(
                    f"{name} {label}: {rep!r} names no table this world registers "
                    f"(known: {known}) -- the token is dropped and the "
                    "field keeps the sample's own value"
                )
            else:
                kind, table = entry
                fields = table[1] if kind == "lookup" else table
                if col not in fields:
                    warnings.append(
                        f"{name} {label}: {rep!r} asks for column {col} of {fname}, which "
                        f"declares {len(fields)} -- the token is dropped and "
                        "the field keeps the sample's own value"
                    )
                elif kind == "lookup":
                    lookup_name, _ = table
                    out.append(Binding(pattern, "lookup", (lookup_name, fields[col]), n, rtype))
                else:
                    out.append(Binding(pattern, kind, table[col], n, rtype))
        elif rtype in ("timestamp", "replaytimestamp"):
            out.append(Binding(pattern, "timestamp", rep, n, rtype, offset))
        elif rtype == "utctimestamp":
            out.append(Binding(pattern, "utctimestamp", rep, n, rtype, offset))
        elif rtype in ("random", "rated"):
            out.append(Binding(pattern, "random", rep, n, rtype))
        elif rtype == "static":
            out.append(Binding(pattern, "static", rep, n, rtype))
        elif rtype == "parent":
            # The replacement is a regex run over the parent event's rendered
            # text; group 1 (or the whole match) is the value. Only a
            # `derived` activity's events have a parent -- on any other the
            # token never has a value and the field keeps the sample's own.
            try:
                parent_regex = re.compile(rep)
            except re.error as exc:
                warnings.append(
                    f"{name} {label}: replacement {rep!r} is not a valid regex ({exc}) "
                    "-- the token is dropped and the field keeps the sample's own value"
                )
            else:
                out.append(Binding(pattern, "parent", parent_regex, n, rtype))
        else:
            warnings.append(
                f"{name} {label}: unknown replacementType {rtype!r} -- the token is "
                "dropped and the field keeps the sample's own value"
            )
    return out, warnings


def load_specs(formats_conf, world):
    file_map = _file_map(world)
    specs = OrderedDict()
    for name, stanza in formats_conf.items():
        spec = FormatSpec(name, stanza)
        spec.tokens, spec.warnings = _tokens(stanza, file_map, name)
        specs[name] = spec
    return specs
