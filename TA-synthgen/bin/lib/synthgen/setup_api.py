"""Validation and conf-writing half of the World builder page: reads config back for the form, checks a draft world against the engine's rules, emits stanzas.

Authored by Claude.
"""

import csv
import math
import os
import re
from collections import OrderedDict

from . import conf, inventory
from .formats import REPLACEMENT_TYPES
from .conf import app_disabled
from .world import (
    _CohortResolver,
    _RESERVED,
    _SCHEDULE_DEFAULTS,
    _field_map,
    _read_csv,
    Host,
    HOST_KINDS,
    User,
    cohort_errors,
    list_worlds,
)

REPLACEMENT_TYPE_ALIASES = {
    "mvfile": "file",
    "seqfile": "file",
    "replaytimestamp": "timestamp",
    "rated": "random",
}

REPLACEMENT_TYPES_OFFERED = tuple(t for t in REPLACEMENT_TYPES if t not in REPLACEMENT_TYPE_ALIASES)

DEFAULT_APP = "TA-synthgen"

#: Most hosts, or people, one generate_inventory call writes.
INVENTORY_MAX = 100000

RESERVED_APPS = frozenset(
    (
        "system",
        "search",
        "splunk_monitoring_console",
        "splunk_instrumentation",
        "launcher",
        "learned",
        "user-prefs",
        "alert_logevent",
        "alert_webhook",
        "introspection_generator_addon",
        "splunk_httpinput",
        "splunk_gdi",
        "splunk_secure_gateway",
        "splunk_internal_metrics",
        "splunk_rapid_diag",
        "SplunkLightForwarder",
        "SplunkForwarder",
        "legacy",
        "framework",
        "appsbrowser",
        "python_upgrade_readiness_app",
    )
)

_WORLD_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_COHORT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_LOOKUP_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_APP_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")

COHORT_KINDS = ("cohort", "usercohort")

RANDOM_SPECS = (
    {"format": "guid", "label": "guid -- a random UUID4"},
    {"format": "ipv4", "label": "ipv4 -- a random IPv4 address"},
    {"format": "ipv6", "label": "ipv6 -- a random IPv6 address"},
    {"format": "mac", "label": "mac -- a random MAC address"},
    {
        "format": "integer[lo:hi]",
        "label": "integer[lo:hi] -- a random integer, inclusive",
    },
    {
        "format": "float[lo:hi]",
        "label": "float[lo:hi] -- a random float, decimal places match lo",
    },
    {"format": "string(n)", "label": "string(n) -- n random ASCII letters"},
    {"format": "hex(n)", "label": "hex(n) -- n random uppercase hex digits"},
    {"format": "list[a,b,c]", "label": "list[...] -- a random element of a JSON array"},
)

COMMON_TIME_FORMATS = (
    {"format": "%Y-%m-%dT%H:%M:%S", "label": "2026-09-02T09:14:22"},
    {"format": "%Y-%m-%d %H:%M:%S", "label": "2026-09-02 09:14:22"},
    {"format": "%b %d %H:%M:%S", "label": "Sep 02 09:14:22 (syslog)"},
    {"format": "%d/%b/%Y:%H:%M:%S %z", "label": "02/Sep/2026:09:14:22 +0000 (CLF)"},
    {"format": "%s", "label": "1756800862 (epoch seconds)"},
)


def target_app(apps_root, draft):
    app = _clean((draft or {}).get("app")) or DEFAULT_APP
    if not _APP_NAME.match(app):
        raise ValueError(
            f"app {app!r} is not a usable app name: letters, digits, '_', '-' and "
            "'.', starting with a letter or digit"
        )
    if app in RESERVED_APPS:
        raise ValueError(
            f"refusing to write into {app}: it is one of Splunk's own apps. Pick "
            "an existing pack, or name a new app to create."
        )
    if app_disabled(apps_root, app):
        raise ValueError(
            f"refusing to write into {app}: it is disabled, and the engine skips a "
            "disabled app entirely -- a world written there would be read by "
            "nothing. Enable it first, or pick another app."
        )
    return app


def _lookups_dir(apps_root, app):
    return os.path.join(apps_root, app, "lookups")


