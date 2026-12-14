# synthgen.conf holds everything synthgen reads: worlds, their schedules,
# cohorts and lookups, the activities a world performs, and the wire format
# each one is logged in. A stanza's kind is the first segment of its name, and
# the sections below are in that order.
#
# This file is hand-maintained. The per-behaviour keys under [activity:...]
# were once generated from each behaviour class's `params`; they are not any
# more, so a behaviour that gains, renames or drops a `params` key in
# bin/lib/synthgen/behaviours/builtin.py (or a plugin's own `@register`ed
# Behaviour) needs the matching edit here by hand -- an undocumented key is
# one `splunk btool check` calls invalid.

[world:<id>]
* Declares a world. `<id>` is a short name like `acme` or `demo`, referenced
* by an activity's `world = ` key and by the [synthgen://<name>] input's
* `world` argument.

hosts = <string>
* Path to the hosts CSV, relative to the app that defines this stanza.

users = <string>
* Path to the users CSV, relative to the app that defines this stanza.

host_fields = <string>
* Comma-separated column names for the hosts CSV, in file order (1-indexed
* internally). e.g. `machinename,ip,os,type,domain`.

user_fields = <string>
* Comma-separated column names for the users CSV, in file order.
* e.g. `privileged,user_id,user_type,sid,domain`.

home.<usercohort> = <string>
* Optional. The host cohort the people in `<usercohort>` log on to, instead of
* the endpoint the world assigns each of them -- e.g. `home.admins = paws`
* puts administrators' sessions on privileged access workstations.
* Applied after the ordinary assignment, so nobody else's device changes.
* The hosts are reserved for that user cohort: members may share one, and
* nobody else keeps one as a first or second device.

[schedule:<id>]
* Tunables for the working day this world simulates. Every key is optional
* and defaults to the value shown -- this stanza only needs to set what a
* world wants to change from the built-in defaults.

afterhours_privileged = <number>
* Default: 0.45

afterhours_staff = <number>
* Default: 0.05

day_end_max = <number>
* Default: 21.5

day_end_min = <number>
* Default: 14.6

day_end_sd = <number>
* Default: 0.55

day_start_max = <number>
* Default: 11.5

day_start_min = <number>
* Default: 5.9

day_start_sd = <number>
* Default: 0.42

end_max = <number>
* Default: 19.6

end_mean = <number>
* Default: 17.3

end_min = <number>
* Default: 15.4

end_sd = <number>
* Default: 0.75

min_session_hours = <number>
* Default: 1

start_max = <number>
* Default: 10.2

start_mean = <number>
* Default: 8.3

start_min = <number>
* Default: 6.6

start_sd = <number>
* Default: 0.55

weekday_absence = <number>
* Default: 0.06

weekend_len_max = <number>
* Default: 7.0

weekend_len_mean = <number>
* Default: 3.2

weekend_len_min = <number>
* Default: 0.8

weekend_len_sd = <number>
* Default: 1.1

weekend_odds_privileged = <number>
* Default: 0.3

weekend_odds_staff = <number>
* Default: 0.04

weekend_start_max = <number>
* Default: 15.0

weekend_start_mean = <number>
* Default: 10.0

weekend_start_min = <number>
* Default: 7.0

weekend_start_sd = <number>
* Default: 1.4

[cohort:<id>:<name>]
* Names a set of hosts for an activity's `cohort = <name>` to select.
* Each world requires an endpoints cohort for device assignment.

disabled = <boolean>
* Set to 1 to hide this cohort, including a shipped definition. Default: 0.

match = <string>
* An OR of AND-groups: split on ` or `, then each part on
* ` and `. Each atom is one of:
*   *                    -- everything
*   field == value       -- exact match on the raw CSV cell
*   field != value       -- exact non-match
*   field in a|b|c       -- value is one of a pipe-separated set
*   field contains sub   -- substring match
*   @name                -- member of cohort/usercohort `name`,
*                           same table, resolved lazily so
*                           cohorts can reference each other
*                           regardless of definition order
*   not @name            -- not a member of cohort `name`

description = <string>
* Optional one-line prose description of who/what this cohort
* is (e.g. "Windows domain controllers"), for a dashboard or a
* human to read.

[usercohort:<id>:<name>]
* Names a set of users for an activity's `users = <name>` to select.
* Each world requires an interactive user cohort for device assignment.

disabled = <boolean>
* Set to 1 to hide this user cohort, including a shipped definition. Default: 0.

match = <string>
* An OR of AND-groups: split on ` or `, then each part on
* ` and `. Each atom is one of:
*   *                    -- everything
*   field == value       -- exact match on the raw CSV cell
*   field != value       -- exact non-match
*   field in a|b|c       -- value is one of a pipe-separated set
*   field contains sub   -- substring match
*   @name                -- member of cohort/usercohort `name`,
*                           same table, resolved lazily so
*                           cohorts can reference each other
*                           regardless of definition order
*   not @name            -- not a member of cohort `name`

