---
name: synthgen-create-world
description: Create a synthgen world for the TA-synthgen Splunk add-on, which is the inventory of hosts and users, the working-day schedule and the cohorts that activities draw on. Use when someone asks to model an organisation, environment or estate for synthetic Splunk data, to add or resize hosts and users, to define cohorts, or to tune when people work. Writes synthgen.conf, the two inventory CSVs, transforms.conf and metadata into a Splunk app, then checks the world loads.
---

# Create a synthgen world

A world is the population that synthetic events are about. It has four parts,
all in `synthgen.conf` inside one Splunk app:

| Stanza | What it holds |
| --- | --- |
| `[world:<id>]` | The hosts CSV and users CSV, and their column names |
| `[schedule:<id>]` | When people tend to start and finish, absence and weekend odds. Optional |
| `[cohort:<id>:<name>]` | A named set of hosts, selected by a `match` expression |
| `[usercohort:<id>:<name>]` | A named set of users, selected the same way |

A world generates nothing on its own. Activities do that (see the
`synthgen-create-activity` skill), and an input under **Settings > Data
inputs > Synthgen** runs one world.

## Before you start

Ask for, or decide with the person:

1. **World id.** Letters, digits, `_`, `.` or `-`, starting with a letter or
   digit, for example `acme`. Every stanza carries it.
2. **Target app.** Put a world in an app of its own, for example
   `synthgen_acme`, not in `TA-synthgen`. The `lookups/` folder has no
   `local/` layer, so an upgrade of TA-synthgen would remove CSVs written into
   it.
3. **Size and shape.** Number of hosts and users, the domain, and what share
   of accounts are privileged or service accounts. Use their real inventory
   only if they ask for that, and never put real personal data into a world
   that will be shared.

## Steps

### 1. Create the app skeleton

```
synthgen_acme/
  default/app.conf
  default/synthgen.conf
  default/transforms.conf
  lookups/acme_hosts.csv
  lookups/acme_users.csv
  metadata/default.meta
```

`metadata/default.meta` must export to system, or synthgen never sees the
stanzas:

```
[]
access = read : [ * ], write : [ admin, sc_admin ]
export = system
```

A minimal `default/app.conf`:

```
[install]
is_configured = false

[ui]
is_visible = false
label = Synthgen world: acme

[launcher]
version = 1.0.0
description = Synthgen world acme

[package]
id = synthgen_acme
```

### 2. Make the inventory

Prefer generating it. Generation is deterministic: the same seed and counts
always write the same rows, and growing the counts keeps existing rows.

On a Splunk instance with TA-synthgen installed:

```sh
$SPLUNK_HOME/bin/splunk cmd python3 \
  $SPLUNK_HOME/etc/apps/TA-synthgen/bin/synthgen_cli.py \
  --generate-inventory $SPLUNK_HOME/etc/apps/synthgen_acme/lookups \
  --world acme --hosts 60 --users 40 --seed acme --domain acme.example
```

It writes `acme_hosts.csv` and `acme_users.csv` and prints the matching
`[world:acme]` stanza. Copy that stanza exactly. The header row is skipped
only when it matches `host_fields` or `user_fields` exactly.

People can do the same in the app under **Build > World builder**, which also
writes the cohorts and the transforms.

If you write the CSVs by hand instead:

- The hosts table needs a `machinename` column. The users table needs a
  `user_id` column. The engine reads both by those names.
- Any other columns are yours to define, and cohorts can match on them. The
  generated layout is `machinename,ip,os,type,domain` for hosts and
  `privileged,user_id,user_type,sid,domain` for users.
- Put a header row first and list the columns in the same order in
  `host_fields` and `user_fields`.

### 3. Write the world and schedule

```
[world:acme]
hosts       = lookups/acme_hosts.csv
users       = lookups/acme_users.csv
host_fields = machinename,ip,os,type,domain
user_fields = privileged,user_id,user_type,sid,domain

[schedule:acme]
start_mean      = 7.8
end_mean        = 16.9
weekday_absence = 0.08
```

Paths are relative to the app that defines the stanza. A world cannot point
at a CSV in another app.

