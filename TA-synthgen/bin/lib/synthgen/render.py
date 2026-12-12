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
"""Renderer.render() substitutes a format's host, user, lookup, parent, timestamp and random tokens into a template event deterministically, tracking which tokens never found a value.

Authored by Claude.
"""

import datetime
import hashlib
import random
import re
import string
import struct
import uuid

from .log import log

_INT = re.compile(r"^integer\[(-?\d+):(-?\d+)\]$")
_FLOAT = re.compile(r"^float\[(-?[\d.]+):(-?[\d.]+)\]$")
_STRING = re.compile(r"^string\((\d+)\)$")
_HEX = re.compile(r"^hex\((\d+)\)$")
_LIST = re.compile(r"^list\[(.*)\]$", re.S)


def split_events(text, breaker):
    if not breaker:
        return [line for line in text.split("\n") if line.strip()]
    parts = re.split(f"(?={breaker})", text)
    return [p.strip("\n") for p in parts if p.strip()]


def load_template(path, breaker, sampletype="raw"):
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    events = split_events(text, breaker)
    if sampletype == "csv" and events:
        import csv as _csv
        import io

        rows = list(_csv.reader(io.StringIO(text)))
        header = [c.strip().lower() for c in rows[0]] if rows else []
        if header and header[0] in ("_raw", "raw"):
            events = [r[0] for r in rows[1:] if r and r[0].strip()]
    return events


class Renderer:
    def __init__(self, world, suspect=None):
        self.world = world
        self._token_stats = {}
        self._suspect = dict(suspect or {})
        # A quiet render (a parent re-rendered so a child can read it) goes
        # through this reference, taken now, rather than the module global:
        # an audit that wraps `_sub_group1` to trace which tokens fired then
        # sees only the event it asked for, not the parent behind it.
        self._sub_quiet = _sub_group1

    def token_stats(self):
        return {
            key: {
                "calls": calls,
                "substitutions": subs,
                "novalue": novalue,
                "label": label,
            }
            for key, (calls, subs, novalue, label) in self._token_stats.items()
        }

    def report_unmatched(self):
        for key, st in sorted(self._token_stats.items()):
            calls, subs, novalue, label = st
            if subs or not calls:
                continue
            if novalue >= calls:
                log(
                    "WARN",
                    f"{key[0]} {label}: never had a value to substitute in {calls} "
                    "rendered event(s) -- the field keeps the sample's own "
                    "value",
                )
            elif key in self._suspect:
                log(
                    "WARN",
                    f"{key[0]} {label}: matches none of the {self._suspect[key][1]} "
                    f"template events its stanza can see, and fired on none of the "
                    f"{calls} events rendered here either -- the field it was meant "
                    "to fill keeps the sample's own value",
                )

        self._token_stats = {}

    def _note(self, spec, binding, subs=0, novalue=False):
        st = self._token_stats.get((spec.name, binding.token))
        if st is None:
            st = [0, 0, 0, binding.label()]
            self._token_stats[(spec.name, binding.token)] = st
        st[0] += 1
        st[1] += subs
        if novalue:
            st[2] += 1

    def render(
        self,
        spec,
        template,
        when,
        host=None,
        user=None,
        key=None,
        parent_text=None,
        lookup_key=None,
        quiet=False,
    ):
        """`parent_text` is the parent event's rendered text, read by `parent`
        tokens. `lookup_key`, when given, keys every lookup draw instead of
        `key` -- a derived event passes its chain root's key so the whole
        chain draws the same rows. `quiet` renders without recording token
        statistics, for a parent re-rendered on a child's behalf."""
        rng = random.Random(_seed_int(key if key is not None else (spec.name, when.isoformat())))
        lookups = {}
        text = template
        note = (lambda *a, **kw: None) if quiet else self._note
        sub = self._sub_quiet if quiet else _sub_group1
        if lookup_key is None:
            lookup_key = key if key is not None else when
        for binding in spec.tokens:
            if binding.kind == "host":
                if host is None:
                    note(spec, binding, novalue=True)
                    continue
                value = host.get(binding.arg)
            elif binding.kind == "user":
                if user is None:
                    note(spec, binding, novalue=True)
                    continue
                value = user.get(binding.arg)
            elif binding.kind == "lookup":
                lookup_name, field = binding.arg
                if lookup_name not in lookups:
                    lookups[lookup_name] = self.world.lookup(lookup_name, lookup_key)
                value = lookups[lookup_name].get(field, "")
            elif binding.kind == "parent":
                if parent_text is None:
                    note(spec, binding, novalue=True)
                    continue
                value = _parent_value(binding.arg, parent_text)
            elif binding.kind == "timestamp":
                value = _strftime(_shifted(when, binding, key, spec), binding.arg)
            elif binding.kind == "utctimestamp":
                shifted = _shifted(when, binding, key, spec)
                value = _strftime(shifted.astimezone(datetime.timezone.utc), binding.arg)
            elif binding.kind == "random":
                value = _random_value(binding.arg, rng)
            elif binding.kind == "static":
                value = binding.arg
            else:
                continue
            if value is None:
                note(spec, binding, novalue=True)
                continue
            text, subs = sub(binding.regex, text, str(value))
            note(spec, binding, subs=subs)
        return text


