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
"""Command-line entry point: previews rendered events, prints a daily volume and hour-of-day report, lists worlds and activities, or writes a generated inventory.

Authored by Claude.
"""

import argparse
import datetime
import os

from . import inventory
from .generator import Generator
from .log import log
from .report import compute_volume_report

HERE = os.path.dirname(os.path.abspath(__file__))


def _default_apps_root():
    return os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))


def cmd_preview(gen, day, n):
    plan = gen.plan_day(day)
    log(f"planned {len(plan)} events for {day}")
    now = datetime.datetime.now()
    upcoming = [p for p in plan if p.when >= now] or plan
    for planned in upcoming[:n]:
        for env in gen.render(planned):
            when = datetime.datetime.fromtimestamp(env["time"]).strftime("%H:%M:%S")
            event = env["event"].replace("\n", " ")[:150]
            print(f"{when}  {env['sourcetype']:<34} {env['host']:<28} {event}")
    gen.renderer.report_unmatched()


def cmd_report(gen, day):
    report = compute_volume_report(gen, day)
    per_source = report["per_source"]

    print(f"{'source':<38} {'events':>8} {'bytes/day':>12}")
    for source in sorted(per_source, key=lambda s: -per_source[s][1]):
        count, size = per_source[source]
        print(f"{source:<38} {count:>8} {_human(size):>12}")
    total_bytes = _human(report["total_bytes"])
    print(f"{'TOTAL':<38} {report['total_events']:>8} {total_bytes:>12}")
    print()
    print("events by hour of day")
    per_hour = report["per_hour"]
    peak = max(per_hour.values()) if per_hour else 1
    for hour in range(24):
        count = round(per_hour.get(hour, 0))
        bar = "#" * int(48 * count / peak)
        print(f"  {hour:02d}  {count:>6}  {bar}")


def cmd_list_activities(gen):
    for source in gen.catalogue:
        print(
            f"{source.world:<16} {source.identity:<40} {source.app:<20} "
            f"{source.behaviour:<10} {source.label}"
        )


def cmd_list_worlds(gen):
    print(f"{'world':<16} {'app':<24} hosts")
    for world_id, app, stanza in gen.world_index():
        print(f"{world_id:<16} {app:<24} {stanza.get('hosts', '')}")


def cmd_generate_inventory(
    lookups_dir, world_id, seed, hosts, users, domain, privileged_ratio, service_ratio
):
    result = inventory.generate_inventory(
        lookups_dir,
        world_id,
        seed,
        hosts=hosts,
        users=users,
        domain=domain,
        privileged_ratio=privileged_ratio,
        service_ratio=service_ratio,
    )

    log(f"wrote {result['hosts_path']} ({result['hosts']} hosts)")
    log(f"wrote {result['users_path']} ({result['users']} users)")
    print("")
    print(f"[world:{world_id}]")
    print("hosts       = lookups/{}".format(os.path.basename(result["hosts_path"])))
    print("users       = lookups/{}".format(os.path.basename(result["users_path"])))
    print("host_fields = {}".format(result["host_fields"]))
    print("user_fields = {}".format(result["user_fields"]))
    return result


def _human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}"
        n /= 1024.0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="synthgen")
    ap.add_argument(
        "--preview",
        type=int,
        metavar="N",
        nargs="?",
        const=25,
        help="print N events without sending",
    )
    ap.add_argument("--report", action="store_true", help="daily volume and hour-of-day shape")
    ap.add_argument(
        "--list-activities",
        action="store_true",
        help="one line per source: world, identity, app, behaviour, label",
    )
    ap.add_argument(
        "--list-worlds",
        action="store_true",
        help="one line per world configured, without loading any of them",
    )
    ap.add_argument(
        "--world",
        default=None,
        metavar="ID",
        help="which [world:<id>] to run -- required unless exactly one is configured",
    )
    ap.add_argument(
        "--date",
        metavar="YYYY-MM-DD",
        help="plan for this date instead of today -- required for reproducible diffing",
    )
    ap.add_argument("--scale", type=float, default=float(os.environ.get("SYNTHGEN_SCALE", "1.0")))
    ap.add_argument("--seed", default=os.environ.get("SYNTHGEN_SEED", "synthgen"))
    ap.add_argument(
        "--apps-root",
        default=_default_apps_root(),
        help="directory holding the installed apps (default: resolved relative to this file)",
    )
    ap.add_argument(
        "--apps",
        default=None,
        help="comma-separated app names to read conf from (default: every app under --apps-root)",
    )
    _lookups_dir = os.path.join(_default_apps_root(), "TA-synthgen", "lookups")
    ap.add_argument(
        "--generate-inventory",
        metavar="DIR",
        nargs="?",
        const=_lookups_dir,
        help="generate <world>_hosts.csv and <world>_users.csv "
        "into DIR from --hosts/--users/--seed and exit; "
        "needs --world for the world id "
        "(default DIR: TA-synthgen/lookups/)",
    )
    ap.add_argument(
        "--hosts",
        type=int,
        default=40,
        metavar="N",
        help="hosts to generate (with --generate-inventory)",
    )
    ap.add_argument(
        "--users",
        type=int,
        default=25,
        metavar="N",
        help="people and service accounts to generate (with --generate-inventory)",
    )
    ap.add_argument(
        "--domain",
        default=inventory.DEFAULT_DOMAIN,
        help="AD domain the generated inventory belongs to",
    )
    ap.add_argument(
        "--privileged-ratio",
        type=float,
        default=inventory.DEFAULT_PRIVILEGED_RATIO,
        metavar="R",
        help="fraction of human accounts with elevated rights",
    )
    ap.add_argument(
        "--service-ratio",
        type=float,
        default=inventory.DEFAULT_SERVICE_RATIO,
        metavar="R",
        help="fraction of the user table that is service accounts",
    )
    args = ap.parse_args(argv)

    apps = [a.strip() for a in args.apps.split(",") if a.strip()] if args.apps else None
    day = (
        datetime.datetime.strptime(args.date, "%Y-%m-%d").date()
        if args.date
        else datetime.date.today()
    )

    if args.generate_inventory:
        if not args.world:
            log(
                "ERROR",
                "--generate-inventory needs --world <id>: the id names the two CSVs it writes",
            )
            return 2
        cmd_generate_inventory(
            args.generate_inventory,
            args.world,
            args.seed,
            args.hosts,
            args.users,
            args.domain,
            args.privileged_ratio,
            args.service_ratio,
        )
        return 0

    gen = Generator(args.apps_root, scale=args.scale, seed=args.seed, apps=apps, world=args.world)

    if args.list_worlds:
        cmd_list_worlds(gen)
        return 0

    try:
        gen.load()
    except ValueError as exc:
        log("ERROR", exc)
        return 2
    cohorts = ", ".join(f"{n} {len(m)}" for n, m in sorted(gen.world.user_cohorts.items()))
    log(
        f"world {gen.world.id}: {len(gen.world.hosts)} hosts, {len(gen.world.users)} users "
        f"({cohorts or 'no user cohorts'}), {len(gen.catalogue)} activities"
    )

    if args.list_activities:
        cmd_list_activities(gen)
        return 0
    if args.preview is not None:
        cmd_preview(gen, day, args.preview)
        return 0
    if args.report:
        cmd_report(gen, day)
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
