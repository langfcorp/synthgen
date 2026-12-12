---
name: synthgen-create-behaviour
description: Create a custom synthgen behaviour for the TA-synthgen Splunk add-on, which is a small Python plugin that decides when an activity's events happen and for which hosts or users. Use when someone asks for a new timing pattern, schedule or event shape that the built-in behaviours (session, presence, admin, fleet, window, derived) cannot express, or asks to write, fix or document a synthgen_behaviours.py plugin. Writes the plugin into a pack app, wires an activity to it, documents its keys and previews the result.
---

# Create a synthgen behaviour

A behaviour is the "when" half of an activity. It turns one day into a list
of planned events, each with a time, a host and a user. The format then
renders each planned event from a sample line.

synthgen ships six behaviours:

| Behaviour | Shape |
| --- | --- |
| `session` | Once at each logon or logoff of a person's working day |
| `presence` | A rate per logged-on person per hour |
| `admin` | Like presence, over privileged accounts, with an after-hours tail |
| `fleet` | Every host in a cohort, every `cycle` seconds |
| `window` | Inside a fixed daily window, every day |
| `derived` | A delay after each event of another activity |

**Check these first.** Most requests fit one of them with the right keys, and
a plugin is code that someone has to maintain. Write a plugin only when the
shape itself is different, for example "only on working days", "once a month
on the first Tuesday" or "a burst when a threshold is crossed". To add a data
source with a built-in behaviour, use the `synthgen-create-activity` skill
instead.

## Rules for a plugin

- It lives at `<app>/bin/synthgen_behaviours.py` in a pack app, such as the
  app that holds the world. synthgen imports every such file it finds under
  the apps directory. Never put it in `TA-synthgen` itself, where an upgrade
  would remove it.
- It can import only the Python standard library and `synthgen.*`. A pack has
  no `lib/` folder of its own.
- Its `name` must not match a built-in or another pack's behaviour, or the
  whole file is skipped. Prefix it with the pack or world, for example
  `acme_weekday_batch`.
- `plan()` must be deterministic. The same world, seed, activity and day must
  give the same events, so never use `random` without a seed, the clock or
  anything outside the arguments. Hash the inputs, as the example does.
- An edit takes effect on the input's next run, because each run is a fresh
  process. A conf reload does nothing for Python.

## The interface

```python
from synthgen.behaviours import Behaviour, register
from synthgen.planner import PlannedEvent

@register
class MyShape(Behaviour):
    """First line: what it does. Shown in docs and specs."""
    name = "pack_my_shape"                     # what behaviour = names
    params = (("key", "what it means (default: x)"),)

    def plan(self, ctx, source, day):
        return [PlannedEvent(when, source.identity, host, user, key), ...]
```

What `plan()` gets:

| Argument | What it is |
| --- | --- |
| `ctx.world` | The loaded world (below) |
| `ctx.seed` | The run's seed. Mix it into every hash |
| `ctx.scale` | A volume multiplier. Multiply any rate or count by it |
| `source` | The activity being planned |
| `day` | A `datetime.date`, the local day to plan |

On `source`:

- `source.identity` is the activity's name. Pass it as `PlannedEvent`'s
  `source`, and use it in keys and hashes.
- Built-in keys are attributes: `source.cohort`, `source.users`,
  `source.cycle`, `source.start`, `source.end`, `source.per_pass`,
  `source.burst`, `source.label`.
- **Your own keys are not attributes.** Read them with
  `source.get("key", "default")`. They come back as strings, so convert them.

On `ctx.world`:

| Member | Gives |
| --- | --- |
| `world.hosts`, `world.users` | Every host and user row |
| `getattr(world, "<cohort>")` | The rows of a cohort, for example `world.servers` |
| `world.sessions_on(day)` | `(user, logon, logoff)` for each interactive user who works that day |
| `world.present(user, when)` | Whether a user is logged on at a time |
| `world.host_for(user, when, kind)` | The machine a user works on, `kind` being `endpoint`, `server`, `dc`, `jump` or `priv` |
| `world.lookup(name, key)` | A row of a `[lookup:...]` table, drawn deterministically from `key` |

