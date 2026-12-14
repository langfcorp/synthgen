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
"""Deterministically generates a world's host and user CSVs from a seed and a few ratios, plus the starter cohort definitions that classify those rows.

Authored by Claude.
"""

import csv
import os

from .world import _rand

HOST_FIELDS = ("machinename", "ip", "os", "type", "domain")
USER_FIELDS = ("privileged", "user_id", "user_type", "sid", "domain")

DEFAULT_OS_MIX = {"windows": 0.62, "linux": 0.33, "macos": 0.05}
DEFAULT_TYPE_MIX = {
    "workstation": 0.40,
    "laptop": 0.34,
    "server": 0.19,
    "virtual_machine": 0.07,
}
DEFAULT_DOMAIN = "example.internal"
DEFAULT_IP_PREFIX = "10.20"
DEFAULT_PRIVILEGED_RATIO = 0.12
DEFAULT_SERVICE_RATIO = 0.15

_SERVER_ROLES = ("web", "db", "app", "dc", "file", "mail", "proxy", "bastion")
_SITES = ("syd", "mel", "bne", "per", "adl")

_GIVEN = (
    "alice",
    "bob",
    "carol",
    "dave",
    "erin",
    "frank",
    "grace",
    "heidi",
    "ivan",
    "judy",
    "karl",
    "lena",
    "mallory",
    "niaj",
    "olivia",
    "peggy",
    "quinn",
    "rupert",
    "sybil",
    "trent",
    "uma",
    "victor",
    "wendy",
    "xena",
    "yuri",
    "zara",
)
_FAMILY = (
    "adams",
    "brennan",
    "cortez",
    "duval",
    "ellis",
    "farrow",
    "gupta",
    "hollis",
    "ibarra",
    "jensen",
    "kaur",
    "lindqvist",
    "moss",
    "novak",
    "okafor",
    "pereira",
    "quill",
    "reyes",
    "sandoval",
    "tarrant",
    "ueda",
    "vasquez",
    "whitlock",
    "xu",
    "yates",
    "zielinski",
)


def _weighted(mix, value):
    keys = sorted(mix)
    total = float(sum(max(0.0, float(mix[k])) for k in keys))
    if total <= 0:
        raise ValueError(f"mix has no positive weights: {mix!r}")
    running = 0.0
    for key in keys:
        running += max(0.0, float(mix[key])) / total
        if value < running:
            return key
    return keys[-1]


def _domain_sid(seed, domain):
    parts = [str(1000000000 + int(_rand(seed, "sid", domain, i) * 3000000000)) for i in range(3)]
    return "S-1-5-21-" + "-".join(parts)


def generate_hosts(
    count,
    seed,
    os_mix=None,
    type_mix=None,
    domain=DEFAULT_DOMAIN,
    ip_prefix=DEFAULT_IP_PREFIX,
):
    os_mix = os_mix or DEFAULT_OS_MIX
    type_mix = type_mix or DEFAULT_TYPE_MIX

    rows = []
    seen = {}
    # Keep the original starting subnets. When the pools meet, skip slots
    # already assigned, so growing an inventory never moves an earlier host.
    capacity = 256 * 240
    if count > capacity:
        raise ValueError(f"at most {capacity} hosts fit under IP prefix {ip_prefix}")
    next_slot = {0: 0, 4: 4 * 240}
    assigned = set()

    for i in range(count):
        host_type = _weighted(type_mix, _rand(seed, "htype", i))
        host_os = _weighted(os_mix, _rand(seed, "hos", i))

        if host_type in ("server", "virtual_machine"):
            role = _SERVER_ROLES[int(_rand(seed, "hrole", i) * len(_SERVER_ROLES))]
            site = _SITES[int(_rand(seed, "hsite", i) * len(_SITES))]
            prefix = f"{role}-{site}"
            seen[prefix] = seen.get(prefix, 0) + 1
            name = f"{prefix}-{seen[prefix]:02d}"
            group = 0
        else:
            prefix = "wks" if host_type == "workstation" else "lt"
            seen[prefix] = seen.get(prefix, 0) + 1
            name = f"{prefix}-{seen[prefix]:04d}"
            group = 4

        slot = next_slot[group]
        while slot in assigned:
            slot = (slot + 1) % capacity
        assigned.add(slot)
        next_slot[group] = (slot + 1) % capacity
        ip = f"{ip_prefix}.{slot // 240}.{10 + slot % 240}"

        rows.append([name, ip, host_os, host_type, domain])

    return rows