def list_apps(apps_root):
    out = []
    for app in sorted(os.listdir(apps_root)):
        directory = os.path.join(apps_root, app)
        if not os.path.isdir(directory) or app in RESERVED_APPS:
            continue
        if not _APP_NAME.match(app):
            continue
        if app_disabled(apps_root, app):
            continue
        has_conf = any(
            os.path.isfile(os.path.join(directory, layer, conf.CONF_NAME + ".conf"))
            for layer in ("default", "local")
        )
        out.append(
            {
                "app": app,
                "synthgen": has_conf,
                "is_default": app == DEFAULT_APP,
                "writable": os.access(directory, os.W_OK),
            }
        )
    return out


def _csv_shape(path):
    """A lookup's header, column count and row count, or None when the file
    cannot be read as CSV.

    A NUL byte counts as unreadable explicitly. Python 3.9's csv module raises
    on one and 3.11 onwards parses straight through it, and Splunk ships both
    interpreters, so leaving it to the csv module would make the same file
    appear or vanish depending on which one ran the handler."""
    header = None
    columns = 0
    count = 0
    try:
        with open(path, newline="", encoding="utf-8", errors="replace") as fh:
            for row in csv.reader(_refuse_nul(fh)):
                if not row:
                    continue
                if header is None:
                    header = [c.strip() for c in row]
                columns = max(columns, len(row))
                count += 1
    except (OSError, csv.Error, _NulByte):
        return None
    if header is None:
        return {"header": [], "columns": 0, "rows": 0}
    return {"header": header, "columns": columns, "rows": count - 1}


class _NulByte(ValueError):
    pass


def _refuse_nul(lines):
    """Pass lines through to the csv reader, stopping at the first NUL byte,
    so the file is streamed rather than read whole before parsing."""
    for line in lines:
        if "\x00" in line:
            raise _NulByte()
        yield line


def list_lookups(apps_root):
    out = []
    for app in sorted(os.listdir(apps_root)):
        directory = os.path.join(apps_root, app, "lookups")
        if not os.path.isdir(directory):
            continue
        for name in sorted(os.listdir(directory)):
            if not name.lower().endswith(".csv"):
                continue
            path = os.path.join(directory, name)
            shape = _csv_shape(path)
            if shape is None:
                continue
            entry = {"app": app, "file": name, "path": path}
            entry.update(shape)
            out.append(entry)
    return out


def describe_worlds(apps_root, apps=None):
    world_conf, _, _ = conf.load_synthgen(apps_root, apps)
    out = []

    for world_id, app, stanza in list_worlds(world_conf):
        app_dir = os.path.join(apps_root, app)
        host_fields = _field_map(stanza.get("host_fields"))
        user_fields = _field_map(stanza.get("user_fields"))

        entry = {
            "world": world_id,
            "app": app,
            "hosts": stanza.get("hosts", ""),
            "users": stanza.get("users", ""),
            "host_fields": stanza.get("host_fields", ""),
            "user_fields": stanza.get("user_fields", ""),
            "schedule": {},
            "cohorts": [],
            "lookups": [],
        }

        lookup_prefix = "lookup:" + world_id + ":"
        for stanza_name, lstanza in world_conf.items():
            if not stanza_name.startswith(lookup_prefix):
                continue
            lname = stanza_name[len(lookup_prefix) :]
            lfile = lstanza.get("file", "")
            lfields_spec = lstanza.get("fields", "")
            lfields = _field_map(lfields_spec)
            lpath = os.path.join(app_dir, lfile) if lfile else None
            missing = not (lpath and os.path.isfile(lpath))
            lrows = 0
            if not missing:
                shape = _csv_shape(lpath)
                lrows = shape["rows"] if shape else 0
            entry["lookups"].append(
                {
                    "name": lname,
                    "file": lfile,
                    "fields": lfields_spec,
                    "description": lstanza.get("description", ""),
                    "rows": lrows,
                    "missing": missing,
                    "weighted": "weight" in lfields.values(),
                }
            )

        schedule_stanza = world_conf.get("schedule:" + world_id) or {}
        for key in sorted(_SCHEDULE_DEFAULTS):
            if key in schedule_stanza:
                entry["schedule"][key] = schedule_stanza[key]

        rows = {}
        for role, spec, fields in (
            ("hosts", stanza.get("hosts"), host_fields),
            ("users", stanza.get("users"), user_fields),
        ):
            path = os.path.join(app_dir, spec) if spec else None
            if path and os.path.isfile(path):
                try:
                    rows[role] = _read_csv(path, fields)
                except (OSError, csv.Error):
                    rows[role] = []
            else:
                rows[role] = []
            entry[role + "_count"] = len(rows[role])
            entry[role + "_path"] = path or ""
            entry[role + "_missing"] = not (path and os.path.isfile(path))

        host_rows = [Host(r, host_fields) for r in rows["hosts"]]
        user_rows = [User(r, user_fields) for r in rows["users"]]

        for kind, table in (("cohort", host_rows), ("usercohort", user_rows)):
            prefix = kind + ":" + world_id + ":"
            defs = OrderedDict(
                (name[len(prefix) :], world_conf[name].get("match", "*"))
                for name in world_conf
                if name.startswith(prefix)
            )
            resolver = _CohortResolver(defs, table)
            for name in defs:
                cohort = {
                    "kind": kind,
                    "name": name,
                    "match": defs[name],
                    "description": world_conf[prefix + name].get("description", ""),
                }
                cohort.update(_resolve_size(resolver, name))
                entry["cohorts"].append(cohort)

        out.append(entry)

    return out