def _parent_value(regex, parent_text):
    """Group 1 of the regex's first match in the parent's rendered text, the
    whole match when it has no group, or None when it matches nothing."""
    m = regex.search(parent_text)
    if m is None:
        return None
    if m.re.groups >= 1 and m.group(1) is not None:
        return m.group(1)
    return m.group(0)


def _shifted(when, binding, key, spec):
    """The event time moved by the token's offset. A range draws from its own
    generator, seeded by the event key and the token, so adding an offset to
    one token never shifts another token's random draw."""
    if binding.offset is None:
        return when
    low, high = binding.offset
    if low == high:
        seconds = low
    else:
        base = key if key is not None else (spec.name, when.isoformat())
        seconds = random.Random(_seed_int((base, "offset", binding.token))).randint(low, high)
    return when + datetime.timedelta(seconds=seconds)


def _sub_group1(regex, text, value):

    def repl(match):
        if match.re.groups >= 1 and match.group(1) is not None:
            start, end = match.span(1)
            whole = match.group(0)
            offset = match.start()
            return whole[: start - offset] + value + whole[end - offset :]
        return value

    return regex.subn(repl, text)


def _strftime(when, fmt):
    if fmt == "%s":
        return str(int(when.timestamp()))
    return when.strftime(fmt)


def _random_value(spec, rng):
    spec = (spec or "").strip()
    if spec == "guid":
        return str(uuid.UUID(int=rng.getrandbits(128), version=4))
    if spec == "ipv4":
        return f"{rng.randint(10, 223)}.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}"
    if spec == "ipv6":
        return ":".join(f"{rng.randint(0, 0xFFFF):04x}" for _ in range(8))
    if spec == "mac":
        return ":".join(f"{rng.randint(0, 255):02x}" for _ in range(6))
    m = _INT.match(spec)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        return rng.randint(min(lo, hi), max(lo, hi))
    m = _FLOAT.match(spec)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        digits = len(m.group(1).partition(".")[2])
        return round(rng.uniform(min(lo, hi), max(lo, hi)), digits or 1)
    m = _STRING.match(spec)
    if m:
        n = int(m.group(1))
        return "".join(rng.choice(string.ascii_letters) for _ in range(n))
    m = _HEX.match(spec)
    if m:
        n = int(m.group(1))
        return "".join(rng.choice("0123456789ABCDEF") for _ in range(n))
    m = _LIST.match(spec)
    if m:
        import json

        try:
            values = json.loads("[" + m.group(1) + "]")
        except ValueError:
            return spec
        return rng.choice(values) if values else ""
    return spec


def _seed_int(key):
    digest = hashlib.blake2b(repr(key).encode("utf-8"), digest_size=8).digest()
    return struct.unpack("<Q", digest)[0]