Every schedule key is optional and falls back to a default, so state only
what differs. The keys are `start_mean`, `start_sd`, `start_min`,
`start_max`, `end_mean`, `end_sd`, `end_min`, `end_max`, `day_start_min`,
`day_start_max`, `day_start_sd`, `day_end_min`, `day_end_max`, `day_end_sd`,
`min_session_hours`, `weekday_absence`, `weekend_odds_privileged`,
`weekend_odds_staff`, `weekend_start_mean`, `weekend_start_sd`,
`weekend_start_min`, `weekend_start_max`, `weekend_len_mean`,
`weekend_len_sd`, `weekend_len_min`, `weekend_len_max`,
`afterhours_privileged` and `afterhours_staff`. Hours are local decimal hours,
so `7.8` is 07:48.

### 4. Define the cohorts

Some cohort names mean something to the engine. The world fails to load
without `endpoints` and `interactive`, so always define those two.

| Cohort | Kind | Used for |
| --- | --- | --- |
| `endpoints` | host | Required. The machines people's sessions land on |
| `interactive` | user | Required. The people who log on and off |
| `privileged` | user | Weekend and after-hours odds for elevated accounts |
| `services` | user | Service accounts |
| `servers`, `dcs`, `jump`, `priv_hosts` | host | Where a `session` activity's `host_kind` of `server`, `dc`, `jump` or `priv` lands |
| `hosts` | host | A common default for `fleet` activities |

A `match` is an OR of AND groups (`and`, `or`, `not`). Each atom is one of:

| Atom | Meaning |
| --- | --- |
| `*` | Every row |
| `field == value` / `field != value` | Exact match, or not |
| `field in a\|b\|c` | One of a set |
| `field contains sub` | Substring |
| `@name` / `not @name` | In, or not in, another cohort of the same table |

Cohort names follow the same character rule as the world id, and must not be
`id`, `seed`, `schedule`, `lookups`, `host_fields`, `user_fields`,
`host_cohorts`, `user_cohorts` or `apps_root`. Give each a one-line
`description`. The dashboards show it.

```
[cohort:acme:hosts]
match       = *
description = Every host in the acme world.

[cohort:acme:endpoints]
match       = type in workstation|laptop
description = Workstations and laptops, where a person's own session lands.

[cohort:acme:servers]
match       = type in server|virtual_machine
description = Servers and VMs, where fleet activities check in from.

[usercohort:acme:interactive]
match       = user_type in ad_user|aad_user|admin_account
description = People who log on and off, as opposed to service accounts.

[usercohort:acme:privileged]
match       = privileged == 1 or user_type == admin_account
description = Accounts with elevated rights.

[usercohort:acme:services]
match       = user_type == svc_account
description = Service accounts.

[usercohort:acme:staff]
match       = @interactive and not @privileged
description = Interactive users with no elevated rights.
```

To send one group's sessions to particular machines, such as administrators
to privileged access workstations, add `home.<usercohort> = <cohort>` to the
`[world:<id>]` stanza.

A third kind of table, `[lookup:<id>:<name>]` with `file`, `fields` and
`description`, holds any other values a format draws from. A `weight` column
makes rows draw in proportion to it.

### 5. Register the lookups for Splunk

So that dashboards and searches can read the tables, add
`default/transforms.conf`:

```
[synthgen_hosts_acme]
filename = acme_hosts.csv

[synthgen_users_acme]
filename = acme_users.csv
```

### 6. Check it

Restart Splunk once after creating a new app, so splunkd loads it. After
that, synthgen reads configuration fresh on every run.

```sh
CLI="$SPLUNK_HOME/bin/splunk cmd python3 $SPLUNK_HOME/etc/apps/TA-synthgen/bin/synthgen_cli.py"
$CLI --list-worlds
$CLI --report --world acme
```

`--report` should log a line such as `world acme: 60 hosts, 40 users
(interactive 37, privileged 2, services 3, staff 35), 0 activities`. Check
that each cohort has the size you expect. A cohort of 0 usually means a
`match` names a value that is not in the CSV. In Splunk Web,
`| synthgen cohorts world=acme` shows the same.

The world is ready when it loads and its cohorts have the right sizes. Next,
add activities with the `synthgen-create-activity` skill, then create an
input for the world. Creating or turning on an input starts writing events,
so leave that step to the person unless they ask for it.

## Mistakes to avoid

- An unscoped stanza such as `[cohort:servers]` stops the world loading. Every
  stanza name carries its kind and the world id.
- A missing `export = system` in `metadata/default.meta` makes the world
  silently absent.
- A header row that does not match the `*_fields` list exactly is read as a
  host called `machinename`.
- Activities written for another world's tables find nothing in a generated
  world. Tokens resolve tables by file name, so `demo_hosts.csv:1` does not
  read `acme_hosts.csv`.
