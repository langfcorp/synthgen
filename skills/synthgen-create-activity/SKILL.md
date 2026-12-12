---
name: synthgen-create-activity
description: Create a new synthgen data source for the TA-synthgen Splunk add-on, which synthgen calls an activity, made of an [activity:] stanza for when and for whom events happen and a [format:] stanza for what each event looks like. Use when someone asks to add a source, sourcetype, log type or feed to synthgen, to turn sample log lines into synthetic Splunk data, or to fix tokens that are not substituting. Writes the sample file and both stanzas into a world's app, then previews the rendered events.
---

# Create a synthgen activity (a source)

In synthgen, a data source is an **activity**. It has two stanzas in
`synthgen.conf`:

| Stanza | Answers |
| --- | --- |
| `[activity:<world>:<name>]` | When events happen, how many, and for which hosts or users. It names a behaviour |
| `[format:<world>:<name>]` | What one event looks like: a sample file, its index, sourcetype and source, and the tokens that swap sample values for the world's values |

Older notes call this a "source" and the Activity builder's button still says
"Save this source". The stanza kind is `activity:`.

You need a world first. If there is none, use the `synthgen-create-world`
skill.

## Before you start

Find out, or settle with the person:

1. **Which world** and which app holds it, for example world `acme` in app
   `synthgen_acme`. Put the activity in that app.
2. **A few real-looking sample events.** Two to ten lines of the log. Use
   made-up names, hosts and addresses. Never paste production logs that hold
   real people's details into a pack that will be shared.
3. **index, sourcetype and source** the events should land with.
4. **What drives it**, which picks the behaviour (next section).

## Pick a behaviour

Use a built-in behaviour unless none fits. Only then write a plugin, with the
`synthgen-create-behaviour` skill.

| Behaviour | Fires | Use for | Main keys |
| --- | --- | --- | --- |
| `session` | Once at each logon or logoff of a person's working day | Logon and logoff, VPN connect and disconnect | `edge` (logon or logoff), `host_kind`, `users`, `burst` |
| `presence` | At a rate per logged-on person per hour | Web proxy hits, app use, endpoint telemetry | `users`, `per_user_hour`, `always_on`, `floor`, `host_from_user`, `cohort` |
| `admin` | Like presence, over privileged accounts, with an after-hours tail | Admin consoles, change activity | as presence |
| `fleet` | Every host in a cohort, every `cycle` seconds | Heartbeats, agent check-ins, inventory | `cohort`, `cycle`, `all_variants` |
| `window` | Inside a fixed daily window, every day | Overnight scans, scheduled syncs, baseline dumps | `start`, `end`, `cohort` or `users`, `per_pass`, `all_variants` |
| `derived` | A delay after each event of a parent activity | A record that only exists because another did | `parent`, `parent_only`, `delay`, `chance`, `burst`, `cohort` |

`users` and `cohort` name cohorts of the world. Every activity also takes
`label`, `disabled`, `only` (a regex that keeps only matching sample lines)
and `world` if its name is not scoped.

## Steps

### 1. Save the sample

Put the sample lines in `samples/<name>.log` in the world's app. One line is
one event, unless the format sets `breaker`, a regex that marks where each
event starts, for multi-line events. Each event draws one line of the sample
at random, so give a mix of the variants you want, such as successes and
failures.

### 2. Write the format

```
[format:acme:acme_portal_audit]
sample      = acme_portal_audit.log
description = JSON audit trail of a fictional internal web portal, one record per user action.
index       = main
sourcetype  = acme:portal:audit
source      = /var/log/acme-portal/audit.log
token.0.token           = "time": "([^"]+)"
token.0.replacementType = utctimestamp
token.0.replacement     = %Y-%m-%dT%H:%M:%SZ
```

Other format keys: `host` (with `host_authoritative = 1` to force it),
`breaker`, `sampletype` (`raw` or `csv`), `sample_app` (to read a sample from
another app) and `emit_lines`.

### 3. Add tokens

Each token is three keys with the same number: `token.N.token` (a regex),
`token.N.replacementType` and `token.N.replacement`. The value replaces
capture group 1, or the whole match if there is no group. Tokens apply in
number order.

| replacementType | replacement | Gives |
| --- | --- | --- |
| `timestamp` | strftime format, e.g. `%Y-%m-%d %H:%M:%S` | The event's time in local time |
| `utctimestamp` | strftime format | The event's time in UTC |
| `replaytimestamp` | strftime format | Same as `timestamp` |
| `file`, `mvfile`, `seqfile` | `<csv file name>:<column>`, column counted from 1 | A column of the world's hosts, users or a lookup table |
| `random` (or `rated`) | `guid`, `ipv4`, `ipv6`, `mac`, `integer[a:b]`, `float[a:b]`, `string(n)`, `hex(n)`, `list["a","b"]` | A random value, fixed for a given event |
| `static` | any text | That text |
| `parent` | a regex over the parent event's rendered text | For `derived` activities, a value copied from the parent |