def _resolve_size(resolver, name):
    try:
        return {"members": len(resolver.resolve(name))}
    except AttributeError as exc:
        return {"error": f"no such field {exc} in this table"}
    except (KeyError, ValueError) as exc:
        return {"error": str(exc).strip("'")}


def _clean(value):
    return (value or "").strip() if isinstance(value, str) else value


def confined_path(base, rel):
    """`rel` joined onto `base`, or None when it would land outside `base`.

    Paths here come from requests and drafts, so `../` and absolute paths
    (which os.path.join lets replace `base` outright) are refused, as is a
    symlink that resolves out of `base`. Returns the joined path, not the
    resolved one, so messages keep showing what the caller named."""
    if not isinstance(rel, str) or not rel or os.path.isabs(rel):
        return None
    path = os.path.join(base, rel)
    real_base = os.path.realpath(base)
    if os.path.commonpath([real_base, os.path.realpath(path)]) != real_base:
        return None
    return path


def checked_app(app):
    """An app name from a request, refused unless it is a plain directory
    name: no separators, no `..`, nothing that could step out of apps/."""
    app = _clean(app)
    if not app or not _APP_NAME.match(app):
        raise ValueError(f"app {app!r} is not a usable app name")
    return app


def _check_table(errors, warnings, apps_root, app, role, spec, fields_spec):
    label = f"{role} table"
    if not spec:
        errors.append(f"{label}: no file given")
        return [], {}

    fields = _field_map(fields_spec)
    names = [fields[i] for i in sorted(fields)]
    if not names:
        errors.append(
            f"{label}: {role[:-1]}_fields is empty -- the engine addresses these "
            "columns by position, so the field list is the only "
            "thing that names them"
        )
        return [], {}
    if len(set(names)) != len(names):
        errors.append(
            "{}: duplicate column name in {}_fields ({})".format(label, role[:-1], ", ".join(names))
        )
    required = "machinename" if role == "hosts" else "user_id"
    if required not in names:
        errors.append(f"{label}: {role[:-1]}_fields must include {required}")

    if not os.path.isdir(os.path.join(apps_root, app)):
        errors.append(
            f"{label}: the app {app} does not exist yet, so there is nothing in it to "
            "point at. Generate the hosts and people first -- that creates the app "
            "and writes both tables into it -- or pick an app that already holds "
            "the tables."
        )
        return [], fields

    path = confined_path(os.path.join(apps_root, app), spec)
    if path is None:
        errors.append(f"{label}: {spec} is not a path inside the app {app}")
        return [], fields
    if not os.path.isfile(path):
        errors.append(f"{label}: {spec} does not exist (looked in {path})")
        return [], fields

    shape = _csv_shape(path)
    if shape is None or shape["columns"] == 0:
        errors.append(f"{label}: {spec} is empty or unreadable")
        return [], fields

    if shape["columns"] != len(names):
        errors.append(
            f"{label}: {spec} has {shape['columns']} columns but {role[:-1]}_fields "
            f"names {len(names)} ({', '.join(names)}) -- the engine addresses "
            "columns by position, so these must agree"
        )
        return [], fields

    if shape["header"] != names:
        warnings.append(
            "{}: the header row of {} ({}) does not match {}_fields, so it "
            "will be read as DATA rather than skipped -- see world._read_csv".format(
                label, spec, ", ".join(shape["header"]), role[:-1]
            )
        )

    try:
        rows = _read_csv(path, fields)
    except (OSError, csv.Error) as exc:
        errors.append(f"{label}: cannot read {spec} ({exc})")
        return [], fields

    if not rows:
        errors.append(f"{label}: {spec} has no data rows")
    return rows, fields


