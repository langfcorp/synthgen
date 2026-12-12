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
"""Builds dict rows for every tabular view of a loaded world: behaviours, worlds, activities, volume, hourly, cohorts and preview, shared by CLI and search command.

Authored by Claude.
"""

import datetime
import time

from . import behaviours
from .generator import Generator
from .report import compute_volume_report

FIELDS = {
    "behaviours": ("name", "description", "params", "_time", "_raw"),
    "worlds": ("world", "app", "hosts", "users", "_time", "_raw"),
    "activities": (
        "world",
        "activity",
        "label",
        "app",
        "behaviour",
        "cohort",
        "parent",
        "sample",
        "sourcetype",
        "format",
        "disabled",
        "_time",
        "_raw",
    ),
    "volume": (
        "world",
        "activity",
        "label",
        "cohort",
        "cohort_size",
        "behaviour",
        "parent",
        "events_per_day",
        "bytes_per_day",
        "total_hosts",
        "total_users",
        "_time",
        "_raw",
    ),
    "hourly": ("world", "hour", "events", "_time", "_raw"),
    "cohorts": ("world", "kind", "name", "members", "activities", "_time", "_raw"),
    "preview": (
        "_time",
        "world",
        "synthgen_activity",
        "host",
        "index",
        "sourcetype",
        "source",
        "_raw",
    ),
}

MODES = tuple(FIELDS)


def _day(date):
    if not date:
        return datetime.date.today()
    if isinstance(date, datetime.date):
        return date
    return datetime.datetime.strptime(date, "%Y-%m-%d").date()


def _blank(mode):
    return {key: "" for key in FIELDS[mode]}


def _as_raw(row, mode):
    parts = []
    for key in FIELDS[mode]:
        if key.startswith("_"):
            continue
        value = str(row.get(key, ""))
        parts.append('{}="{}"'.format(key, value.replace("\\", "\\\\").replace('"', '\\"')))
    return " ".join(parts)


def _row(mode, **values):
    row = _blank(mode)
    row.update(values)
    if not row.get("_time"):
        row["_time"] = time.time()
    if not row.get("_raw"):
        row["_raw"] = _as_raw(row, mode)
    return row


def behaviours_rows(apps_root):
    behaviours.load_plugins(apps_root)
    return [
        _row(
            "behaviours",
            name=name,
            description=description,
            params=", ".join(key for key, _desc in params),
        )
        for name, description, params in behaviours.describe()
    ]


def worlds_rows(apps_root, apps=None):
    probe = Generator(apps_root, apps=apps)
    return [
        _row(
            "worlds",
            world=world_id,
            app=app,
            hosts=stanza.get("hosts", ""),
            users=stanza.get("users", ""),
        )
        for world_id, app, stanza in probe.world_index()
    ]


def _worlds_to_load(apps_root, apps, world):
    if world:
        return [world]
    probe = Generator(apps_root, apps=apps)
    return [world_id for world_id, _app, _stanza in probe.world_index()]


def _loaded(apps_root, world_id, scale, seed, apps):
    gen = Generator(apps_root, scale=scale, seed=seed, apps=apps, world=world_id)
    gen.load()
    return gen


def _parent_of(source):
    """The identity of the activity a derived one follows, else blank."""
    parent = getattr(source, "parent_activity", None)
    return parent.identity if parent is not None else ""


def activities_rows(apps_root, world=None, scale=1.0, seed="synthgen", apps=None):
    rows = []
    for world_id in _worlds_to_load(apps_root, apps, world):
        gen = _loaded(apps_root, world_id, scale, seed, apps)
        for source in gen.catalogue:
            spec = source.format
            rows.append(
                _row(
                    "activities",
                    world=world_id,
                    activity=source.identity,
                    label=source.label,
                    app=source.app,
                    behaviour=source.behaviour or "",
                    cohort=source.cohort or source.users or "",
                    parent=_parent_of(source),
                    sample=source.sample or "",
                    sourcetype=spec.sourcetype if spec is not None else "",
                    format=spec.name if spec is not None else "",
                    disabled=1 if source.disabled else 0,
                )
            )
    return rows


