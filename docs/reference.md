---
sidebar_position: 3
---

# Settings reference

Every setting Synthgen reads, in one place. The same detail ships inside the
add-on as `README/inputs.conf.spec` and `README/synthgen.conf.spec`, which are
what `splunk btool check` validates against.

---

## The input

One `[synthgen://<name>]` stanza in `inputs.conf` runs exactly one world.
Create it under **Settings**, then **Data inputs**, then **Synthgen**, or write
it into `local/inputs.conf`.

| Setting | Default | What it does |
| --- | --- | --- |
| `world` | none | Which `[world:<id>]` this input runs. Required |
| `seed` | the input's own name | The seed every draw this world makes derives from |
| `scale` | `1.0` | Multiplier applied to planned event volume |
| `interval` | `60` | How often to generate, in seconds |
| `backfill_days` | `7` | How many days of history to fill in on the first run |
| `backfill_max_eps` | `2000` | Rate limit applied while catching up on history |
| `max_events_per_run` | `1000000` | Events one run sends before it stops and leaves the rest to the next interval. `0` means no limit |
| `max_seconds_per_run` | `3600` | Seconds one run may spend before it stops. `0` means no limit |
| `output` | `stream` | `stream` writes to the local instance, `hec` posts to a receiver |
| `account` | none | Which configured HEC receiver to post to. Required when `output = hec` |
| `index_override` | none | Force every event's index, whatever the format says |
| `apps` | none | Comma-separated app names to read configuration from. Blank means every app |
| `reset_state` | `0` | Discard saved checkpoint state and start over on the next run |

A run reads its checkpoint, emits the window of events that fell due since the
previous run, writes the checkpoint back, and exits. It stops when it reaches
`max_events_per_run` events or `max_seconds_per_run` seconds, whichever comes
first, and resumes from exactly that point on the next interval. Both are
arguments on the input, not numbers in the engine. The defaults, a million
events and an hour, let a week of history for a large world finish in a few
runs; set either to `0` to lift it, or lower them to pace a backfill more
gently. The checkpoint is written when a run finishes, so a run that dies
part-way re-emits from the previous checkpoint, which is the reason to keep
some cap on a very large backfill.

The checkpoint lives in the checkpoint directory `splunkd` hands the input, as
`state-<stanza>.json`. It records how far the input has emitted, which
activities that covers, a hash of the seed, scale and world every draw depends
on, and any backfill still owed. What happens when the configuration changes:

| Change | What happens |
| --- | --- |
| Activity added | Backfills its own `backfill_days` alone, after the live window; every other activity resumes |
| Activity removed | Nothing |
| Activity renamed without `identity =` | The new identity backfills alone; pin `identity = <old>` to avoid even that |
| Seed, scale or world changed | The whole window restarts, and the input says so |
| Budget runs out mid-backfill | The job records its progress and resumes next run; the live window always goes first |

A checkpoint written by a release before this layout (one fingerprint over
everything) is read by working out which activities it covered: no change, or
the ones that are not derived, or the ones outside one app, or both. An engine
upgrade alone, or together with a new pack, therefore migrates with no replay.
Stanzas added to an existing pack in the same push as the upgrade fall back to
the full replay, so ship the engine first and the stanzas after. The new file
still carries the old fingerprint, so a downgrade resumes from it.

`reset_state` deletes that file, and it does **not** clear itself in
`inputs.conf`. Turn it back off once the input has run: while it stays on,
every run discards the checkpoint and re-emits `backfill_days` of history,
which indexes the same events again on every interval. The input logs a warning
saying so each time.

### HEC receivers

`output = hec` needs a receiver, configured once under **Configuration**, then
**HEC receivers**, and named by the input's `account` setting. The receiver is
not described on the input stanza, because a token in `inputs.conf` is a
credential in clear text. Splunk stores it in its own credential store instead.