def generate_users(
    count,
    seed,
    domain=DEFAULT_DOMAIN,
    privileged_ratio=DEFAULT_PRIVILEGED_RATIO,
    service_ratio=DEFAULT_SERVICE_RATIO,
):
    authority = _domain_sid(seed, domain)
    rows = []
    used = {}

    for i in range(count):
        if _rand(seed, "usvc", i) < service_ratio:
            role = _SERVER_ROLES[int(_rand(seed, "usvcrole", i) * len(_SERVER_ROLES))]
            base = f"svc_{role}"
            user_type = "svc_account"
            privileged = "1" if _rand(seed, "usvcpriv", i) < privileged_ratio else "0"
        else:
            given = _GIVEN[int(_rand(seed, "ugiven", i) * len(_GIVEN))]
            family = _FAMILY[int(_rand(seed, "ufamily", i) * len(_FAMILY))]
            base = f"{given[0]}{family}"
            privileged = "1" if _rand(seed, "upriv", i) < privileged_ratio else "0"
            user_type = (
                "admin_account"
                if privileged == "1"
                else ("aad_user" if _rand(seed, "uaad", i) < 0.25 else "ad_user")
            )

        used[base] = used.get(base, 0) + 1
        user_id = base if used[base] == 1 else f"{base}{used[base]}"

        rows.append([privileged, user_id, user_type, f"{authority}-{1100 + i}", domain])

    return rows


def starter_cohorts():

    return [
        ("cohort", "hosts", "*", "Every host in the world, with no filtering."),
        (
            "cohort",
            "endpoints",
            "type in workstation|laptop",
            "Workstations and laptops -- where a person's own session lands.",
        ),
        (
            "cohort",
            "servers",
            "type in server|virtual_machine",
            "Servers and VMs -- what fleet-behaviour sources check in from.",
        ),
        (
            "cohort",
            "windows",
            "os == windows",
            "Hosts running Windows, regardless of role.",
        ),
        ("cohort", "linux", "os == linux", "Hosts running Linux, regardless of role."),
        (
            "usercohort",
            "privileged",
            "privileged == 1 or user_type == admin_account",
            "Accounts with elevated rights: flagged privileged, or an admin account type.",
        ),
        (
            "usercohort",
            "interactive",
            "user_type in ad_user|aad_user|admin_account",
            "Real people who log on and off, as opposed to service accounts.",
        ),
        (
            "usercohort",
            "services",
            "user_type == svc_account",
            "Service accounts: they hold rights but never sit at a keyboard.",
        ),
        (
            "usercohort",
            "admins",
            "@privileged and @interactive",
            "Privileged accounts that are also people, not service accounts.",
        ),
        (
            "usercohort",
            "staff",
            "@interactive and not @privileged",
            "Ordinary interactive users with no elevated rights.",
        ),
    ]


def write_csv(path, fields, rows):

    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(list(fields))
        writer.writerows(rows)
    return path


def generate_inventory(
    lookups_dir,
    world_id,
    seed,
    hosts=40,
    users=25,
    os_mix=None,
    type_mix=None,
    domain=DEFAULT_DOMAIN,
    ip_prefix=DEFAULT_IP_PREFIX,
    privileged_ratio=DEFAULT_PRIVILEGED_RATIO,
    service_ratio=DEFAULT_SERVICE_RATIO,
):
    host_rows = generate_hosts(
        hosts,
        seed,
        os_mix=os_mix,
        type_mix=type_mix,
        domain=domain,
        ip_prefix=ip_prefix,
    )
    user_rows = generate_users(
        users,
        seed,
        domain=domain,
        privileged_ratio=privileged_ratio,
        service_ratio=service_ratio,
    )

    hosts_path = write_csv(
        os.path.join(lookups_dir, f"{world_id}_hosts.csv"),
        HOST_FIELDS,
        host_rows,
    )
    users_path = write_csv(
        os.path.join(lookups_dir, f"{world_id}_users.csv"),
        USER_FIELDS,
        user_rows,
    )

    return {
        "hosts_path": hosts_path,
        "users_path": users_path,
        "hosts": len(host_rows),
        "users": len(user_rows),
        "host_fields": ",".join(HOST_FIELDS),
        "user_fields": ",".join(USER_FIELDS),
    }