def _check_schedule(errors, draft):
    out = OrderedDict()
    for key, value in sorted((draft.get("schedule") or {}).items()):
        if key not in _SCHEDULE_DEFAULTS:
            errors.append(f"schedule: unknown key {key!r}")
            continue
        value = _clean(str(value))
        if value == "":
            continue
        default = _SCHEDULE_DEFAULTS[key]
        try:
            coerced = type(default)(value)
        except (TypeError, ValueError):
            errors.append(f"schedule: {key} = {value!r} is not a {type(default).__name__}")
            continue
        if isinstance(coerced, float) and not math.isfinite(coerced):
            errors.append(f"schedule: {key} must be finite")
        elif coerced != default:
            out[key] = value
    return out


def _check_cohorts(errors, warnings, draft, host_rows, host_fields, user_rows, user_fields):
    cleaned = []
    seen = {}

    for raw in draft.get("cohorts") or []:
        kind = _clean(raw.get("kind")) or "cohort"
        name = _clean(raw.get("name"))
        match = _clean(raw.get("match"))
        description = _clean(raw.get("description"))

        if kind not in COHORT_KINDS:
            errors.append(
                "cohort {!r}: kind must be one of {}".format(name or "?", ", ".join(COHORT_KINDS))
            )
            continue
        if not name:
            errors.append(f"{kind} with no name")
            continue
        if not _COHORT_NAME.match(name):
            errors.append(
                f"{kind} {name!r}: name may only contain letters, digits, "
                "'_', '-' and '.' -- it becomes part of the stanza "
                f"name [{kind}:<world>:{name}]"
            )
            continue
        if name in _RESERVED:
            errors.append(
                "{} {!r}: reserved -- World uses that name for one of "
                "its own attributes ({})".format(kind, name, ", ".join(sorted(_RESERVED)))
            )
            continue
        if (kind, name) in seen:
            errors.append(f"{kind} {name!r}: defined twice")
            continue
        if not match:
            errors.append(
                f"{kind} {name!r}: no match expression (use `*` to mean everything, deliberately)"
            )
            continue

        seen[(kind, name)] = match
        cleaned.append({"kind": kind, "name": name, "match": match, "description": description})

    errors.extend(
        cohort_errors(
            _clean(draft.get("world")),
            {name for kind, name in seen if kind == "cohort"},
            {name for kind, name in seen if kind == "usercohort"},
        )
    )
    for kind, rows, fields in (
        ("cohort", host_rows, host_fields),
        ("usercohort", user_rows, user_fields),
    ):
        row_class = Host if kind == "cohort" else User
        table = [row_class(r, fields) for r in rows]
        defs = OrderedDict((c["name"], c["match"]) for c in cleaned if c["kind"] == kind)
        if not defs:
            continue
        if not rows:
            continue
        resolver = _CohortResolver(defs, table)
        for name in defs:
            result = _resolve_size(resolver, name)
            if "error" in result:
                errors.append("{} {!r}: {}".format(kind, name, result["error"]))
            elif result["members"] == 0:
                warnings.append(
                    f"{kind} {name!r} matches no rows -- any source drawing "
                    "on it will produce nothing"
                )
            for cohort in cleaned:
                if cohort["kind"] == kind and cohort["name"] == name:
                    cohort.update(result)

    return cleaned