How table tokens resolve matters most:

- A column of the **hosts** table takes the value from the event's own host,
  and a column of the **users** table from the event's own user. So a host
  name and that host's IP always agree in one event.
- A column of a `[lookup:...]` table draws one row per event, so several
  columns from the same lookup agree too.
- Tables are found by **file name**. `acme_hosts.csv:2` is the second column
  of `host_fields` for the world whose hosts file is `acme_hosts.csv`.

A timestamp token can take `token.N.offset`, such as `-3d` or a range
`-12d:-1d`, to render a time before or after the event.

### 4. Write the activity

```
[activity:acme:acme_portal_audit]
behaviour     = presence
format        = format:acme:acme_portal_audit
users         = staff
per_user_hour = 6
label         = acme portal audit trail
```

`format` is the full stanza name of the format, with its kind.

### 5. Preview and check

synthgen reads configuration fresh on every run, so no restart is needed for
a changed stanza. A new app needs one restart first.

```sh
CLI="$SPLUNK_HOME/bin/splunk cmd python3 $SPLUNK_HOME/etc/apps/TA-synthgen/bin/synthgen_cli.py"
$CLI --report --world acme
$CLI --preview 5 --world acme
```

`--report` shows how many events each activity plans for the day and an
hour-of-day chart. `--preview` prints rendered events, cut to 150
characters, then names any token that matched nothing in the events it
rendered. Both log a warning when a token names an unknown table or asks for
a missing column. A dropped token leaves the sample's own value in place,
which is easy to miss, so read those warnings. `--date YYYY-MM-DD` plans
another day, and `--list-activities` lists every activity.

In Splunk Web, **Build > Activity builder** does the same steps with a live
preview, and `| synthgen activities world=acme` and
`| synthgen preview world=acme` show the same as the CLI.

The activity starts writing to Splunk on the next run of an input for its
world. Creating or turning on an input is the person's call.

## Worked example

Tested against TA-synthgen 1.1.0 with the `acme` world from the
`synthgen-create-world` skill (60 hosts, 40 users, a `staff` cohort of 35).

`samples/acme_portal_audit.log`:

```
{"time": "2026-12-11T09:14:03Z", "app": "acme-portal", "user": "alice", "src_ip": "10.20.4.10", "action": "login", "result": "success", "request_id": "6f1c2a9e"}
{"time": "2026-12-11T09:20:41Z", "app": "acme-portal", "user": "alice", "src_ip": "10.20.4.10", "action": "view_report", "result": "success", "request_id": "0b7d33c1"}
{"time": "2026-12-11T09:31:12Z", "app": "acme-portal", "user": "alice", "src_ip": "10.20.4.10", "action": "export_report", "result": "success", "request_id": "9e04f5aa"}
{"time": "2026-12-11T10:02:55Z", "app": "acme-portal", "user": "alice", "src_ip": "10.20.4.10", "action": "login", "result": "failure", "request_id": "4c6e8b20"}
```

`default/synthgen.conf`, added to the world's app:

```
[activity:acme:acme_portal_audit]
behaviour     = presence
format        = format:acme:acme_portal_audit
users         = staff
per_user_hour = 6
label         = acme portal audit trail

[format:acme:acme_portal_audit]
sample      = acme_portal_audit.log
description = JSON audit trail of a fictional internal web portal, one record per user action.
index       = main
sourcetype  = acme:portal:audit
source      = /var/log/acme-portal/audit.log
token.0.token           = "time": "([^"]+)"
token.0.replacementType = utctimestamp
token.0.replacement     = %Y-%m-%dT%H:%M:%SZ
token.1.token           = "user": "([^"]+)"
token.1.replacementType = mvfile
token.1.replacement     = acme_users.csv:2
token.2.token           = "src_ip": "([^"]+)"
token.2.replacementType = mvfile
token.2.replacement     = acme_hosts.csv:2
token.3.token           = "request_id": "([0-9A-Fa-f]+)"
token.3.replacementType = random
token.3.replacement     = hex(8)
```

Column 2 of the users table is `user_id`, and column 2 of the hosts table is
`ip`. The preview planned 1,864 events for a Monday, and each `src_ip` was
the IP of that event's host, for example:

```
lt-0011 | {"time": "2026-12-14T07:04:09Z", "app": "acme-portal", "user": "qgupta", "src_ip": "10.20.4.36", "action": "login", "result": "success", "request_id": "64AB8014"}
```

## Mistakes to avoid

- A token whose regex has no capture group replaces the whole match,
  including the field name and quotes.
- `hex(n)` gives uppercase. Match the sample's case in the regex with
  `[0-9A-Fa-f]`.
- Pointing a token at another world's table, such as `demo_hosts.csv:1` in
  the `acme` world, drops the token.
- `presence` activities whose `users` are service accounts need
  `always_on = 1`, or they only fire while a person would be at work.