description = <string>
* Optional one-line prose description of who/what this cohort
* is (e.g. "Windows domain controllers"), for a dashboard or a
* human to read.

[lookup:<id>:<name>]
* A named table within world `<id>`, for a `file`/`mvfile`/
* `seqfile` token binding to resolve against by basename,
* instead of against the world's own host or user table.

disabled = <boolean>
* Set to 1 to hide this lookup, including a shipped definition. Default: 0.

file = <string>
* Path to the lookup's CSV, relative to the app that defines
* this stanza.

fields = <string>
* Comma-separated column names for the lookup CSV, in file
* order.
* A column named `weight` is special: rows are then drawn in
* proportion to it (any positive number, they need not sum to
* anything in particular) instead of uniformly, so a rare
* outcome does not have to be encoded by listing the common
* line many more times than the uncommon line. 

description = <string>
* Optional one-line prose description of what this lookup
* table represents, for a dashboard or a human to read -- never
* parsed by the engine.

[activity:<world>:<name>]
* One synthetic activity: something the world does, on a schedule, that
* produces log events. Stanza names MUST be `[activity:<world>:<name>]`,
* e.g. [activity:e8:sysmon_process_1] -- NOT [sysmon_process_1]. Splunk's own
* conf merging means an unprefixed stanza name from two different source
* packs becomes a SINGLE merged stanza, with keys overwritten by whichever
* app sorts last; the prefix is what keeps two packs' activities from
* silently absorbing each other's keys. The `activity:` kind additionally
* keeps an activity apart from the [format:...] stanza of the same name,
* which shares this file.
*
* An activity says WHEN events fire and to whom; the [format:...] stanza it
* points at says WHAT they look like on the wire.

behaviour = <string>
* Which behaviour schedules this activity across a day. One of the built-in
* names documented in the sections below, or a name a plugin registered
* with `@register` of its own.

format = <string>
* Full name of the [format:<world>:<name>] stanza supplying this activity's
* sample and token substitutions, e.g. `format:e8:sysmon_process_1`. It is
* the whole stanza name, prefix included -- a stanza is called the same
* thing here as it is on disk and in REST. Several activities may point at
* one format, which is how a logon and a logoff activity share one sample.

world = <string>
* Which [world:<id>] this activity belongs to. Defaults to the `<world>`
* segment of the stanza name if that names a known world, else to the only
* world configured if there is exactly one. Set
* this explicitly when a pack is ADDING activities to an existing world
* rather than bringing its own -- e.g. a pack prefixed `acme:` contributing
* activities to the `e8` world sets `world = e8` on every stanza.

disabled = <boolean>
* Disable just this activity without disabling the whole world's input.

identity = <string>
* Must be unique among enabled activities in the same world.
* Overrides the hash input every timing and content draw for this activity
* uses, and the key every emitted event's dedup/backfill state carries.
* Defaults to the `<name>` segment of the stanza name -- everything after
* `activity:<world>:`. Deliberately NOT the whole stanza name: renaming the
* pack that owns an activity, or moving it to another world, must not
* reshuffle history already indexed under the old draws. Only set this to
* keep drawing under an even older name than the current stanza name implies.

label = <string>
* Human-readable name shown in the Discovered activities panel and REST.
* Defaults to `identity`.

only = <string>
* Regex. If set, only template events from the format's `sample` that match
* it are used by this activity -- e.g. a session activity and its paired
* logoff activity both point at the same format and use `only` to split
* logon lines from logoff lines. This is the one sample-related key that
* stays on the activity, because it is what makes two activities sharing
* one format differ.

# ------------------------------------------------------------------
# behaviour = admin -- Like presence, but over privileged accounts, with an after-hours tail.
# ------------------------------------------------------------------

cohort = <string>
* host pool a rate event's machine is drawn from when host_from_user is not set (default: endpoints)

users = <string>
* which world cohort of people the rate applies to (default: interactive)

per_user_hour = <number>
* expected events per logged-on user per hour, before ctx.scale (default: 1.0)

always_on = <boolean>
* treat every user as present all day instead of following logon/logoff -- for service accounts (default: off)

floor = <number>
* a baseline rate added on top of the population-driven one, regardless of who is logged on (default: 0.0)

host_from_user = <boolean>
* draw the event's host from the acting user's own machine rather than from `cohort` (default: on)