def _check_lookups(errors, warnings, apps_root, app_name, draft):
    cleaned = []
    seen = set()

    for raw in draft.get("lookups") or []:
        name = _clean(raw.get("name"))
        file_spec = _clean(raw.get("file"))
        fields_spec = _clean(raw.get("fields"))
        description = _clean(raw.get("description"))

        if not name:
            errors.append("lookup with no name")
            continue
        if not _LOOKUP_NAME.match(name):
            errors.append(
                f"lookup {name!r}: name may only contain letters, digits, '_', "
                "'-' and '.' -- it becomes part of the stanza name "
                f"[lookup:<world>:{name}]"
            )
            continue
        if name in seen:
            errors.append(f"lookup {name!r}: defined twice")
            continue
        seen.add(name)

        label = f"lookup {name!r}"
        if not file_spec:
            errors.append(f"{label}: no file given")
            continue

        fields = _field_map(fields_spec)
        names = [fields[i] for i in sorted(fields)]
        if not names:
            errors.append(
                f"{label}: fields is empty -- the engine addresses these "
                "columns by position, so the field list is the only "
                "thing that names them"
            )
            continue
        if len(set(names)) != len(names):
            errors.append(
                "{}: duplicate column name in fields ({})".format(label, ", ".join(names))
            )

        if not os.path.isdir(os.path.join(apps_root, app_name)):
            errors.append(
                f"{label}: the app {app_name} does not exist yet, so there is nothing in "
                "it to point at. Generate the hosts and people first, or "
                "pick an app that already holds the file."
            )
            continue

        path = confined_path(os.path.join(apps_root, app_name), file_spec)
        if path is None:
            errors.append(f"{label}: {file_spec} is not a path inside the app {app_name}")
            continue
        if not os.path.isfile(path):
            errors.append(f"{label}: {file_spec} does not exist (looked in {path})")
            continue

        shape = _csv_shape(path)
        if shape is None or shape["columns"] == 0:
            errors.append(f"{label}: {file_spec} is empty or unreadable")
            continue

        if shape["columns"] != len(names):
            errors.append(
                f"{label}: {file_spec} has {shape['columns']} columns but fields "
                f"names {len(names)} ({', '.join(names)}) -- the engine addresses "
                "columns by position, so these must agree"
            )
            continue

        if shape["header"] != names:
            warnings.append(
                "{}: the header row of {} ({}) does not match fields, so "
                "it will be read as DATA rather than skipped -- see "
                "world._read_csv".format(label, file_spec, ", ".join(shape["header"]))
            )

        if "weight" in names:
            warnings.append(
                f"{label}: has a `weight` column -- draws from it become "
                "weighted by that column instead of drawn uniformly"
            )

        cleaned.append(
            {
                "name": name,
                "file": file_spec,
                "fields": fields_spec,
                "description": description,
                "rows": shape["rows"],
            }
        )

    return cleaned


def validate(apps_root, draft, apps=None, *, world_conf=None):
    errors = []
    warnings = []
    app_name = target_app(apps_root, draft)

    world_id = _clean(draft.get("world"))
    if not world_id:
        errors.append("world: no id given")
    elif not _WORLD_ID.match(world_id):
        errors.append(
            f"world {world_id!r}: an id may only contain letters, digits, '_', "
            "'-' and '.' -- it becomes part of [world:<id>] and of "
            "the transforms.conf lookup names"
        )

    if world_id and _WORLD_ID.match(world_id):
        if world_conf is None:
            world_conf, _, _ = conf.load_synthgen(apps_root, apps)
        for existing_id, owner, _stanza in list_worlds(world_conf):
            if existing_id != world_id or owner == app_name:
                continue
            if not draft.get("acknowledge_overlay"):
                errors.append(
                    f"world {world_id!r} is defined by {owner}. Saving into {app_name} does not edit "
                    "that app -- it layers an override that wins over it, and "
                    "the pack's own values come back the moment the override "
                    f"is removed. Save into {owner} to edit it in place, or confirm "
                    "the override."
                )

    host_rows, host_fields = _check_table(
        errors,
        warnings,
        apps_root,
        app_name,
        "hosts",
        _clean(draft.get("hosts")),
        _clean(draft.get("host_fields")),
    )
    user_rows, user_fields = _check_table(
        errors,
        warnings,
        apps_root,
        app_name,
        "users",
        _clean(draft.get("users")),
        _clean(draft.get("user_fields")),
    )

    schedule = _check_schedule(errors, draft)
    cohorts = _check_cohorts(
        errors, warnings, draft, host_rows, host_fields, user_rows, user_fields
    )
    lookups = _check_lookups(errors, warnings, apps_root, app_name, draft)

    return {
        "errors": errors,
        "warnings": warnings,
        "cohorts": cohorts,
        "schedule": schedule,
        "lookups": lookups,
        "app": app_name,
        "hosts_count": len(host_rows),
        "users_count": len(user_rows),
    }


