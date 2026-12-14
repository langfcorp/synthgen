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
"""Reads synthgen.conf through `splunk cmd btool`, merges it across apps while tracking each stanza's owning app, and partitions it into world, activity and format stanzas.

Authored by Claude.
"""

import os
import re
import subprocess
from collections import OrderedDict


class Stanza(OrderedDict):
    def __init__(self, *args, **kwargs):
        app = kwargs.pop("app", None)
        super().__init__(*args, **kwargs)
        self.app = app


def _splunk_bin(apps_root):
    home = os.path.dirname(os.path.dirname(os.path.abspath(apps_root)))
    for cand in (
        os.path.join(home, "bin", "splunk"),
        os.path.join(os.environ.get("SPLUNK_HOME", ""), "bin", "splunk"),
    ):
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    raise RuntimeError(
        "synthgen reads config through `splunk cmd btool` and could not find "
        f"the splunk binary (looked in {home}/bin and $SPLUNK_HOME/bin). Run this "
        "through `splunk cmd python3`, not a bare python3."
    )


def _btool_lines(apps_root, conf_name, app=None):
    cmd = [_splunk_bin(apps_root), "cmd", "btool", conf_name, "list", "--debug"]
    if app:
        cmd.append(f"--app={app}")
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"`{' '.join(cmd)}` exited {proc.returncode}: {(proc.stderr or proc.stdout).strip()}"
        )
    return proc.stdout.splitlines()


_LINE = re.compile(r"^(?P<path>\S+)\s+(?P<rest>.*)$")
_APP_IN_PATH = re.compile(r"[/\\]etc[/\\]apps[/\\]([^/\\]+)[/\\]")
_SYSTEM_IN_PATH = re.compile(r"[/\\]etc[/\\]system[/\\]")


def _app_of(path):
    m = _APP_IN_PATH.search(path)
    if m:
        return m.group(1)
    return "system" if _SYSTEM_IN_PATH.search(path) else None


def load_merged(apps_root, conf_name, apps=None):
    wanted = set(apps) if apps else None
    merged = OrderedDict()
    current = None

    for line in _btool_lines(apps_root, conf_name):
        m = _LINE.match(line)
        if not m:
            continue
        path, rest = m.group("path"), m.group("rest").rstrip()

        if rest.startswith("[") and rest.endswith("]"):
            name = rest[1:-1]
            current = None if name == "default" else name
            if current is not None and current not in merged:
                merged[current] = Stanza(app=_app_of(path))
            continue

        if current is None or "=" not in rest:
            continue
        key, value = rest.split("=", 1)
        merged[current][key.strip()] = value.strip()
        merged[current].app = _app_of(path)

    if wanted is not None:
        merged = OrderedDict((k, v) for k, v in merged.items() if v.app in wanted)
    return merged


def app_disabled(apps_root, app):
    state = ""
    for line in _btool_lines(apps_root, "app", app=app):
        m = _LINE.match(line)
        if not m:
            continue
        rest = m.group("rest").strip()
        if rest.startswith("state") and "=" in rest:
            state = rest.split("=", 1)[1].strip().lower()
    return state == "disabled"


CONF_NAME = "synthgen"

KINDS = {
    "world": 2,
    "schedule": 2,
    "lookup": 3,
    "cohort": 3,
    "usercohort": 3,
    "activity": 3,
    "format": 3,
}

_OPEN_TAIL = ("activity", "format")

WORLD_KINDS = ("world", "schedule", "lookup", "cohort", "usercohort")
WORLD_MEMBERS = ("lookup", "cohort", "usercohort")


def disabled(stanza):
    return str(stanza.get("disabled", "")).strip().lower() in ("1", "true", "yes", "t", "on")


def kind_of(name):
    return name.split(":", 1)[0]


def strip_kind(name):
    return name.split(":", 1)[1] if ":" in name else name


def _example_for(kind, name):
    tail = name.rsplit(":", 1)[-1] or "name"
    if KINDS.get(kind) == 2:
        return f"[{kind}:<world>]"
    return f"[{kind}:<world>:{tail}]"


def partition(merged):
    world = OrderedDict()
    activities = OrderedDict()
    formats = OrderedDict()

    for name, stanza in merged.items():
        kind = kind_of(name)
        arity = KINDS.get(kind)
        if arity is None:
            raise ValueError(
                f"unknown stanza kind in [{name}] in {CONF_NAME}.conf -- the first "
                "segment must be one of: " + ", ".join(sorted(KINDS))
            )
        parts = name.split(":", arity - 1)
        malformed = len(parts) != arity or not all(parts)
        if not malformed and kind not in _OPEN_TAIL and ":" in parts[-1]:
            malformed = True
        if malformed:
            raise ValueError(
                f"malformed stanza [{name}] in {CONF_NAME}.conf -- a {kind} stanza "
                f"is named {_example_for(kind, name)}"
            )

        # A local override can hide a cohort or lookup shipped in default/.
        # Disabled activities remain available for the activity editor.
        if kind in WORLD_MEMBERS and disabled(stanza):
            continue
        if kind == "activity":
            activities[name] = stanza
        elif kind == "format":
            formats[name] = stanza
        else:
            world[name] = stanza

    return world, activities, formats


def load_synthgen(apps_root, apps=None):
    return partition(load_merged(apps_root, CONF_NAME, apps))