A host row has `.machinename` and a user row has `.user_id`. Any other column
is `row.get("<column>")`.

`PlannedEvent(when, source, host, user, key, variant=None)`:

- `when` is a naive local `datetime` on `day`.
- `host` and `user` are rows or `None`. Format tokens that read a hosts or
  users column take the value from these, so set both when the event has a
  person.
- `key` is any hashable value unique to this event. It seeds the event's
  random tokens and picks its sample line, so keep it stable.
- `variant` picks a sample line by index, or `"all"` emits every line.

## Steps

1. Confirm no built-in fits, and agree the shape in a sentence, such as
   "once per server, Monday to Friday, at 01:30 give or take half an hour".
2. Write `bin/synthgen_behaviours.py` in the pack app. Put several behaviours
   in the one file if the pack needs more than one.
3. Add an activity whose `behaviour =` is the new name, with the plugin's own
   keys in the stanza, and a format and sample as usual.
4. Document each new key in the pack's `README/synthgen.conf.spec` under the
   activity's stanza, so Splunk's configuration checks accept it:

   ```
   [activity:<world>:<name>]
   at = <number>
   * Local hour the job starts. Default: 2.0
   ```

5. Preview, on a working day and on a day the shape should skip:

   ```sh
   CLI="$SPLUNK_HOME/bin/splunk cmd python3 $SPLUNK_HOME/etc/apps/TA-synthgen/bin/synthgen_cli.py"
   $CLI --report --world acme --date 2026-12-14
   $CLI --preview 5 --world acme --date 2026-12-14
   ```

   An import error or a name clash is logged and that pack's behaviours are
   skipped, so its activities fail with `unknown behaviour`. Read the log
   when an activity plans 0 events.

## Worked example

Tested against TA-synthgen 1.1.0 with the `acme` world from the
`synthgen-create-world` skill. A nightly backup runs on servers on working
nights only. `window` fires every day, so this needs a plugin.

`synthgen_acme/bin/synthgen_behaviours.py`:

```python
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
```

`samples/acme_backup.log`:

```
2026-12-11 02:07:44 db-01 backupd[2231]: job nightly-full started, target=/srv/backup, size_mb=4812
```

`default/synthgen.conf`:

```
[activity:acme:acme_backup]
behaviour = acme_weekday_batch
format    = format:acme:acme_backup
cohort    = servers
at        = 1.5
spread    = 30
label     = acme nightly backup

[format:acme:acme_backup]
sample      = acme_backup.log
description = Backup daemon start lines, one per server per working night.
index       = main
sourcetype  = acme:backup
token.0.token           = ^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)
token.0.replacementType = timestamp
token.0.replacement     = %Y-%m-%d %H:%M:%S
token.1.token           = ^\S+ \S+ (\S+)
token.1.replacementType = mvfile
token.1.replacement     = acme_hosts.csv:1
token.2.token           = size_mb=(\d+)
token.2.replacementType = random
token.2.replacement     = integer[2000:9000]
```

`README/synthgen.conf.spec`:

```
[activity:<world>:<name>]
at = <number>
* acme_weekday_batch: local hour the job starts. Default: 2.0

spread = <number>
* acme_weekday_batch: minutes the start drifts by, host to host. Default: 20
```

Result: Monday 2026-12-14 planned 14 events, one per server, between 01:30
and 02:00, for example:

```
dc-bne-02 | 2026-12-14 01:30:09 dc-bne-02 backupd[2231]: job nightly-full started, target=/srv/backup, size_mb=3536
```

Saturday 2026-12-12 planned 0.

## Mistakes to avoid

- `source.at` raises `AttributeError`. Use `source.get("at", "2.0")`.
- `random.random()` or `datetime.now()` makes every run plan different
  events, which breaks replays and backfills.
- Times must be naive local datetimes. An aware datetime or a UTC time shifts
  every event by the time zone offset.
- A cohort name the world lacks gives `None` from `getattr`. Fall back to an
  empty list, as the example does, so the activity plans nothing instead of
  crashing.