def plan_write(apps_root, draft, apps=None):
    merged = conf.load_merged(apps_root, conf.CONF_NAME, apps)
    world_conf, activities_conf, _ = conf.partition(merged)
    result = validate(apps_root, draft, apps, world_conf=world_conf)
    if result["errors"]:
        result["conf"] = {}
        return result

    world_id = _clean(draft.get("world"))
    hosts = _clean(draft.get("hosts"))
    users = _clean(draft.get("users"))

    world_stanzas = OrderedDict()
    world_stanzas["world:" + world_id] = OrderedDict(
        (
            ("hosts", hosts),
            ("users", users),
            ("host_fields", _clean(draft.get("host_fields"))),
            ("user_fields", _clean(draft.get("user_fields"))),
        )
    )
    schedule_name = "schedule:" + world_id
    schedule = OrderedDict(result["schedule"])
    if "schedule" in draft:
        # A blank box restores the built-in value even if another layer
        # supplied the old value. Splunk leaves omitted keys untouched.
        old_schedule = world_conf.get(schedule_name, {})
        for key, default in _SCHEDULE_DEFAULTS.items():
            if key in old_schedule and old_schedule[key] != str(default):
                schedule.setdefault(key, str(default))
    if schedule:
        world_stanzas[schedule_name] = schedule
    for cohort in result["cohorts"]:
        stanza = OrderedDict((("match", cohort["match"]),))
        if cohort["description"]:
            stanza["description"] = cohort["description"]
        world_stanzas["{}:{}:{}".format(cohort["kind"], world_id, cohort["name"])] = stanza
    for lookup in result["lookups"]:
        lookup_stanza = OrderedDict((("file", lookup["file"]), ("fields", lookup["fields"])))
        if lookup["description"]:
            lookup_stanza["description"] = lookup["description"]
        world_stanzas["lookup:{}:{}".format(world_id, lookup["name"])] = lookup_stanza

    # A shipped definition cannot be deleted through configs/conf-synthgen.
    # Disable removed rows locally and explicitly re-enable them on re-add.
    # The browser sends the names it loaded so a concurrent addition survives.
    loaded = draft.get("loaded_members")
    for name, previous in merged.items():
        kind = conf.kind_of(name)
        if kind not in conf.WORLD_MEMBERS or name.split(":", 2)[1] != world_id:
            continue
        if name in world_stanzas:
            if conf.disabled(previous):
                world_stanzas[name]["disabled"] = "0"
            if previous.get("description"):
                world_stanzas[name].setdefault("description", "")
        elif (
            previous.app == result["app"]
            and not conf.disabled(previous)
            and ("lookups" if kind == "lookup" else "cohorts") in draft
            and (loaded is None or name in loaded)
        ):
            world_stanzas[name] = {"disabled": "1"}

    # Disabling a cohort an enabled activity still selects would stop that
    # activity's events on the next run without any error, so refuse it.
    removed = {kind: set() for kind in COHORT_KINDS}
    for name, values in world_stanzas.items():
        if conf.kind_of(name) in COHORT_KINDS and values.get("disabled") == "1":
            removed[conf.kind_of(name)].add(name.split(":", 2)[2])
    if any(removed.values()):
        known = [w[0] for w in list_worlds(world_conf)]
        for name, activity in activities_conf.items():
            if conf.disabled(activity):
                continue
            prefix = conf.strip_kind(name).split(":", 1)[0]
            owner = (activity.get("world") or "").strip() or (
                prefix if prefix in known else (known[0] if len(known) == 1 else "")
            )
            if owner != world_id:
                continue
            for key, names, kind in (
                ("cohort", removed["cohort"], "cohort"),
                ("users", removed["usercohort"], "usercohort"),
            ):
                used = _clean(activity.get(key))
                if used in names:
                    result["errors"].append(
                        f"{kind} {used!r} is used by [{name}] ({key} = {used}). "
                        "Change or disable that activity before removing the cohort."
                    )
    if result["errors"]:
        result["conf"] = {}
        return result

    transforms = OrderedDict()
    transforms["synthgen_hosts_" + world_id] = OrderedDict((("filename", os.path.basename(hosts)),))
    transforms["synthgen_users_" + world_id] = OrderedDict((("filename", os.path.basename(users)),))

    result["world"] = world_id
    result["conf"] = OrderedDict(
        (
            (conf.CONF_NAME, world_stanzas),
            ("transforms", transforms),
        )
    )
    return result