def _cohort_size(gen, source):
    name = source.cohort or source.users
    if not name:
        return ""
    pool = getattr(gen.world, name, None)
    return len(pool) if pool is not None else ""


def volume_rows(apps_root, world=None, date=None, scale=1.0, seed="synthgen", apps=None):
    day = _day(date)
    rows = []
    for world_id in _worlds_to_load(apps_root, apps, world):
        gen = _loaded(apps_root, world_id, scale, seed, apps)
        report = compute_volume_report(gen, day)
        for identity, (count, size) in report["per_source"].items():
            source = gen.by_identity[identity]
            rows.append(
                _row(
                    "volume",
                    world=world_id,
                    activity=identity,
                    label=source.label,
                    cohort=source.cohort or source.users or "",
                    cohort_size=_cohort_size(gen, source),
                    behaviour=source.behaviour or "",
                    parent=_parent_of(source),
                    events_per_day=count,
                    bytes_per_day=size,
                )
            )
        rows.append(
            _row(
                "volume",
                world=world_id,
                activity="__total__",
                events_per_day=report["total_events"],
                bytes_per_day=report["total_bytes"],
                total_hosts=len(gen.world.hosts),
                total_users=len(gen.world.users),
            )
        )
    return rows


def hourly_rows(apps_root, world=None, date=None, scale=1.0, seed="synthgen", apps=None):
    day = _day(date)
    rows = []
    for world_id in _worlds_to_load(apps_root, apps, world):
        gen = _loaded(apps_root, world_id, scale, seed, apps)
        report = compute_volume_report(gen, day)
        for hour in range(24):
            rows.append(
                _row(
                    "hourly",
                    world=world_id,
                    hour=hour,
                    events=round(report["per_hour"].get(hour, 0)),
                )
            )
    return rows


def cohorts_rows(apps_root, world=None, scale=1.0, seed="synthgen", apps=None):
    rows = []
    for world_id in _worlds_to_load(apps_root, apps, world):
        gen = _loaded(apps_root, world_id, scale, seed, apps)
        used = {}
        for source in gen.by_identity.values():
            for name in (source.cohort, source.users):
                if name:
                    used[name] = used.get(name, 0) + 1
        for kind, cohorts in (
            ("host cohort", gen.world.host_cohorts),
            ("user cohort", gen.world.user_cohorts),
        ):
            for name in sorted(cohorts):
                rows.append(
                    _row(
                        "cohorts",
                        world=world_id,
                        kind=kind,
                        name=name,
                        members=len(cohorts[name]),
                        activities=used.get(name, 0),
                    )
                )
    return rows


def preview_rows(apps_root, world=None, date=None, scale=1.0, seed="synthgen", apps=None, count=25):
    day = _day(date)
    limit = max(0, count)
    rows = []

    for world_id in _worlds_to_load(apps_root, apps, world):
        gen = _loaded(apps_root, world_id, scale, seed, apps)
        plan = gen.plan_day(day)
        now = datetime.datetime.now()
        upcoming = [p for p in plan if p.when >= now]
        earlier = [p for p in plan if p.when < now]

        world_rows = []
        for planned in upcoming + earlier[::-1]:
            if len(world_rows) >= limit:
                break
            for env in gen.render(planned):
                world_rows.append(
                    _row(
                        "preview",
                        _time=env["time"],
                        world=world_id,
                        synthgen_activity=planned.source,
                        host=env["host"],
                        index=env["index"],
                        sourcetype=env["sourcetype"],
                        source=env["source"],
                        _raw=env["event"],
                    )
                )
        world_rows = world_rows[:limit]
        world_rows.sort(key=lambda r: r["_time"])
        rows.extend(world_rows)

    return rows


DISPATCH = {
    "behaviours": behaviours_rows,
    "worlds": worlds_rows,
    "activities": activities_rows,
    "volume": volume_rows,
    "hourly": hourly_rows,
    "cohorts": cohorts_rows,
    "preview": preview_rows,
}
