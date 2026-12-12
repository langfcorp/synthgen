"""Behaviours this pack adds to synthgen."""

import datetime
import hashlib
import struct

from synthgen.behaviours import Behaviour, register
from synthgen.planner import PlannedEvent


def _unit(*parts):
    """A deterministic draw in [0, 1) from the given parts."""
    key = "\x1f".join(str(p) for p in parts).encode("utf-8")
    digest = hashlib.blake2b(key, digest_size=8).digest()
    return struct.unpack("<Q", digest)[0] / float(1 << 64)


@register
class WeekdayBatch(Behaviour):
    """Once per host on working days only, at a set local hour.

    For a nightly batch job, a backup or a report run that a scheduler
    starts on Monday to Friday and never at a weekend.
    """

    name = "acme_weekday_batch"
    params = (
        ("cohort", "which host cohort runs the job (default: servers)"),
        ("at", "local hour the job starts (default: 2.0)"),
        ("spread", "minutes the start drifts by, host to host (default: 20)"),
    )

    def plan(self, ctx, source, day):
        if day.weekday() >= 5:
            return []
        hosts = getattr(ctx.world, source.cohort or "servers", None) or []
        at = float(source.get("at", "2.0"))
        spread = float(source.get("spread", "20"))
        midnight = datetime.datetime(day.year, day.month, day.day)
        out = []
        for host in hosts:
            drift = _unit(ctx.seed, source.identity, host.machinename, day.isoformat())
            when = midnight + datetime.timedelta(hours=at, minutes=drift * spread)
            key = (source.identity, host.machinename, day.isoformat())
            out.append(PlannedEvent(when, source.identity, host, None, key))
        return out
