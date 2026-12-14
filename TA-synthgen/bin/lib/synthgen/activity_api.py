"""Validation, sample handling and conf-writing for the activity-authoring page: checks a draft activity, format and sample, writes their stanzas, and previews rendered events.

Authored by Claude.
"""

import csv
import datetime
import io
import os
import random
import re
from collections import OrderedDict

from . import behaviours, conf
from . import setup_api
from .formats import REPLACEMENT_TYPES, TIMESTAMP_TYPES, _split_file_col, parse_offset
from .catalogue import _burst, _float, _positive_int, _truthy, activity_identity
from .render import _random_value, load_template, split_events
from .world import (
    HOST_KINDS,
    Host,
    User,
    _CohortResolver,
    _field_map,
    _read_csv,
    list_worlds,
)

SAMPLE_MAX_BYTES = 5 * 1024 * 1024

SAMPLE_PREVIEW_BYTES = 256 * 1024

SPLIT_PREVIEW_MAX_EVENTS = 500

PREVIEW_EVENTS_DEFAULT = 20
PREVIEW_EVENTS_MAX = 200

_SAMPLE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
SAMPLE_NAME_HINT = (
    "letters, digits, '_', '-' and '.', starting with a letter or digit, 128 characters or fewer"
)

_ACTIVITY_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@-]*$")

_TOKEN_KEY = re.compile(r"^token\.(\d+)\.(token|replacementType|replacement|offset)$")

_SHARED_ACTIVITY_KEYS = frozenset(
    (
        "behaviour",
        "format",
        "world",
        "disabled",
        "identity",
        "label",
        "only",
    )
)

_TYPES = {
    "disabled": "<boolean>",
    "per_user_hour": "<number>",
    "always_on": "<boolean>",
    "floor": "<number>",
    "host_from_user": "<boolean>",
    "cycle": "<integer>",
    "all_variants": "<boolean>",
    "start": "<number>",
    "end": "<number>",
    "per_pass": "<integer>",
    "chance": "<number>",
    "drift": "<number>",
    "drift_hosts": "<number>",
}


def _type_for(key):
    return _TYPES.get(key, "<string>")


_BOOL_STRINGS = frozenset(("0", "1", "true", "false", "yes", "no"))


class Conflict(ValueError):
    def __init__(self, message, payload=None):
        super().__init__(message)
        self.payload = payload or {}