| Field | Required | What it is |
| --- | --- | --- |
| `hec_url` | Always | The receiver's base URL, such as `https://hec.example.net:8088`. No path: `/services/collector/event` is appended |
| `hec_token` | Always | The HEC token. Splunk encrypts it, and it never reaches a configuration file |
| `hec_verify_tls` | Always | `1` or `0`, stated explicitly |
| `hec_ca_file` | When `hec_verify_tls = 1` | The CA bundle the receiver's certificate is checked against |

An input naming a receiver that does not exist, or one missing any of the
above, does not start, and reports which part is missing. That check runs both
when you save the input and when the input runs, because a stanza written into
`local/` by hand never passes through the first one.

`index_override` and `backfill_max_eps` behave identically in both modes. The
Splunk indexing queue is as capable of being buried under a week of backfill as
any HEC endpoint is.

---

## The world

### `[world:<id>]`

| Key | What it is |
| --- | --- |
| `hosts` | Path to the hosts CSV, relative to the app defining the stanza |
| `users` | Path to the users CSV, relative to the app defining the stanza |
| `host_fields` | Comma-separated column names for the hosts CSV, in file order |
| `user_fields` | Comma-separated column names for the users CSV, in file order |

### `[schedule:<id>]`

Tunables for the working day. Every key is optional, so this stanza only needs
to carry what the world changes from the defaults.

| Key | Default | What it tunes |
| --- | --- | --- |
| `start_mean` | `8.3` | Local hour a working day tends to start |
| `start_sd` | `0.55` | Variation around that start |
| `start_min` / `start_max` | `6.6` / `10.2` | Bounds on the drawn start |
| `end_mean` | `17.3` | Local hour a working day tends to end |
| `end_sd` | `0.75` | Variation around that end |
| `end_min` / `end_max` | `15.4` / `19.6` | Bounds on the drawn end |
| `day_start_min` / `day_start_max` | `5.9` / `11.5` | Absolute bounds on any session start |
| `day_start_sd` | `0.42` | Per-person variation in habitual start |
| `day_end_min` / `day_end_max` | `14.6` / `21.5` | Absolute bounds on any session end |
| `day_end_sd` | `0.55` | Per-person variation in habitual end |
| `min_session_hours` | `1` | Shortest session the schedule produces |
| `weekday_absence` | `0.06` | Odds a person is absent on a working day |
| `weekend_odds_privileged` | `0.30` | Odds a privileged account appears at a weekend |
| `weekend_odds_staff` | `0.04` | The same for an ordinary account |
| `weekend_start_mean` | `10.0` | Local hour a weekend session tends to start |
| `weekend_start_sd` | `1.4` | Variation around that start |
| `weekend_start_min` / `weekend_start_max` | `7.0` / `15.0` | Bounds on it |
| `weekend_len_mean` | `3.2` | Hours a weekend session tends to last |
| `weekend_len_sd` | `1.1` | Variation around that length |
| `weekend_len_min` / `weekend_len_max` | `0.8` / `7.0` | Bounds on it |
| `afterhours_privileged` | `0.45` | Odds a privileged account is active after hours |
| `afterhours_staff` | `0.05` | The same for an ordinary account |

### `[cohort:<id>:<name>]` and `[usercohort:<id>:<name>]`