def app_bootstrap(app, world_id):
    return OrderedDict(
        (
            ("ui", OrderedDict((("is_visible", "0"), ("label", app)))),
            (
                "launcher",
                OrderedDict(
                    (
                        ("author", "synthgen"),
                        (
                            "description",
                            f"Synthgen world {world_id}: hosts, people, schedule and "
                            "cohorts, written by the World builder page.",
                        ),
                        ("version", "1.0.0"),
                    )
                ),
            ),
            ("package", OrderedDict((("id", app),))),
        )
    )


def generate_inventory(apps_root, draft):
    app_name = target_app(apps_root, draft)
    world_id = _clean(draft.get("world"))
    if not world_id or not _WORLD_ID.match(world_id):
        raise ValueError(f"world id {world_id!r} is not usable as a filename")

    def _num(key, default, cast=float):
        value = draft.get(key)
        return cast(value) if value not in (None, "") else default

    for key in ("hosts_count", "users_count"):
        n = _num(key, 1, int)
        if not 1 <= n <= INVENTORY_MAX:
            raise ValueError(f"{key} must be between 1 and {INVENTORY_MAX}, not {n}")

    result = inventory.generate_inventory(
        _lookups_dir(apps_root, app_name),
        world_id,
        _clean(draft.get("seed")) or world_id,
        hosts=_num("hosts_count", 40, int),
        users=_num("users_count", 25, int),
        os_mix=draft.get("os_mix") or None,
        type_mix=draft.get("type_mix") or None,
        domain=_clean(draft.get("domain")) or inventory.DEFAULT_DOMAIN,
        ip_prefix=_clean(draft.get("ip_prefix")) or inventory.DEFAULT_IP_PREFIX,
        privileged_ratio=_num("privileged_ratio", inventory.DEFAULT_PRIVILEGED_RATIO),
        service_ratio=_num("service_ratio", inventory.DEFAULT_SERVICE_RATIO),
    )
    result["app"] = app_name
    return result


def defaults():
    from . import activity_api

    return {
        "schedule_defaults": OrderedDict(
            (k, _SCHEDULE_DEFAULTS[k]) for k in sorted(_SCHEDULE_DEFAULTS)
        ),
        "starter_cohorts": [
            {"kind": kind, "name": name, "match": match, "description": desc}
            for kind, name, match, desc in inventory.starter_cohorts()
        ],
        "host_fields": ",".join(inventory.HOST_FIELDS),
        "user_fields": ",".join(inventory.USER_FIELDS),
        "os_mix": inventory.DEFAULT_OS_MIX,
        "type_mix": inventory.DEFAULT_TYPE_MIX,
        "domain": inventory.DEFAULT_DOMAIN,
        "ip_prefix": inventory.DEFAULT_IP_PREFIX,
        "privileged_ratio": inventory.DEFAULT_PRIVILEGED_RATIO,
        "service_ratio": inventory.DEFAULT_SERVICE_RATIO,
        "reserved_names": sorted(_RESERVED),
        "default_app": DEFAULT_APP,
        "replacement_types": list(REPLACEMENT_TYPES_OFFERED),
        "random_specs": list(RANDOM_SPECS),
        "common_time_formats": list(COMMON_TIME_FORMATS),
        "host_kinds": list(HOST_KINDS),
        "sample_max_bytes": activity_api.SAMPLE_MAX_BYTES,
        "sample_name_hint": activity_api.SAMPLE_NAME_HINT,
    }