# ------------------------------------------------------------------
# behaviour = derived -- Follows a parent activity's events, one child a delay after each.
# ------------------------------------------------------------------
# A derived activity has no schedule of its own: it follows another
# activity's planned events, one child record a delay after each parent
# record, with the parent event's user and host. Its format can copy values
# out of the parent's rendered text with `replacementType = parent` tokens,
# so an id or an address passes hop by hop, and every lookup along a chain
# draws with the chain root's key, so one occurrence agrees on its site or
# node. A child is planned on the day it lands, so a delay crossing midnight
# loses nothing. A parent can itself be derived.
#
# A missing parent, a parent that was skipped, a loop, or a malformed
# `delay` or `parent_only` skips the activity -- and everything derived from
# it -- with a load-time log line, like every other skip.

parent = <string>
* The full stanza name of the activity this one follows, e.g.
* activity:e8:sfdc_loginhistory@direct. Required. It must be in the same
* world and must itself load.

parent_only = <string>
* Regex. Only parent events whose rendered text matches it are followed,
* e.g. "Status": "Success" to follow successful logins only. Default: every
* parent event.

delay = <string>
* How long after the parent event the child lands: a duration such as 30s
* or a range such as 10s:600s drawn per event (units s, m, h, d). Never
* negative -- the root of a chain is its earliest record. Default: 0s.

chance = <number>
* Probability, 0 to 1, that a qualifying parent event is followed at all.
* Default: 1.

burst = <string>
* min,max how many child events follow one parent event, each with its own
* delay draw. Default: 1,1.

cohort = <string>
* Redraw the child's host per event from this host cohort instead of
* inheriting the parent event's -- the PSM target rather than the admin's
* workstation. Default: inherit the parent's host.

# ------------------------------------------------------------------
# behaviour = fleet -- Every host in a cohort, every cycle.
# ------------------------------------------------------------------

cohort = <string>
* which world cohort of hosts checks in (default: hosts)

cycle = <positive integer>
* seconds between one host's check-ins (default: 1800)

all_variants = <boolean>
* emit the whole template variant list per pass instead of one line of it -- for a services or version snapshot source (default: off)

# ------------------------------------------------------------------
# behaviour = presence -- A rate per logged-on user per hour.
# ------------------------------------------------------------------

cohort = <string>
* host pool a rate event's machine is drawn from when host_from_user is not set (default: endpoints)

users = <string>
* which world cohort of people the rate applies to (default: interactive)

per_user_hour = <number>
* expected events per logged-on user per hour, before ctx.scale (default: 1.0)

always_on = <boolean>
* treat every user as present all day instead of following logon/logoff -- for service accounts (default: off)

floor = <number>
* a baseline rate added on top of the population-driven one, regardless of who is logged on (default: 0.0)

host_from_user = <boolean>
* draw the event's host from the acting user's own machine rather than from `cohort` (default: on)

# ------------------------------------------------------------------
# behaviour = session -- Fires once per user session, at its edge.
# ------------------------------------------------------------------

edge = <string>
* logon or logoff -- which end of the session to fire at

host_kind = <string>
* which host pool `world.host_for` draws the session's machine from: endpoint, server, dc, jump or priv (default: endpoint)

users = <string>
* which world cohort of people to iterate (default: interactive)

burst = <string>
* min,max how many events fire at the session edge, e.g. credential-validation/ticket/session-creation landing within a few seconds of each other (default: 1,1)

# ------------------------------------------------------------------
# behaviour = window -- A fixed daily window, spread across a cohort or a user population.
# ------------------------------------------------------------------

start = <number>
* local hour the window opens (default: 1.0)

end = <number>
* local hour the window closes (default: 4.0)

cohort = <string>
* iterate a host cohort instead of a user population, when set

users = <string>
* which world cohort of people to iterate when `cohort` is not set (default: interactive)

per_pass = <positive integer>
* how many events per target inside the window, before ctx.scale (default: 1)

all_variants = <boolean>
* emit the whole template variant list per pass instead of one line of it -- for a baseline or snapshot source that dumps its whole sample each time it runs (default: off)

[format:<world>:<name>]
* Eventgen-style replacements for a sample. Name this stanza exactly what
* the [activity:...] stanza's `format = ` key points at -- prefix included.

description = <string>
* Optional one-line prose description of what this binding is (the vendor
* log format it renders, and roughly what it carries) -- for a dashboard or
* a human to read, never parsed by the engine itself.

sample = <string>
* Template sample file to render events from, relative to `sample_app`'s
* samples/ directory. It lives here, on the format, beside the `breaker`
* and `sampletype` that decide how it is split -- so several activities
* pointing at one format all render from one sample, and differ only in
* their own `only` and behaviour.

sample_app = <string>
* App the sample file lives in. Defaults to the app that owns THIS
* [format:...] stanza -- not the activity's app, which is a different
* stanza and may be a different app. Only needed when a format's sample is
* shipped by a different app than the format stanza itself.