def _count_lines(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return sum(1 for _ in fh)
    except OSError:
        return 0


def list_samples(apps_root):
    out = []
    for app in sorted(os.listdir(apps_root)):
        directory = os.path.join(apps_root, app, "samples")
        if not os.path.isdir(directory):
            continue
        disabled_app = conf.app_disabled(apps_root, app)
        for name in sorted(os.listdir(directory)):
            path = os.path.join(directory, name)
            if not os.path.isfile(path):
                continue
            try:
                st = os.stat(path)
            except OSError:
                continue
            out.append(
                {
                    "app": app,
                    "file": name,
                    "path": path,
                    "bytes": st.st_size,
                    "mtime": int(st.st_mtime),
                    "lines": _count_lines(path),
                    "disabled_app": disabled_app,
                }
            )
    return out


def _sample_path(apps_root, app, file, what):
    """The path of `<app>/samples/<file>`, refusing any app or file name from
    a request that would reach outside that directory."""
    app = setup_api._clean(app)
    file = setup_api._clean(file)
    if not app or not file:
        raise ValueError(f"{what}: app and file are both required")
    app = setup_api.checked_app(app)
    path = setup_api.confined_path(os.path.join(apps_root, app, "samples"), file)
    if path is None:
        raise ValueError(f"{what}: {file!r} is not a file in {app}/samples")
    return path


def read_sample(apps_root, app, file):
    path = _sample_path(apps_root, app, file, "sample")
    app, file = setup_api._clean(app), setup_api._clean(file)
    if not os.path.isfile(path):
        raise ValueError(f"sample {app}/{file} does not exist (looked in {path})")
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        raw = fh.read(SAMPLE_PREVIEW_BYTES + 1)
    truncated = len(raw) > SAMPLE_PREVIEW_BYTES
    if truncated:
        raw = raw[:SAMPLE_PREVIEW_BYTES]
    return {
        "app": app,
        "file": file,
        "path": path,
        "text": raw.decode("utf-8", errors="replace"),
        "bytes": size,
        "truncated": truncated,
    }


def save_sample(apps_root, draft):
    draft = draft or {}
    app = setup_api.target_app(apps_root, draft)

    file = setup_api._clean(draft.get("file"))
    if not file or not _SAMPLE_NAME.match(file) or len(file) > 128:
        raise ValueError(f"sample filename {file!r} is not usable: {SAMPLE_NAME_HINT}")

    samples_dir = os.path.join(apps_root, app, "samples")
    path = os.path.join(samples_dir, file)
    real_dir = os.path.realpath(samples_dir)
    real_path = os.path.realpath(path)
    if os.path.commonpath([real_dir, real_path]) != real_dir:
        raise ValueError(
            f"sample {file!r} would not stay inside {samples_dir} -- refusing to write it"
        )

    text = draft.get("text")
    if not isinstance(text, str):
        raise ValueError("sample: text is required")
    encoded = text.encode("utf-8")
    if len(encoded) > SAMPLE_MAX_BYTES:
        raise ValueError(
            f"sample text is {len(encoded)} bytes, over the {SAMPLE_MAX_BYTES} byte limit"
        )
    if b"\x00" in encoded:
        raise ValueError("sample text contains a NUL byte, which a sample file may not")

    exists = os.path.isfile(path)
    if exists and not draft.get("overwrite"):
        st = os.stat(path)
        raise Conflict(
            f"{file} already exists in {app} -- overwrite it, or pick another name",
            {"exists": {"bytes": st.st_size, "mtime": int(st.st_mtime)}},
        )

    os.makedirs(samples_dir, exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(encoded)

    return {
        "app": app,
        "file": file,
        "path": path,
        "bytes": len(encoded),
        "created": not exists,
    }


def split_preview(apps_root, draft):
    draft = draft or {}
    text = draft.get("text")
    if text is None:
        app = setup_api._clean(draft.get("app"))
        file = setup_api._clean(draft.get("file"))
        if not app or not file:
            raise ValueError("split_preview: need either `text`, or `app` and `file`")
        path = _sample_path(apps_root, app, file, "split_preview")
        if not os.path.isfile(path):
            raise ValueError(f"sample {app}/{file} does not exist (looked in {path})")
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()

    breaker = setup_api._clean(draft.get("breaker"))
    sampletype = setup_api._clean(draft.get("sampletype")) or "raw"

    events = split_events(text, breaker)
    if sampletype == "csv" and events:
        rows = list(csv.reader(io.StringIO(text)))
        header = [c.strip().lower() for c in rows[0]] if rows else []
        if header and header[0] in ("_raw", "raw"):
            events = [r[0] for r in rows[1:] if r and r[0].strip()]

    total = len(events)
    return {
        "count": total,
        "events": events[:SPLIT_PREVIEW_MAX_EVENTS],
        "truncated": total > SPLIT_PREVIEW_MAX_EVENTS,
    }


def describe_behaviours(apps_root):
    behaviours.load_plugins(apps_root)
    return [
        {
            "name": name,
            "description": description,
            "params": [{"key": key, "description": desc} for key, desc in params],
        }
        for name, description, params in behaviours.describe()
    ]


def _resolve_world(name, stanza, known_worlds):
    explicit = (stanza.get("world") or "").strip()
    if explicit:
        return explicit
    scoped = conf.strip_kind(name)
    prefix = scoped.split(":", 1)[0] if ":" in scoped else ""
    if prefix and prefix in known_worlds:
        return prefix
    if len(known_worlds) == 1:
        return known_worlds[0]
    return None


def _parse_tokens(stanza):
    grouped = {}
    for key, value in stanza.items():
        m = _TOKEN_KEY.match(key)
        if m:
            grouped.setdefault(int(m.group(1)), {})[m.group(2)] = value
    out = []
    for n in sorted(grouped):
        t = grouped[n]
        if not t.get("token"):
            continue
        raw_type = t.get("replacementType", "")
        out.append(
            {
                "n": n,
                "token": t.get("token", ""),
                "replacementType": setup_api.REPLACEMENT_TYPE_ALIASES.get(raw_type, raw_type),
                "replacementTypeRaw": raw_type,
                "replacement": t.get("replacement", ""),
                "offset": t.get("offset", ""),
            }
        )
    return out


def _sample_of(formats_conf, format_name):
    stanza = (formats_conf or {}).get(format_name)
    return stanza.get("sample", "") if stanza is not None else ""


def _sample_app_of(formats_conf, format_name):
    stanza = (formats_conf or {}).get(format_name)
    if stanza is None:
        return ""
    return stanza.get("sample_app") or stanza.app


def describe_catalogue(apps_root, world=None, apps=None):
    world = setup_api._clean(world)

    world_conf, activities_conf, formats_conf = conf.load_synthgen(apps_root, apps)
    known_worlds = [w[0] for w in list_worlds(world_conf)]

    activities = []
    for name, stanza in activities_conf.items():
        resolved_world = _resolve_world(name, stanza, known_worlds)
        if world and resolved_world != world:
            continue
        scoped = conf.strip_kind(name)
        activity_suffix = scoped.split(":", 1)[1] if ":" in scoped else scoped
        identity = activity_identity(name, stanza)
        params = OrderedDict(
            (k, v) for k, v in stanza.items() if k not in _SHARED_ACTIVITY_KEYS and v != ""
        )
        activities.append(
            {
                "stanza": name,
                "world": resolved_world or "",
                "activity": activity_suffix,
                "app": stanza.app,
                "behaviour": stanza.get("behaviour", ""),
                "sample": _sample_of(formats_conf, stanza.get("format", "")),
                "sample_app": _sample_app_of(formats_conf, stanza.get("format", "")),
                "format": stanza.get("format", ""),
                "label": stanza.get("label") or identity,
                "identity": identity,
                "only": stanza.get("only", ""),
                "disabled": _truthy(stanza.get("disabled", "0")),
                "params": params,
            }
        )

    format_rows = []
    for name, stanza in formats_conf.items():
        scoped = conf.strip_kind(name)
        if world and not (scoped == world or scoped.startswith(world + ":")):
            continue
        format_rows.append(
            {
                "stanza": name,
                "app": stanza.app,
                "index": stanza.get("index", ""),
                "sourcetype": stanza.get("sourcetype", ""),
                "source": stanza.get("source", ""),
                "host": stanza.get("host", ""),
                "host_authoritative": _truthy(stanza.get("host_authoritative", "0")),
                "breaker": stanza.get("breaker", ""),
                "sample": stanza.get("sample", ""),
                "sample_app": stanza.get("sample_app") or stanza.app,
                "sampletype": stanza.get("sampletype", ""),
                "emit_lines": _truthy(stanza.get("emit_lines", "0")),
                "description": stanza.get("description", ""),
                "tokens": _parse_tokens(stanza),
            }
        )

    inputs_conf = conf.load_merged(apps_root, "inputs", apps)
    inputs = []
    for name, stanza in inputs_conf.items():
        if not name.startswith("synthgen://"):
            continue
        input_world = stanza.get("world", "")
        if world and input_world != world:
            continue
        inputs.append(
            {
                "name": name[len("synthgen://") :],
                "app": stanza.app,
                "world": input_world,
                "disabled": _truthy(stanza.get("disabled", "0")),
                "interval": stanza.get("interval", ""),
            }
        )

    return {"activities": activities, "formats": format_rows, "inputs": inputs}


def _cohort_summaries(world_conf, prefix, table):
    defs = OrderedDict(
        (name[len(prefix) :], world_conf[name].get("match", "*"))
        for name in world_conf
        if name.startswith(prefix)
    )
    resolver = _CohortResolver(defs, table)
    out = []
    for name in defs:
        entry = {"name": name}
        entry.update(setup_api._resolve_size(resolver, name))
        out.append(entry)
    return out


def world_tables(apps_root, world, apps=None):
    world_id = setup_api._clean(world)
    if not world_id:
        raise ValueError("world_tables: world is required")

    world_conf, activities_conf, _ = conf.load_synthgen(apps_root, apps)
    match = None
    for wid, app, stanza in list_worlds(world_conf):
        if wid == world_id:
            match = (app, stanza)
            break
    if match is None:
        ids = sorted(w[0] for w in list_worlds(world_conf))
        raise ValueError(
            "unknown world {!r} (configured: {})".format(world_id, ", ".join(ids) or "none")
        )
    app, stanza = match
    app_dir = os.path.join(apps_root, app)
    host_fields = _field_map(stanza.get("host_fields"))
    user_fields = _field_map(stanza.get("user_fields"))

    tables = []
    host_rows_raw = []
    user_rows_raw = []
    for role, spec, fields in (
        ("hosts", stanza.get("hosts"), host_fields),
        ("users", stanza.get("users"), user_fields),
    ):
        path = os.path.join(app_dir, spec) if spec else None
        missing = not (path and os.path.isfile(path))
        rows = []
        if not missing:
            try:
                rows = _read_csv(path, fields)
            except (OSError, csv.Error):
                rows, missing = [], True
        if role == "hosts":
            host_rows_raw = rows
        else:
            user_rows_raw = rows
        tables.append(
            {
                "role": role,
                "name": role,
                "basename": os.path.basename(spec) if spec else "",
                "columns": [{"index": i, "name": fields[i]} for i in sorted(fields)],
                "rows": len(rows),
                "missing": missing,
                "weighted": False,
            }
        )

    lookup_prefix = "lookup:" + world_id + ":"
    for stanza_name, lookup_stanza in world_conf.items():
        if not stanza_name.startswith(lookup_prefix):
            continue
        name = stanza_name[len(lookup_prefix) :]
        lfields = _field_map(lookup_stanza.get("fields"))
        file_spec = lookup_stanza.get("file")
        path = os.path.join(apps_root, lookup_stanza.app, file_spec) if file_spec else None
        missing = not (path and os.path.isfile(path))
        rows = []
        if not missing:
            try:
                rows = _read_csv(path, lfields)
            except (OSError, csv.Error):
                rows, missing = [], True
        tables.append(
            {
                "role": "lookup",
                "name": name,
                "basename": os.path.basename(file_spec) if file_spec else "",
                "columns": [{"index": i, "name": lfields[i]} for i in sorted(lfields)],
                "rows": len(rows),
                "missing": missing,
                "weighted": "weight" in lfields.values(),
            }
        )

    host_table = [Host(r, host_fields) for r in host_rows_raw]
    user_table = [User(r, user_fields) for r in user_rows_raw]

    # Every activity stanza of this world, for a derived activity's `parent`
    # picker. Resolved the way load_catalogue does: an explicit `world =`
    # wins, else the stanza name's world segment.
    known = [w[0] for w in list_worlds(world_conf)]
    activities = []
    for name, activity_stanza in activities_conf.items():
        scoped = conf.strip_kind(name)
        explicit = (activity_stanza.get("world") or "").strip()
        prefix = scoped.split(":", 1)[0]
        resolved = explicit or (
            prefix if prefix in known else (known[0] if len(known) == 1 else "")
        )
        if resolved != world_id:
            continue
        activities.append(
            {
                "stanza": name,
                "behaviour": activity_stanza.get("behaviour", ""),
                "label": activity_stanza.get("label", ""),
                "disabled": str(activity_stanza.get("disabled", "0")).strip().lower()
                in ("1", "true", "yes"),
            }
        )

    return {
        "world": world_id,
        "app": app,
        "tables": tables,
        "host_cohorts": _cohort_summaries(world_conf, "cohort:" + world_id + ":", host_table),
        "user_cohorts": _cohort_summaries(world_conf, "usercohort:" + world_id + ":", user_table),
        "host_kinds": list(HOST_KINDS),
        "activities": activities,
    }


def _file_table_map(world_stanza, world_conf, world_id):
    host_fields = _field_map(world_stanza.get("host_fields"))
    user_fields = _field_map(world_stanza.get("user_fields"))
    file_map = {}
    if world_stanza.get("hosts"):
        file_map[os.path.basename(world_stanza["hosts"])] = ("host", len(host_fields))
    if world_stanza.get("users"):
        file_map[os.path.basename(world_stanza["users"])] = ("user", len(user_fields))
    prefix = "lookup:" + world_id + ":"
    for name, lookup_stanza in world_conf.items():
        if not name.startswith(prefix):
            continue
        file_spec = lookup_stanza.get("file")
        if not file_spec:
            continue
        fields = _field_map(lookup_stanza.get("fields"))
        file_map[os.path.basename(file_spec)] = ("lookup", len(fields))
    return file_map


def _check_overlay(
    errors,
    activities_conf,
    formats_conf,
    stanza,
    format_stanza,
    format_ref,
    app,
    draft,
):
    acknowledged = bool(draft.get("acknowledge_overlay"))
    existing = activities_conf.get(stanza)
    if existing is not None and existing.app != app and not acknowledged:
        errors.append(
            f"source [{stanza}] is already defined by {existing.app}. Saving into {app} does not "
            "edit that app -- it layers a local override that wins over it, "
            "and the pack's own values come back the moment the override is "
            f"removed. Save into {existing.app} to edit it in place, or confirm the "
            "override."
        )
    if not format_ref:
        existing_f = formats_conf.get(format_stanza)
        if existing_f is not None and existing_f.app != app and not acknowledged:
            errors.append(
                f"format [{format_stanza}] is already defined by {existing_f.app}. Saving into {app} "
                "does not edit that app -- it layers a local override that "
                "wins over it, and the pack's own values come back the "
                f"moment the override is removed. Save into {existing_f.app} to edit it "
                "in place, or confirm the override."
            )


def _check_token(n, raw, file_map):
    pattern = setup_api._clean(raw.get("token"))
    rtype = setup_api._clean(raw.get("replacementType"))
    rep = raw.get("replacement", "")

    if not pattern:
        return "error", f"token.{n}: no regex given"
    try:
        re.compile(pattern)
    except re.error as exc:
        return "error", f"token.{n} {pattern!r} does not compile: {exc}"

    if rtype not in REPLACEMENT_TYPES:
        return (
            "error",
            f"token.{n}: replacementType {rtype!r} must be one of {', '.join(REPLACEMENT_TYPES)}",
        )

    if rtype in ("file", "mvfile", "seqfile"):
        fname, col = _split_file_col(rep)
        if fname is None:
            return "error", f"token.{n}: replacement {rep!r} is not <file>:<column>"
        entry = file_map.get(fname)
        if entry is None:
            return "error", (
                f"token.{n}: {rep!r} names no table this world registers "
                f"(known: {', '.join(sorted(file_map)) or 'none'})"
            )
        _kind, width = entry
        if col < 1 or col > width:
            return "error", (
                f"token.{n}: {rep!r} asks for column {col} of {fname}, which declares {width}"
            )
    elif rtype == "parent":
        try:
            re.compile(rep)
        except re.error as exc:
            return "error", (
                f"token.{n}: replacement {rep!r} is the regex run over the parent "
                f"event's text, and it does not compile: {exc}"
            )
    offset = setup_api._clean(raw.get("offset"))
    if offset:
        if rtype not in TIMESTAMP_TYPES:
            return "error", f"token.{n}: offset {offset!r} only applies to timestamp tokens"
        if parse_offset(offset) is None:
            return (
                "error",
                f"token.{n}: offset {offset!r} is not a duration such as -3d or a "
                "range such as -12d:-1d",
            )

    elif rtype in ("timestamp", "replaytimestamp", "utctimestamp"):
        if rep != "%s":
            try:
                datetime.datetime.now().strftime(rep)
            except ValueError as exc:
                return "error", f"token.{n}: timestamp format {rep!r} rejected: {exc}"
    elif rtype in ("random", "rated"):
        if _random_value(rep, random.Random(0)) == rep:
            return (
                "warning",
                f"token.{n}: random spec {rep!r} is not recognised -- it renders "
                "as the literal string",
            )

    return "ok", ""


def validate_activity(apps_root, draft, apps=None, *, configuration=None):
    draft = draft or {}
    errors = []
    warnings = []
    app = setup_api.target_app(apps_root, draft)

    world_conf, activities_conf, formats_conf = configuration or conf.load_synthgen(apps_root, apps)
    known_worlds = [w[0] for w in list_worlds(world_conf)]
    world_id = setup_api._clean(draft.get("world"))
    world_stanza = None
    if not world_id:
        errors.append("world: no id given")
    elif world_id not in known_worlds:
        errors.append(
            "world {!r} is not configured (known: {})".format(
                world_id, ", ".join(known_worlds) or "none"
            )
        )
    else:
        world_stanza = world_conf["world:" + world_id]

    activity_id = setup_api._clean(draft.get("activity"))
    if not activity_id:
        errors.append("activity: no id given")
    elif not _ACTIVITY_ID.match(activity_id):
        errors.append(
            f"activity {activity_id!r}: an id may only contain letters, digits, '_', '-', "
            "'.' and '@', with no ':' -- it becomes half of a stanza name "
            "split on ':'"
        )

    stanza = ""
    if world_stanza is not None and activity_id and _ACTIVITY_ID.match(activity_id):
        stanza = f"activity:{world_id}:{activity_id}"

    format_ref = setup_api._clean(draft.get("format_ref"))
    format_stanza = format_ref or (f"format:{world_id}:{activity_id}" if stanza else "")

    if stanza:
        _check_overlay(
            errors,
            activities_conf,
            formats_conf,
            stanza,
            format_stanza,
            format_ref,
            app,
            draft,
        )
        if not _truthy(draft.get("disabled")):
            identity = setup_api._clean(draft.get("identity")) or activity_id
            for other, settings in activities_conf.items():
                if other == stanza or _truthy(settings.get("disabled")):
                    continue
                if (
                    _resolve_world(other, settings, known_worlds) == world_id
                    and activity_identity(other, settings) == identity
                ):
                    errors.append(
                        f"duplicate activity identity {identity!r} in world {world_id!r}: "
                        f"[{other}] and [{stanza}]"
                    )

    behaviours.load_plugins(apps_root)

    behaviour_name = setup_api._clean(draft.get("behaviour"))
    behaviour_obj = None
    if not behaviour_name:
        errors.append("behaviour: no id given")
    else:
        try:
            behaviour_obj = behaviours.get(behaviour_name)
        except KeyError as exc:
            errors.append(str(exc).strip("'"))

    params = draft.get("params") or {}
    if behaviour_obj is not None:
        known_params = OrderedDict(behaviour_obj.params)
        for key in params:
            if key not in known_params:
                warnings.append(
                    "params: {!r} is not a key {} reads (it reads: {}) -- a "
                    "plugin behaviour may still read it raw, so this is a "
                    "warning, not a mistake stopped here".format(
                        key, behaviour_name, ", ".join(known_params) or "nothing"
                    )
                )
        for key, raw_value in params.items():
            value = setup_api._clean(str(raw_value)) if raw_value is not None else ""
            if value == "":
                continue
            key_type = _type_for(key)
            if key == "burst":
                try:
                    _burst(value)
                except ValueError:
                    errors.append(f"params: burst = {value!r} must be positive integers min,max")
            elif key_type == "<integer>":
                try:
                    _positive_int(value)
                except ValueError:
                    errors.append(f"params: {key} = {value!r} must be a positive integer")
            elif key_type == "<number>":
                try:
                    number = _float(value, 0.0)
                    if key == "chance" and not 0 <= number <= 1:
                        errors.append(f"params: chance = {value!r} must be between 0 and 1")
                except ValueError:
                    errors.append(f"params: {key} = {value!r} is not a finite number")
            elif key_type == "<boolean>":
                if value.strip().lower() not in _BOOL_STRINGS:
                    errors.append(
                        f"params: {key} = {value!r} is not a boolean (0/1/true/false/yes/no)"
                    )

        if world_stanza is not None:
            host_cohort_prefix = "cohort:" + world_id + ":"
            user_cohort_prefix = "usercohort:" + world_id + ":"
            host_cohort_names = {
                n[len(host_cohort_prefix) :] for n in world_conf if n.startswith(host_cohort_prefix)
            }
            user_cohort_names = {
                n[len(user_cohort_prefix) :] for n in world_conf if n.startswith(user_cohort_prefix)
            }
            cohort_value = setup_api._clean(str(params.get("cohort", "")))
            if cohort_value and cohort_value not in host_cohort_names:
                errors.append(
                    "params: cohort {!r} is not a host cohort {} defines (has: {})".format(
                        cohort_value,
                        world_id,
                        ", ".join(sorted(host_cohort_names)) or "none",
                    )
                )
            users_value = setup_api._clean(str(params.get("users", "")))
            if users_value and users_value not in user_cohort_names:
                errors.append(
                    "params: users {!r} is not a usercohort {} defines (has: {})".format(
                        users_value,
                        world_id,
                        ", ".join(sorted(user_cohort_names)) or "none",
                    )
                )

        host_kind_value = setup_api._clean(str(params.get("host_kind", "")))
        if host_kind_value and host_kind_value not in HOST_KINDS:
            errors.append(
                "params: host_kind {!r} must be one of {}".format(
                    host_kind_value, ", ".join(HOST_KINDS)
                )
            )

        parent_value = setup_api._clean(str(params.get("parent", "")))
        if behaviour_name == "derived" and not parent_value:
            errors.append(
                "params: parent is required by derived -- the full stanza name of the "
                "activity this one follows, e.g. activity:<world>:<name>"
            )
        if parent_value:
            if parent_value == stanza:
                errors.append("params: parent names this activity itself")
            elif parent_value not in activities_conf:
                same_world = sorted(
                    n
                    for n in activities_conf
                    if n.startswith(f"activity:{world_id}:")
                    or (activities_conf[n].get("world") or "").strip() == world_id
                )
                errors.append(
                    "params: parent {!r} is not an [activity:...] stanza in the merged "
                    "synthgen.conf (in {}: {})".format(
                        parent_value, world_id, ", ".join(same_world) or "none"
                    )
                )

    sample_src = draft.get("format") or {}
    sample = setup_api._clean(sample_src.get("sample"))
    sample_app = setup_api._clean(sample_src.get("sample_app")) or app
    sample_path = None
    if not sample:
        errors.append("sample: no file given")
    else:
        sample_path = os.path.join(apps_root, sample_app, "samples", sample)
        if not os.path.isfile(sample_path):
            errors.append(f"sample: {sample} does not exist (looked in {sample_path})")

    if format_ref and format_ref not in formats_conf:
        errors.append(
            "format_ref {!r} names no [format:...] stanza in the merged "
            "synthgen.conf (known: {})".format(
                format_ref, ", ".join(sorted(formats_conf)) or "none"
            )
        )

    tokens_out = []
    breaker = ""
    sampletype = "raw"
    if format_ref:
        existing_format = (formats_conf or {}).get(format_ref)
        if existing_format is not None:
            breaker = existing_format.get("breaker", "")
            sampletype = existing_format.get("sampletype", "raw") or "raw"
            for t in _parse_tokens(existing_format):
                t = dict(t)
                t["status"] = "ok"
                t["warning"] = ""
                tokens_out.append(t)
    else:
        format_draft = draft.get("format") or {}
        breaker = setup_api._clean(format_draft.get("breaker"))
        sampletype = setup_api._clean(format_draft.get("sampletype")) or "raw"

        if not setup_api._clean(format_draft.get("sourcetype")):
            errors.append("format: sourcetype is required")

        file_map = (
            _file_table_map(world_stanza, world_conf, world_id) if world_stanza is not None else {}
        )

        raw_tokens = format_draft.get("tokens") or []
        for n, raw in enumerate(raw_tokens):
            status, message = _check_token(n, raw, file_map)
            if status == "error":
                errors.append(message)
            elif status == "warning":
                warnings.append(message)
            tokens_out.append(
                {
                    "n": n,
                    "token": setup_api._clean(raw.get("token")),
                    "replacementType": setup_api._clean(raw.get("replacementType")),
                    "replacement": raw.get("replacement", ""),
                    "offset": setup_api._clean(raw.get("offset")),
                    "status": status,
                    "warning": message if status != "ok" else "",
                }
            )

        if not raw_tokens:
            warnings.append(
                "format: no tokens at all -- every event will carry the sample's own values"
            )

    only = setup_api._clean(draft.get("only"))
    if only:
        try:
            only_re = re.compile(only)
        except re.error as exc:
            errors.append(f"only {only!r} does not compile: {exc}")
        else:
            if sample_path and os.path.isfile(sample_path):
                events = load_template(sample_path, breaker, sampletype)
                if not any(only_re.search(e) for e in events):
                    warnings.append(f"only {only!r} matches none of {sample}'s template events")

    return {
        "errors": errors,
        "warnings": warnings,
        "app": app,
        "world": world_id,
        "stanza": stanza,
        "format_stanza": format_stanza,
        "tokens": tokens_out,
    }


def _activity_stanza_kv(draft, result, behaviour_obj):
    kv = OrderedDict()
    kv["behaviour"] = setup_api._clean(draft.get("behaviour"))
    kv["format"] = result["format_stanza"]
    kv["world"] = result["world"]
    label = setup_api._clean(draft.get("label"))
    if label:
        kv["label"] = label
    identity = setup_api._clean(draft.get("identity"))
    if identity:
        kv["identity"] = identity
    only = setup_api._clean(draft.get("only"))
    if only:
        kv["only"] = only
    if _truthy(draft.get("disabled")):
        kv["disabled"] = "1"
    if behaviour_obj is not None:
        params = draft.get("params") or {}
        for key, _desc in behaviour_obj.params:
            raw_value = params.get(key)
            value = setup_api._clean(str(raw_value)) if raw_value not in (None, "") else ""
            if value:
                kv[key] = value
    return kv


def _format_stanza_kv(draft, app=None):
    format_draft = draft.get("format") or {}
    kv = OrderedDict()
    description = setup_api._clean(format_draft.get("description"))
    if description:
        kv["description"] = description
    kv["sample"] = setup_api._clean(format_draft.get("sample"))
    sample_app = setup_api._clean(format_draft.get("sample_app")) or app
    if app and sample_app and sample_app != app:
        kv["sample_app"] = sample_app
    index = setup_api._clean(format_draft.get("index"))
    if index:
        kv["index"] = index
    kv["sourcetype"] = setup_api._clean(format_draft.get("sourcetype"))
    source = setup_api._clean(format_draft.get("source"))
    if source:
        kv["source"] = source
    host = setup_api._clean(format_draft.get("host"))
    if host:
        kv["host"] = host
    if format_draft.get("host_authoritative"):
        kv["host_authoritative"] = "1"
    breaker = setup_api._clean(format_draft.get("breaker"))
    if breaker:
        kv["breaker"] = breaker
    sampletype = setup_api._clean(format_draft.get("sampletype")) or "raw"
    if sampletype != "raw":
        kv["sampletype"] = sampletype
    if format_draft.get("emit_lines"):
        kv["emit_lines"] = "1"
    for n, raw in enumerate(format_draft.get("tokens") or []):
        kv[f"token.{n}.token"] = raw.get("token", "")
        kv[f"token.{n}.replacementType"] = raw.get("replacementType", "")
        kv[f"token.{n}.replacement"] = raw.get("replacement", "")
        if setup_api._clean(raw.get("offset")):
            kv[f"token.{n}.offset"] = setup_api._clean(raw.get("offset"))
    return kv


def _clear_removed_keys(values, previous, managed, defaults):
    # Splunk patches a stanza. Omitted keys, including lower-layer defaults,
    # would still be effective after saving the form.
    for key in previous:
        if key in managed and key not in values:
            values[key] = defaults.get(key, "")


def plan_activity_write(apps_root, draft, apps=None):
    draft = draft or {}
    configuration = conf.load_synthgen(apps_root, apps)
    _, activities, formats = configuration
    result = validate_activity(apps_root, draft, apps, configuration=configuration)
    if result["errors"]:
        result["conf"] = OrderedDict()
        return result

    behaviour_obj = behaviours.get(setup_api._clean(draft.get("behaviour")))
    format_ref = setup_api._clean(draft.get("format_ref"))

    activity = _activity_stanza_kv(draft, result, behaviour_obj)
    previous = activities.get(result["stanza"], {})
    managed = set(_SHARED_ACTIVITY_KEYS)
    managed.update(dict(behaviour_obj.params))
    if previous.get("behaviour") and previous["behaviour"] != activity["behaviour"]:
        try:
            managed.update(dict(behaviours.get(previous["behaviour"]).params))
        except KeyError:
            pass  # Preserve custom keys from plugins that are no longer installed.
    _clear_removed_keys(activity, previous, managed, {"disabled": "0", "host_from_user": "1"})
    stanzas = OrderedDict(((result["stanza"], activity),))
    if not format_ref:
        fmt = _format_stanza_kv(draft, result["app"])
        previous = formats.get(result["format_stanza"], {})
        managed = {
            "sample_app",
            "description",
            "index",
            "source",
            "host",
            "host_authoritative",
            "breaker",
            "sampletype",
            "emit_lines",
        }
        managed.update(key for key in previous if _TOKEN_KEY.match(key))
        _clear_removed_keys(
            fmt,
            previous,
            managed,
            {"host_authoritative": "0", "emit_lines": "0", "sampletype": "raw"},
        )
        stanzas[result["format_stanza"]] = fmt

    conf_out = OrderedDict(((conf.CONF_NAME, stanzas),))

    result["conf"] = conf_out
    return result


def preview_activity(apps_root, draft, apps=None):
    from . import report as report_mod
    from .generator import Generator

    draft = draft or {}
    result = validate_activity(apps_root, draft, apps)
    seed = setup_api._clean(draft.get("seed")) or result["world"] or "synthgen"
    date_str = setup_api._clean(draft.get("date"))
    day = (
        datetime.datetime.strptime(date_str, "%Y-%m-%d").date()
        if date_str
        else datetime.date.today()
    )

    app = result["app"]
    world_id = result["world"]
    stanza = result["stanza"]
    format_ref = setup_api._clean(draft.get("format_ref"))

    collected = []

    def _collect(*args):
        collected.append(" ".join(str(a) for a in args))

    events_out = []
    token_rows = []
    spans = {"index": 0, "count": 0, "template": "", "matches": []}
    volume = {"passes": 0, "fanout": 1.0, "events_per_day": 0, "bytes_per_day": 0}

    behaviour_obj = None
    if stanza:
        try:
            behaviour_obj = behaviours.get(setup_api._clean(draft.get("behaviour")))
        except KeyError:
            behaviour_obj = None

    if stanza and behaviour_obj is not None:
        try:
            sources_kv = _activity_stanza_kv(draft, result, behaviour_obj)
            overlay_stanzas = {stanza: conf.Stanza(sources_kv, app=app)}
            if not format_ref:
                overlay_stanzas[result["format_stanza"]] = conf.Stanza(
                    _format_stanza_kv(draft, app), app=app
                )
            overlay = {conf.CONF_NAME: overlay_stanzas}

            gen = Generator(
                apps_root,
                seed=seed,
                apps=apps,
                world=world_id,
                overlay=overlay,
                only=[stanza],
                log=_collect,
            )
            gen.load()

            activity = gen.catalogue[0] if gen.catalogue else None
            identity = activity.identity if activity is not None else None
            spec_name = (
                activity.format.name
                if activity is not None and activity.format is not None
                else None
            )

            plan = gen.plan_day(day)

            limit = draft.get("limit")
            try:
                limit = int(limit) if limit not in (None, "") else PREVIEW_EVENTS_DEFAULT
            except (TypeError, ValueError):
                limit = PREVIEW_EVENTS_DEFAULT
            limit = max(1, min(limit, PREVIEW_EVENTS_MAX))

            for planned in plan:
                for env in gen.render(planned):
                    when = datetime.datetime.fromtimestamp(env["time"])
                    events_out.append(
                        {
                            "time": when.strftime("%Y-%m-%dT%H:%M:%S"),
                            "epoch": int(env["time"]),
                            "host": env["host"],
                            "user": (planned.user.user_id if planned.user is not None else ""),
                            "index": env["index"],
                            "sourcetype": env["sourcetype"],
                            "source": env["source"],
                            "event": env["event"],
                        }
                    )
                    if len(events_out) >= limit:
                        break
                if len(events_out) >= limit:
                    break

            if spec_name is not None:
                for (src_name, n), st in sorted(gen.renderer.token_stats().items()):
                    if src_name != spec_name:
                        continue
                    warn = ""
                    if st["calls"] and not st["substitutions"]:
                        warn = "{}: never had a value to substitute".format(st["label"])
                    token_rows.append(
                        {
                            "n": n,
                            "label": st["label"],
                            "calls": st["calls"],
                            "substitutions": st["substitutions"],
                            "novalue": st["novalue"],
                            "warning": warn,
                        }
                    )

            variants = gen.templates.get(identity, []) if identity is not None else []
            try:
                template_index = int(draft.get("template_index"))
            except (TypeError, ValueError):
                template_index = 0
            if variants:
                template_index = max(0, min(template_index, len(variants) - 1))
                template_text = variants[template_index]
            else:
                template_index = 0
                template_text = ""

            matches = []
            rendered_text = ""
            if activity is not None and activity.format is not None:
                for binding in activity.format.tokens:
                    for m in binding.regex.finditer(template_text):
                        matches.append({"n": binding.token, "start": m.start(), "end": m.end()})
                sample_host = gen.world.hosts[0] if gen.world.hosts else None
                sample_user = gen.world.users[0] if gen.world.users else None
                rendered_text = gen.renderer.render(
                    activity.format,
                    template_text,
                    datetime.datetime.combine(day, datetime.time(9, 0)),
                    host=sample_host,
                    user=sample_user,
                    key=(stanza, "preview-render", template_index),
                )
            matches.sort(key=lambda m: m["start"])
            spans = {
                "index": template_index,
                "count": len(matches),
                "template": template_text,
                "rendered": rendered_text,
                "matches": matches,
            }

            fanout_map, avg_bytes_map = report_mod.measure_sources(gen, plan)
            passes = len(plan)
            fanout = fanout_map.get(identity, 1.0) if identity is not None else 1.0
            events_per_day = round(passes * fanout)
            bytes_per_day = (
                int(avg_bytes_map.get(identity, 0.0) * events_per_day)
                if identity is not None
                else 0
            )
            volume = {
                "passes": passes,
                "fanout": fanout,
                "events_per_day": events_per_day,
                "bytes_per_day": bytes_per_day,
            }
        except Exception as exc:
            collected.append(f"preview failed: {type(exc).__name__}: {exc}")

    result["log"] = collected
    result["events"] = events_out
    result["tokens"] = token_rows
    result["spans"] = spans
    result["volume"] = volume
    result["seed"] = seed
    result["date"] = day.isoformat()
    return result
