---
sidebar_position: 2
---

# Modelling a world

Four things describe what an input generates. A **world** is the population:
hosts, users, and the working day they keep. A **cohort** names a subset of
that population. An **activity** is something the world does on a schedule. A
**format** decides what the events an activity produces look like on the wire.

All four live in `synthgen.conf`, merged across every app on the instance. The
[settings reference](./reference.md) lists their keys. This page explains what
they mean.

---

## Worlds

A world is an inventory and a rhythm.

```
[world:demo]
hosts       = lookups/demo_hosts.csv
users       = lookups/demo_users.csv
host_fields = machinename,ip,os,type,domain
user_fields = privileged,user_id,user_type,sid,domain
```

The two CSV files are the world. Every host that appears in an event comes from
one of them, every user from the other, and `host_fields` and `user_fields`
name their columns in file order. The paths resolve against the app that
defines the stanza, so a world and its tables travel together.

`[schedule:<id>]` tunes the working day: when people tend to arrive and leave,
how much that varies, how often somebody is absent, and how likely a privileged
account is to appear at a weekend or after hours. Every key is optional and
falls back to a built-in default, so a schedule stanza only needs to state what
this world does differently.

The schedule is what makes generated telemetry look like telemetry rather than
like a rate. Logons cluster in the morning, browsing follows the people who are
actually logged on, and a Saturday is quiet apart from the accounts that would
plausibly be working.

### Generating an inventory

World builder can derive both tables from a size, a shape and a seed, which is
the fastest way to get a world of a realistic size. The command line does the
same thing:

```sh
PYTHONPATH=bin/lib python3 -m synthgen.cli --generate-inventory \
    --world acme --hosts 120 --users 80 --seed acme --apps-root ..
```

Every row derives from the seed and the row index alone, never from the rows
around it. Regenerating with the same seed and the same counts rewrites
byte-identical files, and growing a world from 40 hosts to 60 leaves the first
40 exactly as they were. Adding somebody does not give everybody else a new
laptop.

The command prints the `[world:<id>]` stanza the generated files imply, with a
`host_fields` that matches their header exactly. That detail is worth having
printed rather than retyped: the reader skips the header row only when it
matches the declared fields exactly, and otherwise treats it as a host called
`machinename`.

**World Explorer** shows what a world actually contains: its configuration,
its cohorts, which activities draw on each, and the projected shape of its day.