index = <string>
* Index events in this format are sent to, unless overridden by the
* input's `index_override`. Default: main.

sourcetype = <string>
* Sourcetype stamped on events in this format.

source = <string>
* Source field stamped on events in this format. Defaults to
* `synthgen:<stanza name>`.

host = <string>
* Host field stamped on events in this format, if not resolved from a
* `host` token replacement below.

host_authoritative = 0 | 1
* Whether `host` above wins over the machine the event is about. Default 0:
* the generator knows which host each event belongs to and stamps that, which
* is what an endpoint format wants -- a Sysmon event is written by the machine
* it describes.
* Set 1 for a format whose events are written by an appliance or a collector
* instead: a BIG-IP access log is forwarded by the BIG-IP and the browsing
* laptop in it is `src_ip`, not `host`. The same applies to a proxy, a vault,
* an authentication server or a scanner, none of which run on the machine
* their records are about.

breaker = <string>
* Regex the sample file is split into individual template events on.
* Blank means one event per line.

emit_lines = 0 | 1
* Whether a multi-line template event is delivered as one Splunk event
* (default 0) or as one event per line (1).
* Set 1 for a format whose records are separate events that share a
* correlation id -- Linux auditd is the case this exists for: one execve
* emits SYSCALL, EXECVE, CWD, PATH and PROCTITLE records, each its own
* event, all carrying the same audit(<epoch>.<ms>:<serial>) stamp.
* Use `breaker` to make the group one template event so the tokens resolve
* once and match across it, then this to hand the lines to Splunk
* separately. A sourcetype's own LINE_BREAKER cannot do this: modular-input
* XML delivers each <event> pre-formed, so line breaking never runs on it.

sampletype = <string>
* How the sample file is structured: `raw` (one event's literal text per
* record, the default) or `csv` (each row is rendered against a header).

token.<N>.token = <string>
* Regex matched against a template event's rendered text. A pattern WITH a
* capture group replaces the contents of group 1 and leaves the rest of the
* match alone; a pattern with none replaces the whole match. `<N>` is a
* 0-indexed sequence number, and ORDER IS SIGNIFICANT: tokens are applied
* in ascending `<N>` order and a later token's regex is matched against the
* text AFTER earlier tokens have already substituted into it -- some vendor
* formats' lookbehind patterns only make sense against that partially
* rendered text, not the original sample line.

token.<N>.replacementType = <string>
* One of the types the engine implements (see formats.py):
*   file / mvfile / seqfile  -- resolve to a column of the world's host or
*       user table, or of a named [lookup:<id>:<name>], keyed by the
*       `<file>:<column>` in `replacement` below. `mvfile` and `seqfile`
*       are accepted as synonyms of `file` to provide compatibilty with
*       eventgen.conf files. it does not matter here, because a generated
*       event always knows exactly which host and which user it belongs to.
*   timestamp / replaytimestamp -- format the event's own timestamp with
*       the strptime/strftime format string in `replacement`, in the local
*       time the world runs in. `replaytimestamp` is accepted as a synonym
*       of `timestamp`.
*   utctimestamp -- the same, converted to UTC first. Use this and not
*       `timestamp` whenever the format being filled in states its zone --
*       a trailing `Z`, an ISO-8601 offset, a field a vendor documents as
*       UTC.
*   random / rated -- a random value drawn per the spec string in
*       `replacement` (e.g. `integer[1000:65535]`). `rated` is accepted as
*       a synonym of `random`.
*   static -- the literal string in `replacement`, unchanged.
*   parent -- for an activity with `behaviour = derived`: the regex in
*       `replacement` is run over the parent event's rendered text, and
*       group 1 (or the whole match, when it has no group) is the value.
*       This is how a child record carries its parent's id or address. On
*       an event that has no parent the token never has a value, and the
*       field keeps the sample's own.

token.<N>.replacement = <string>
* Argument to the replacement type above: a `<file>:<column>` reference for
* file/mvfile/seqfile, a strftime format for timestamp/replaytimestamp/
* utctimestamp, a random spec for random/rated, a literal string for
* static, or a regex over the parent event's text for parent.

token.<N>.offset = <string>
* Optional, timestamp/replaytimestamp/utctimestamp tokens only. Moves the
* rendered time off the event's own: a duration such as `-3d` or `+6h`, or a
* range such as `-12d:-1d` drawn per event (units s, m, h, d). Use it for a
* date that belongs before or after the event, such as a vulnerability's
* publication date. A range draws from the event's own key and the token
* number, so the same event always renders the same date, and the draw
* never shifts another token's. Ignored, with a warning, on any other
* replacement type.