| Key | What it is |
| --- | --- |
| `match` | The selection expression. See [Modelling a world](./worlds.md#cohorts) |
| `description` | One line of prose for a dashboard or a reader. Never parsed |

### `[lookup:<id>:<name>]`

| Key | What it is |
| --- | --- |
| `file` | Path to the CSV, relative to the app defining the stanza |
| `fields` | Comma-separated column names, in file order. A column named `weight` makes rows draw in proportion to it |
| `description` | One line of prose for a dashboard or a reader. Never parsed |

---

## Activities

### `[activity:<world>:<name>]`

| Key | What it is |
| --- | --- |
| `behaviour` | Which behaviour schedules this activity across a day |
| `format` | Full name of the `[format:<world>:<name>]` stanza it renders through, prefix included |
| `world` | Which world this activity belongs to. Defaults to the world segment of the stanza name |
| `disabled` | Turn off this activity alone, without touching the world's input |
| `identity` | Overrides the value every timing and content draw hashes, and the key the checkpoint carries. Defaults to the name segment of the stanza name |
| `label` | Human-readable name shown in the dashboards and in REST. Defaults to `identity` |
| `only` | Regular expression. Only template events from the format's sample that match it are used |

`identity` deliberately excludes the app and the world, so renaming the app
that owns an activity, or moving it to another world, does not reshuffle
history that is already indexed under the old draws.

### Behaviour keys

Each behaviour reads its own keys from the activity stanza.

**`session`** fires once per user session, at its edge.

| Key | Default | What it does |
| --- | --- | --- |
| `edge` | none | `logon` or `logoff`, which end of the session to fire at |
| `host_kind` | `endpoint` | Which host pool the session's machine comes from: `endpoint`, `server`, `dc`, `jump` or `priv` |
| `users` | `interactive` | Which user cohort to iterate |
| `burst` | `1,1` | Minimum and maximum events at the session edge, for the cluster of records a single logon really produces |

**`presence`** applies a rate per logged-on user per hour. **`admin`** takes the
same keys, over privileged accounts, with an after-hours tail.

| Key | Default | What it does |
| --- | --- | --- |
| `cohort` | `endpoints` | Host pool the machine comes from, when `host_from_user` is off |
| `users` | `interactive` | Which user cohort the rate applies to |
| `per_user_hour` | `1.0` | Expected events per logged-on user per hour, before `scale` |
| `always_on` | off | Treat every user as present all day, for service accounts |
| `floor` | `0.0` | A baseline rate added on top, regardless of who is logged on |
| `host_from_user` | on | Draw the host from the acting user's own machine |

**`fleet`** fires for every host in a cohort, every cycle.

| Key | Default | What it does |
| --- | --- | --- |
| `cohort` | `hosts` | Which host cohort checks in |
| `cycle` | `1800` | Seconds between one host's check-ins |
| `all_variants` | off | Emit the whole template variant list per pass, for a snapshot activity |

**`window`** fires inside a fixed daily window.

| Key | Default | What it does |
| --- | --- | --- |
| `start` | `1.0` | Local hour the window opens |
| `end` | `4.0` | Local hour the window closes |
| `cohort` | none | Iterate a host cohort instead of a user population, when set |
| `users` | `interactive` | Which user cohort to iterate when `cohort` is not set |
| `per_pass` | `1` | Events per target inside the window, before `scale` |
| `all_variants` | off | Emit the whole template variant list per pass |

**`derived`** follows another activity's events, one child record a delay
after each parent record. The child has the parent event's user and host, and
its format can copy values out of the parent's rendered text with `parent`
tokens. Every draw hashes the parent event's key, so a given parent event is
always followed the same way, and the parent activity is untouched.

| Key | Default | What it does |
| --- | --- | --- |
| `parent` | none | The full stanza name of the activity to follow, e.g. `activity:acme:acme_portal_audit`. Required |
| `parent_only` | none | Regular expression. Only parent events whose rendered text matches it are followed |
| `delay` | `0s` | How long after the parent event the child lands: `30s`, or a range such as `10s:600s` drawn per event. Never negative |
| `chance` | `1` | Probability that a qualifying parent event is followed at all |
| `burst` | `1,1` | Minimum and maximum children per parent event, each with its own delay draw |
| `cohort` | none | Redraw the child's host per event from this host cohort instead of inheriting the parent's |

A child is planned on the day it lands, so a delay that crosses midnight loses
nothing. Every lookup binding on a derived event draws with the chain root's
key, so the records of one occurrence agree on the row they drew. A parent can
itself be derived. A missing parent, a loop, or a malformed `delay` or
`parent_only` skips the activity and everything derived from it, with a
load-time log line.

---

## Formats

### `[format:<world>:<name>]`

| Key | What it is |
| --- | --- |
| `sample` | Template sample file, relative to `sample_app`'s `samples/` directory |
| `sample_app` | App the sample lives in. Defaults to the app owning this format stanza |
| `index` | Index these events go to, unless `index_override` says otherwise |
| `sourcetype` | Sourcetype stamped on these events |
| `source` | Source stamped on these events. Defaults to `synthgen:<stanza name>` |
| `host` | Host stamped on these events, when no token resolves one |
| `host_authoritative` | Whether `host` above wins over the machine the event is about. Default `0` |
| `breaker` | Regular expression the sample splits into individual template events on. Blank means one event per line |
| `emit_lines` | Whether a multiline template event is delivered as one event (`0`) or one per line (`1`) |
| `sampletype` | `raw`, one event's literal text per record, or `csv`, each row rendered against a header |
| `description` | One line of prose for a dashboard or a reader. Never parsed |

`host_authoritative` deserves a moment. The default is right for an endpoint
format, where the generator knows which host each event belongs to and stamps
it, because a Sysmon event is written by the machine it describes. Set it to
`1` for a format whose events come from an appliance or a collector instead. A
load balancer access log is forwarded by the load balancer, and the browsing
laptop in it is `src_ip`, not `host`. The same applies to a proxy, a vault, an
authentication server and a scanner, none of which run on the machine their
records are about.

`emit_lines` exists for formats whose records are separate events sharing one
correlation identifier. Linux `auditd` is the case: one `execve` emits
`SYSCALL`, `EXECVE`, `CWD`, `PATH` and `PROCTITLE` records, each its own event,
all carrying the same audit stamp. Use `breaker` to make the group one template
event so the tokens resolve once and match across it, then `emit_lines` to hand
the lines to Splunk separately. A sourcetype's own `LINE_BREAKER` cannot do
this. Modular input XML delivers each event already formed, so line breaking
never runs on it.

### Tokens

| Key | What it is |
| --- | --- |
| `token.<N>.token` | Regular expression matched against a template event's rendered text |
| `token.<N>.replacementType` | Which kind of value fills it |
| `token.<N>.replacement` | The argument to that kind |
| `token.<N>.offset` | Optional, timestamp kinds only. Moves the rendered time off the event's own: a duration such as `-3d` or `+6h`, or a range such as `-12d:-1d` drawn per event (units `s`, `m`, `h`, `d`) |

`<N>` is a 0-indexed sequence number and **order is significant**. Tokens apply
in ascending order, and a later token matches against the text that earlier
tokens have already substituted into. Some vendor formats' lookbehind patterns
only make sense against that partly rendered text. A pattern with a capture
group replaces the contents of group 1 and leaves the rest of the match alone;
a pattern with no group replaces the whole match.

| Replacement type | What `replacement` holds |
| --- | --- |
| `file`, `mvfile`, `seqfile` | `<file>:<column>`, naming a column of the world's host or user table, or of a `[lookup:...]` table |
| `timestamp`, `replaytimestamp` | An `strftime` format, rendered in the world's local time |
| `utctimestamp` | The same, converted to UTC first |
| `random`, `rated` | A specification such as `integer[1000:65535]` |
| `static` | A literal string |
| `parent` | A regular expression run over the parent event's rendered text; group 1 is the value. For a `derived` activity's format |

The three file types are synonyms, accepted for compatibility with existing
`eventgen.conf` files. The distinction does not matter here, because a
generated event always knows exactly which host and which user it belongs to.
Use `utctimestamp` rather than `timestamp` whenever the format states its zone:
a trailing `Z`, an ISO 8601 offset, or a field the vendor documents as UTC.

A timestamp token renders the event's own time unless it has an `offset`. Use
one for a date that belongs before or after the event, such as a vulnerability
published a few days before the scan that found it. A range draws from the
event's own key and the token number, so the same event always renders the
same date, and adding an offset never changes another token's random draw.

A `parent` token is how a record carries something from the record it follows:
an MFA challenge's `login_request_id` is the `request_id` of the login it
follows, and a remote session's `src` is the address the login came from. On an event that
has no parent the token never has a value, and the field keeps the sample's
own, which the run reports like any other token that found nothing.

---

## The `| synthgen` command

A generating command that reports the engine's own view of what is installed.
It computes from configuration and sends nothing.

```
| synthgen behaviours                    every behaviour, built in and pack provided
| synthgen worlds                        every configured world
| synthgen activities world=demo         one row per activity the world resolves
| synthgen volume world=demo             projected events and bytes a day
| synthgen hourly world=demo             projected events by hour of day
| synthgen cohorts world=demo            each cohort's size, and what draws on it
| synthgen preview world=demo count=10   rendered events, nothing sent
```

The mode is required and positional. Omit `world` and the world-scoped modes
report on every configured world. The `date`, `scale`, `seed` and `apps`
options mirror the command line flags of the same names. A mode receives only
the options it takes, so `| synthgen behaviours world=demo` is an error rather
than a filter that is silently ignored.

Every row carries a `_raw` built as `key="value"` from the row's own fields, so
the events view and a bare `| search <term>` both work on the results.
`preview` is the exception: its `_raw` is the rendered event itself.

The `count` option on `preview` is events returned, per world. It prefers
events still to come today, because a preview should look like what the input
is about to emit, and tops up backwards through earlier today when the day is
nearly over, so the answer does not depend on what time you ask. Fewer rows
than requested means the day genuinely holds fewer, and the command says so.

> `volume` and `hourly` plan a full day in order to size it, so on a large
> world they cost seconds of CPU rather than milliseconds. `behaviours`,
> `worlds` and `cohorts` are cheap. World Explorer runs `volume` once as a base
> search that several panels post-process, and a new panel that needs it should
> do the same.

The numbers are projections computed from configuration. They are
deterministic given the same seed, but they are never reconciled against what a
running input actually generated. The Generation panel on **Synthgen status**
is the closest thing to ground truth, and it tracks a world's total throughput
rather than a per-activity breakdown.

---

## The command line tool

`bin/synthgen_cli.py` is the authoring entry point. Nothing it does sends an
event or needs a HEC token.

```sh
/opt/splunk/bin/splunk cmd python3 \
    /opt/splunk/etc/apps/TA-synthgen/bin/synthgen_cli.py --report --world demo
```

| Flag | What it does |
| --- | --- |
| `--report` | Daily volume and hour-of-day shape |
| `--preview [N]` | Print N events without sending. Defaults to 25 |
| `--list-worlds` | One line per configured world, without loading any of them |
| `--list-activities` | One line per activity: world, identity, app, behaviour, label |
| `--generate-inventory [DIR]` | Write `<world>_hosts.csv` and `<world>_users.csv` |
| `--world ID` | Which world to act on. Required unless exactly one is configured |
| `--date YYYY-MM-DD` | Plan for this date instead of today, for reproducible comparison |
| `--scale F` | Multiplier applied to planned volume |
| `--seed S` | Seed to draw under |
| `--apps-root DIR` | Directory holding the installed apps |
| `--apps A,B` | Read configuration from these apps only |
| `--hosts N` | Hosts to generate. Default 40 |
| `--users N` | People and service accounts to generate. Default 25 |
| `--domain D` | Domain the generated inventory belongs to |
| `--privileged-ratio R` | Fraction of human accounts with elevated rights |
| `--service-ratio R` | Fraction of the user table that is service accounts |

Use `splunk cmd python3`, not `/opt/splunk/bin/python3` directly. The latter
fails on a missing shared library, because it needs the library path that the
`splunkd` environment supplies and a bare invocation does not get.

The engine is pure standard library Python, but every flag that reads
configuration (`--report`, `--preview`, `--list-worlds`, `--list-activities`)
reads it through `splunk cmd btool`, so those need a Splunk installation. The
tool looks for `bin/splunk` two levels above `--apps-root`, then under
`$SPLUNK_HOME`. Only `--generate-inventory`, which reads no configuration, runs
from a plain checkout with no Splunk:

```sh
PYTHONPATH=bin/lib python3 -m synthgen.cli --generate-inventory ./lookups \
    --world acme --hosts 60 --users 40
```