![World Explorer, showing a world's configuration, cohorts, activity mix and hour-of-day profile](./img/02-explorer.png)

---

## Cohorts

A cohort names a set of rows in one of the two tables, so that an activity can
say who it applies to.

```
[cohort:demo:servers]
match       = type in server|virtual_machine
description = Servers and VMs, where fleet activities check in from.

[usercohort:demo:staff]
match       = @interactive and not @privileged
description = Interactive users with no elevated rights.
```

`[cohort:...]` selects hosts and `[usercohort:...]` selects users. A `match` is
an OR of AND groups, and each atom is one of:

| Atom | Meaning |
| --- | --- |
| `*` | Everything |
| `field == value` | Exact match on the raw cell |
| `field != value` | The cell does not match exactly |
| `field in a\|b\|c` | The cell is one of a set |
| `field contains sub` | Substring match |
| `@name` | Member of another cohort in the same table |
| `not @name` | Not a member of that cohort |

References between cohorts resolve lazily, so definition order does not matter,
and a cycle between two of them is refused rather than followed.

Every interactive person is given an endpoint of their own, and usually a
second device. A `home.<usercohort> = <cohort>` key on the `[world:<id>]`
stanza sends one group's sessions to a host cohort instead, such as
administrators to privileged access workstations:

```
[world:demo]
home.admins = paws
```

Those hosts are then reserved for that group. Members may share one, nobody
else keeps one as a device, and everyone else's assignment is unchanged.

A `[lookup:<id>:<name>]` stanza registers a third kind of table: any CSV a
format wants to draw values from that is neither the host nor the user
inventory. A column named `weight` makes rows draw in proportion to it, so a
rare outcome does not have to be encoded by listing the common line a hundred
times.

---

## Activities and formats

An activity says **when** events fire and to whom. The format it points at says
**what** they look like. The split matters because several activities usually
share one format.

```
[activity:demo:demo_auth.log]
behaviour = session
format    = format:demo:demo_auth.log
edge      = logon
host_kind = endpoint
users     = interactive
only      = session opened|New session

[activity:demo:demo_auth.log@logoff]
behaviour = session
format    = format:demo:demo_auth.log
edge      = logoff
host_kind = endpoint
users     = interactive
only      = session closed|Removed session
```

Both activities render from one sample through one format, and `only` is what
separates the logon lines in that sample from the logoff lines. This is how a
matched pair of events comes out of a single vendor sample.

A format carries the sample, how the sample splits into individual template
events, the `index`, `sourcetype` and `source` the events are stamped with, and
the token substitutions that replace the vendor's own values with this world's
hosts and people:

```
[format:demo:demo_auth.log]
sample                  = demo_auth.log
index                   = main
sourcetype              = linux_secure
source                  = /var/log/auth.log
token.0.token           = ^(\w{3} \d\d \d\d:\d\d:\d\d)
token.0.replacementType = timestamp
token.0.replacement     = %b %d %H:%M:%S
token.1.token           = \d\d:\d\d:\d\d (\S+)
token.1.replacementType = mvfile
token.1.replacement     = demo_hosts.csv:1
```

Tokens apply in ascending numeric order, and each one matches against the text
that earlier tokens have already substituted into. A pattern with a capture
group replaces the contents of group 1 and leaves the rest of the match alone.

### Behaviours

A behaviour decides the shape of an activity across a day. Six ship with the
add-on:

| Behaviour | Fires |
| --- | --- |
| `session` | Once per user session, at its logon or logoff edge |
| `presence` | At a rate per logged-on user per hour |
| `admin` | Like `presence`, over privileged accounts, with an after-hours tail |
| `fleet` | For every host in a cohort, every cycle |
| `window` | Inside a fixed daily window, across a cohort or a user population |
| `derived` | A delay after each event of another activity, for records that follow one another |

Each behaviour takes its own keys on the activity stanza, listed in the
[settings reference](./reference.md). A source pack can register a behaviour of
its own when none of the six gives the right shape. See
[Writing a source pack](./source-packs.md).

---

## World builder

![World builder, editing the cohorts of a world](./img/03-world-builder.png)

**Build**, then **World builder**, creates and edits a world without
hand editing a configuration file: the two inventory tables, the working day, and
the cohorts activities draw from. It is an addition to editing configuration by
hand rather than a replacement for it, and everything it writes is ordinary
`local/` configuration that can be read, compared and edited afterwards.

The form's **Write into app** box lists the installed apps and accepts a name
that does not exist yet, in which case Synthgen creates the app. Everything a
world consists of goes into that one app:

| Where | What |
| --- | --- |
| `<app>/local/synthgen.conf` | `[world:<id>]`, `[schedule:<id>]`, and one stanza per cohort |
| `<app>/local/transforms.conf` | The two lookup definitions that let dashboards read the tables |
| `<app>/lookups/` | `<id>_hosts.csv` and `<id>_users.csv`, when the generator is used |

That target is worth a deliberate decision, for two reasons.

A relative path resolves against the app that defines the stanza, so
`hosts = lookups/acme_hosts.csv` means *that app's* `lookups/` directory.
Pointing a world at a table in a different app does not work, and the page says
so.

The `lookups/` directory also has no `local/` layer. It is the app's own
shipped directory, so an upgrade that replaces the app directory takes a
generated inventory with it. A world living in an app of its own is therefore
the upgrade-safe arrangement, because nobody upgrades an app this page created.
Writing into `TA-synthgen` is convenient and fine for a throwaway world, and is
the default.

An app created here is created through `splunkd` rather than by writing a
directory, because a directory that `splunkd` has not loaded is not an app it
accepts configuration into until a restart. Creation happens when you generate
hosts and people, which is the first moment the app has to hold something. A
created app is hidden from the Splunk home screen, so a world does not add a
tile for an app with nothing in it to look at.

Nothing on this page creates, turns on or edits an **input**. A world is a
description, and running one stays a deliberate act under **Settings**, then **Data
inputs**.

> One thing a generated inventory cannot do is make somebody else's activities
> work against it. A token resolves a table by its basename, so a source pack
> written against `demo_hosts.csv` does not find a generated `acme_hosts.csv`.
> The engine says so at load time and leaves the field at the sample's own
> value rather than failing. Running an existing pack's activities against a
> generated inventory therefore means either naming the generated tables what
> that pack expects, or giving the world formats of its own. A pack that brings
> its own world has neither problem.

---

## Activity builder

![Activity builder, previewing events rendered from a pasted sample](./img/04-activity-builder.png)

**Build**, then **Activity builder**, turns a sample into a working
activity in five steps.

1. **Sample.** Select an installed sample, or paste a new one, which the page
   writes into the app's `samples/` directory.
2. **Format.** Decide how the sample breaks into individual events, how they
   are stamped, and which index and sourcetype they carry.
3. **Tokens.** Wire the substitutions that put this world's own hosts and
   people into the text.
4. **Behaviour.** Decide when the activity fires and for whom.
5. **Preview and save.** Render real events and inspect them.

The first three steps write the format, and the fourth writes the activity.
Point several activities at one format and they share its sample, differing
only in their own `only` and behaviour, which is how a logon and a logoff are
authored from a single sample.

The preview is the point of the page. It renders events through the same engine
an input would use, and reports for every token how many substitutions it
actually made. A token that fills nothing is the failure worth catching here.
It costs nothing, says nothing, and ships every event with the vendor's own
value in that field forever.

Saving writes `[activity:<world>:<name>]` and the `[format:<world>:<name>]` it
points at into `synthgen.conf`, in the app you name. It does not create or turn
on an input, because installing an activity is not consent to generate from it.
