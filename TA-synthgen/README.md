# TA-synthgen

Deterministic synthetic telemetry, streamed into this instance or sent to any
HTTP Event Collector receiver.

TA-synthgen simulates a world of hosts and people, decides who is logged in to
what and when, and renders the result as events in whatever log formats it is
given. Everything derives from a seed, so the same seed always produces the
same world and the same events for the same window.

This app ships the engine and a small `demo` world of 6 hosts, 3 people and 4
activities as a worked example. It carries no vendor sample data of its own.
Everything vendor-specific lives in a separate **source pack** app.

The first part of this file is what an administrator needs to install and run
the add-on. The rest covers the internals: how the pieces fit, and why they fit
that way.

## Requirements

- Splunk Enterprise 9.3 or 10.0, on Linux. This release has not been vetted for
  Splunk Cloud Platform.
- Python 3.9 through 3.13, as shipped inside Splunk. The engine is pure
  standard library Python; the add-on vendors its own runtime dependencies.
- The `admin_all_objects` capability, to save from the authoring pages.
- Install it on the tier that should generate the events, normally a heavy
  forwarder or a standalone instance. Indexers and search heads that receive
  the events need no part of Synthgen.

## Installation

1. Install from Splunkbase (**Apps > Find More Apps**, search for Synthgen), or
   upload the package through **Apps > Manage Apps > Install app from file**.
2. **Restart Splunk.** The modular input scheme, the REST handler behind the
   authoring pages and its Splunk Web exposure are read at startup only, so
   without a restart the input kind is unknown and the pages answer 404.

Every input ships turned off, so installing the add-on writes no events.

To upgrade, install the new version over the old one and restart. Your
configuration in `local/` and in source pack apps is kept, and each input's
checkpoint lives outside the add-on, so a running world resumes rather than
backfilling again. To uninstall, turn off every Synthgen input, remove the
add-on and restart.

## Configuration and first run

1. Open **Synthgen** from the apps menu. The `demo` world (6 hosts, 3 people,
   4 activities) is there already.
2. To send events to another Splunk deployment, add a receiver under
   **Configuration > HEC receivers**: its base URL, its token, and whether to
   verify its certificate. The token goes into Splunk's credential store.
3. Under **Configuration > Inputs**, turn on the `demo` input, or create one input per world,
   choosing the world, a seed, `output = stream` (into this instance) or
   `output = hec` (to a receiver), and how many days to backfill.
4. Check the result on **Synthgen status**, or preview without indexing
   anything: `| synthgen preview world=demo count=10`.

**World builder** and **Activity builder**, under **Build**, create worlds and
activities without hand editing a configuration file. Vendor-specific content
belongs in a separate source pack app; see "The source-pack contract" below.

## Network connections

Synthgen sends nothing to its author or any third party and collects no usage
data. The only outbound connection it makes is to a HEC receiver you configure,
for an input set to `output = hec`. Every event it produces is synthetic, and
the demo world's hosts, users and private IP addresses are invented.

## Support

Synthgen is developer-supported, on a best-effort basis. Report a problem or
ask a question by opening an issue at https://github.com/langfcorp/synthgen/issues. The
full documentation is at https://langfcorp.github.io/synthgen/.

Include the Splunk version, the add-on version and the output of
`index=_internal sourcetype=splunkd component=ExecProcessor synthgen` with a
report. The Troubleshooting section at the end of this file covers the common
failures.

## Licence

Apache License 2.0. See `LICENSES/LICENSE.txt`.

---

# Internals

## Layout

```
bin/synthgen.py             modular input entry point; filename must equal
                            the scheme name or splunkd never runs it
bin/synthgen_cli.py         authoring entry point
bin/synthgen_command.py     the `| synthgen` generating command
bin/synthgen_setup_rest.py  REST handler behind the authoring pages
bin/lib/synthgen/           the engine, pure standard-library Python
default/synthgen.conf       the demo world, its activities and their formats
README/synthgen.conf.spec   the key reference splunk btool check validates on
samples/                    the demo world's template text
lookups/                    the demo world's host and user tables
```

The engine's own modules carry a one-line docstring each saying what they do.
Read those first: `conf` reads and merges, `world` builds the population,
`catalogue` and `formats` resolve activities and their rendering, `planner`
decides what happens when, `render` produces the text, `output` and `hec` ship
it, and `runner` drives one pass of the modular input.

## The one-input-per-world model

A `synthgen://<name>` modular input runs exactly **one** named world.
`world = <id>` names a `[world:<id>]` from the merged `synthgen.conf`, and each
run emits whatever window of events fell due since the input last ran, or, on
the very first run, `backfill_days` of history. Then it exits. The interval
scheduler in `splunkd` is what keeps this alive.

Running two worlds means creating two inputs, which is also how each gets its
own seed, scale, index and checkpoint state: one process per world, never
several worlds interleaved in one process.

A single pass is bounded by the input's `max_events_per_run` (default a
million) and `max_seconds_per_run` (default an hour), whichever it reaches
first; the rest of the window carries over to the next interval. Both are conf,
not code: `0` lifts the limit, and a lower value paces a backfill more gently.
The checkpoint is written when a pass finishes, so a pass that dies part-way
re-emits from the previous one -- the reason to keep some cap on a very large
backfill.

The checkpoint is `state-<stanza>.json` in the checkpoint directory splunkd
hands the input. It holds how far the input has emitted, which activities that
covers, a hash of the seed, scale and world, and any backfill still owed. An
activity added later backfills its own `backfill_days` alone, after the live
window, while every other activity resumes; a removed one changes nothing; a
changed seed, scale or world is reported and restarts the whole window, rather
than pretending old progress still describes the new world.

Every input ships `disabled = 1` in `default/inputs.conf`. Installing this app,
or a source pack on top of it, must never start writing events into someone's
indexes unasked.

## Where the events go

Each input picks one of two outputs with `output` in `inputs.conf`. The events
are identical either way: same seed, same world, same per-event `time`, `host`,
`source`, `sourcetype` and `index`. Switching an input from one to the other
changes the delivery and nothing else.

**`output = stream`**, the default, writes events to splunkd as modular input
XML on stdout, which indexes them on the instance running the add-on. There is
nothing to configure: no token, no listener, no certificate, no network hop.
This is what you want when the generator and the index live on the same box,
which is the usual case.

**`output = hec`** posts events to an HTTP Event Collector receiver. Use it
when the events belong somewhere other than the instance generating them: a
central indexer, another cluster, or a pipeline in front of one.

`output = hec` requires an **account**, a receiver configured once on the
Configuration page and named by the input. The receiver is not described on the
stanza, because `hec_token` is a credential and a stanza key is clear text in
`local/inputs.conf`. UCC stores it in `storage/passwords` instead, and
`synthgen.credentials` reads it back through solnlib's `conf_manager` at run
time.

```
# local/inputs.conf
[synthgen://e8]
output  = hec
account = my_receiver
```

`runner.hec_config_error` validates the resolved account: URL shape, an
explicit TLS decision, and a readable CA bundle when verification is on. It
runs both at save time in the UI and at run time in the input, because a stanza
hand-written into `local/` never passes through the first.

Two things behave the same in both modes and are worth knowing about.
`index_override` still overrides every event's index, and `backfill_max_eps`
still throttles a catch-up run: the splunkd indexing queue is as capable of
being buried under a week of backfill as any HEC endpoint is.

## The source-pack contract

A source pack is an ordinary Splunk app. It needs nothing that registers it
with TA-synthgen; Splunk's own conf merging is the discovery mechanism.

```
MyPack/
  default/synthgen.conf         required: activities, formats, optionally a world
  default/app.conf
  bin/synthgen_behaviours.py    optional: a behaviour of your own
  README/synthgen.conf.spec     only if that module adds keys
  samples/                      template text each format renders from
  lookups/                      every table the engine reads by row
  metadata/default.meta         must export = system
```

Three rules matter more than the rest.

**Every stanza name carries its kind and its world.** There are seven kinds:
`world:`, `schedule:`, `cohort:`, `usercohort:`, `lookup:`, `activity:` and
`format:`. The segment after the kind is the world id, so
`[activity:e8:sysmon_process_1]`, never `[sysmon_process_1]`. Merged conf means
an unprefixed `[sysmon_sample]` shipped by two packs becomes a *single* merged
stanza, with keys overwritten by whichever app sorts last. The world segment is
what keeps them apart, and the kind is what keeps an activity apart from the
format of the same name now that both live in one file.

An **activity** says when events fire and to whom; the **format** it points at
says what the resulting event looks like. Several activities may share one
format, which is how a logon and a logoff come out of a single sample.

**`metadata/default.meta` must `export = system`.** Without it the pack's
stanzas do not appear in the merged view TA-synthgen reads, and its activities
silently do not exist.

```
[]
access = read : [ * ], write : [ admin, sc_admin ]
export = system
```

**`world = <id>` on an activity decides whether a pack adds to an existing
world or brings its own.** Leave the pack's `[world:<id>]` out entirely and set
`world = e8` on every activity stanza, and the pack's activities run against
someone else's hosts and users instead of shipping a redundant inventory. A
pack that *is* the world defines `[world:e8]` and lets each activity's world
segment resolve `world` implicitly.

Every `[cohort:...]`, `[usercohort:...]`, `[lookup:...]` and `[format:...]`
stanza also takes an optional `description`: one line of prose for a human, or
for World Explorer, to read, never parsed by the engine. It is the only place
a format's "which vendor format is this" gets written down anywhere but the
stanza name.

### A behaviour of your own

The five built-in behaviours (`session`, `presence`, `admin`, `fleet`,
`window`) decide *when* an activity fires. A pack needing a shape none of them
gives ships its own at `bin/synthgen_behaviours.py`:

```python
from synthgen.behaviours import Behaviour, register
from synthgen.planner import PlannedEvent


@register
class RegistrySurvey(Behaviour):
    name = "registry_survey"
    params = (("cohort", "which host cohort is surveyed"),)

    def plan(self, ctx, source, day):
        ...
        return [PlannedEvent(when, source.identity, host, None, key), ...]
```

The engine walks every installed app for that file and imports it on `load()`,
so `@register` runs exactly as it does for a built-in and
`behaviour = registry_survey` resolves on any activity stanza. Rules:

- **The module imports with only the standard library and `synthgen.*`.** A
  pack has no vendored `lib/`, so `import requests` at the top of it is a load
  failure, and the engine logs and skips a pack whose module raises.
- **`name` must not collide** with a built-in or another pack's behaviour. A
  clash is refused rather than silently resolved, so pick a prefixed name.
- **An edit takes effect on the input's next scheduled run.** Each run is its
  own process and re-imports the module. This is `bin/` Python, not conf, so
  `reload.*` in `app.conf` does nothing for it.
- **Document its `params` keys** in the pack's own `README/synthgen.conf.spec`,
  in a `# behaviour = <name>` section matching the shape the built-ins use, or
  `splunk btool check` calls every one of them an invalid key.

## Authoring pages

Two views under **Build** in the app nav. Both are additions to the
conf-editing route rather than replacements for it: everything they write is
ordinary `local/` conf that can be read, compared and hand-edited afterwards.

- **World builder** (`synthgen_world_builder`) creates or edits a world: the
  two inventory tables, the working day, and the cohorts activities draw from.
  It can also generate the inventory from a size, a shape and a seed.
- **Activity builder** (`synthgen_activity_builder`) turns a sample into a
  working activity in five steps: Sample, Format, Tokens, Behaviour, and
  Preview and save. The first three write the format and the fourth writes the
  activity.

The preview is the point of the second page. It renders real events through the
same engine an input would use, and reports for every token how many
substitutions it actually made. A token that fills nothing is the failure worth
catching there: it costs nothing, says nothing, and ships every event with the
vendor's own value in that field forever.

### What World builder writes, and where

**The target app is a decision, not a default.** The form's *Write into app*
box lists the installed apps and accepts a name that does not exist yet, in
which case it is created. Everything a world consists of goes into that one
app:

| where | what |
| --- | --- |
| `<app>/local/synthgen.conf` | `[world:<id>]`, `[schedule:<id>]` (only the keys changed from their defaults) and one stanza per cohort |
| `<app>/local/transforms.conf` | `[synthgen_hosts_<id>]` and `[synthgen_users_<id>]`, the two aliases World Explorer cannot compose a lookup name without |
| `<app>/lookups/` | `<id>_hosts.csv` and `<id>_users.csv`, when the inventory generator is used |

Two reasons the choice matters:

- **A relative path resolves against the app that defines the stanza**
  (`world.World.__init__`), so `hosts = lookups/acme_hosts.csv` means *that
  app's* `lookups/`. Pointing a world at a table in a different app does not
  work, and the form says so when you name one.
- **`lookups/` has no `local/` layer.** It is the app's own shipped directory,
  so an upgrade that replaces the app directory takes a generated inventory
  with it. A world in a pack of its own is therefore the upgrade-safe
  arrangement, because nobody upgrades a pack this page created. Writing into
  TA-synthgen is convenient and fine for a throwaway, and is the default.

An app created here is made through splunkd rather than by writing a directory,
because a directory splunkd has not loaded is not an app it will accept conf
into until a restart, which is the failure this endpoint exists to avoid. It is
created at the moment hosts and people are generated, because that is when the
pack first has to hold something; saving a world into an app that does not
exist yet is refused, and says to generate first. A created app gets
`is_visible = 0`, so a world does not add a tile to the Splunk home screen for
an app with nothing in it to look at.

Stanzas written outside TA-synthgen are exported to system scope one by one
through each object's `/acl` endpoint, the REST equivalent of the
`export = system` the source-pack contract requires. **The engine does not care
either way**: `conf.load_merged` walks the apps directory on disk and never asks
splunkd, so a world generates events regardless. The dashboards do care,
because they read config through `| rest` in TA-synthgen's own namespace.
Getting it wrong produces the confusing half-state where an input happily
generates a world World Explorer cannot see, so a save that could not export
says so in its result.

Saving needs the **`admin_all_objects`** capability (`capability.post` in
`default/restmap.conf`); reading either page needs nothing beyond access to the
app. Splunk's own apps (`search`, `system`, `launcher` and the rest) are
refused as targets, as is any name that is not a plain app name.

**A deactivated app is neither offered nor accepted.** `conf.load_merged` skips
one entirely, so a world written into it is config the engine is guaranteed
never to read, and the failure is completely silent because the stanzas are on
disk and look correct. This is the same rule the merge itself applies, and for
the same reason: a deactivated app must contribute nothing, in either
direction.

Nothing on either page creates, enables or edits an **input**. A world is a
description, and running one stays a deliberate act in Settings > Data inputs.

One thing a generated inventory does not do is make somebody else's activities
work against it. A binding resolves a `file`/`mvfile` token by the table's
**basename**, so a pack written against `demo_hosts.csv` does not find a
generated `acme_hosts.csv`. The engine says so at load time (`names no table
this world registers`) and leaves the field at the sample's own value rather
than failing. Running an existing pack's activities against a generated
inventory therefore means either naming the generated tables what that pack's
formats expect, or giving the world its own formats.

### The restart, and the two conf files nobody remembers

The pages are served by a REST handler (`bin/synthgen_setup_rest.py`)
registered in `default/restmap.conf` and exposed to Splunk Web in
`default/web.conf`. **Both files are read at startup only**, the same class of
thing as `README/inputs.conf.spec`. Installing or upgrading this app needs a
splunkd restart before the pages work, and without one they report HTTP 404.

The two files fail differently, which is worth knowing when one of them is the
problem:

```sh
# restmap.conf: is the endpoint registered at all?
curl -k -u admin:changeme https://localhost:8089/services/synthgen/setup/worlds

# web.conf: can the BROWSER reach it? This is the one that 404s on its own,
# with the command above answering perfectly, when [expose] is missing.
curl -k -u admin:changeme \
    https://localhost:8000/en-US/splunkd/__raw/services/synthgen/setup/worlds
```

The validation behind the page is not the page's own.
`bin/lib/synthgen/setup_api.py` runs the engine's real cohort resolver, CSV
reader and field mapper against a draft, so a cohort that validates in the form
resolves at generation time because it is the same code. A `match` naming a
column that does not exist, an `@reference` to nothing, a cycle between two
cohorts, or a `host_fields` list that disagrees with the file are all refused at
save time rather than at 2am in `_internal`.

## Dashboards

Each page below ships twice: as a React page built with Splunk UI
(`<name>_react`, what the menu opens), and as the classic SimpleXML dashboard
it was first written as, under the **Classic dashboards** menu. The React
pages are `<view type="html">` views whose bundles sit in
`appserver/static/pages/`, built from the repository's `ui/` directory (see
`ui/README.md`) and committed, so the add-on still builds with `ucc-gen`
alone.

- **Synthgen status** (`synthgen_status_react`, the default landing view;
  classic `synthgen_status`): operational health. Configured inputs, a count
  of each stanza kind in the merged `synthgen.conf`, the discovered
  activities, generation throughput, and errors from `_internal`. On the
  React page an input's row opens to every argument it runs with.
- **World Explorer** (`synthgen_explorer_react`; classic
  `synthgen_explorer_classic`): pick a world and see what defines it. Cohorts
  and their resolved sizes, activities and their formats, the behaviour
  catalogue, projected volume by activity and cohort, and the events-by-hour
  shape the schedule tuning actually produces. A cohort's row opens to the
  members its rule resolves to; an activity's row opens to its format, its
  sample event and what every token resolves to in this world. Its two
  relationship charts can switch to a table of the same numbers.
- **Add-on coverage** (`synthgen_coverage_react`; classic
  `synthgen_coverage`): which Splunk add-ons the installed source packs
  actually need, worked out from the sourcetypes their formats emit rather
  than from a list anybody maintains. A sourcetype no installed app defines
  `props.conf` for still indexes perfectly happily; it just arrives as
  unstructured text, with no field extractions and nothing for a data model
  to accelerate, which is the one failure mode of this app that looks exactly
  like success. The same panel set checks the target indexes, for the same
  reason.

Every classic page is `theme="light"`, because both stylesheets under
`appserver/static` are light palettes. A page that sets `theme="dark"` gets
dark Splunk chrome framing white cards. The two builder pages set no theme and
stay light only because `app.conf` lists `light` alone in `supported_themes`.
The React pages carry no stylesheet: they take whichever theme Splunk Web
picks for the app, which that setting makes light, and render correctly in
dark if it ever allows dark.

### The nav

`default/data/ui/nav/default.xml` carries no comments, because Splunk's nav
parser does not tolerate them, so what would be commented there is here
instead. `is_visible = 1` in `app.conf` obliges a nav at all, or the launcher
tile 404s.

**Every view is named explicitly and there is no `source="unclassified"`
collection.** That source does not mean "this app's other dashboards": the
modern nav fills it from every view whose ACL sharing is `global`, whatever app
owns it, so it renders a group holding every installed app's shared dashboards
and none of this app's own. Naming views costs nothing here, and only a named
entry can carry an icon.

**Icons.** `icon` works on `view`, `collection` and `a`, though
`share/splunk/search_mrsparkle/exposed/schema/nav.rnc` does not list it
(nothing enforces that grammar; a POST of this nav returns 200 with the
attribute intact). The modern nav parses the XML client-side
(`build/api/layout-modern-nav.js`, `iconName: e.getAttribute("icon")`) rather
than through `appnav.py`, which is why `appnav.py` mentions no icon. The value
is trimmed, lowercased and stripped of dashes and spaces, then looked up in a
fixed map; an unknown name silently falls back to the default icon. The whole
map on Splunk 10.4.2:

    bell, bookmark, bookshelf, chartcolumnpanel, chartgantt, chartgauge,
    chartline, chartpanels, cog, circlesfour, cylinder, cylinderindex,
    filechart, filemagnifier, filenode, forwarderuniversal, house, layout,
    layoutoverview, layerstriple, magnifier, monitor, networkconnector,
    nodetopology, organizernotebook, pulse, shieldkeyhole, star, tag

A `view` entry's label is the label of the dashboard itself, because
`appnav.py` builds it from the view manifest. The only way to change what the
nav says is to change the dashboard's `<label>`, which also changes the browser
tab and the app's dashboard listing.

## Reporting, in a search and on the command line

`bin/synthgen_cli.py` is the authoring entry point: `--report`, `--preview`,
`--list-worlds`, `--list-activities`, `--generate-inventory`. Nothing it does
sends an event or needs a HEC token. Run it inside the Splunk container as the
`splunk` user, through `splunk cmd python3`:

```sh
docker exec -u splunk splunk /opt/splunk/bin/splunk cmd python3 \
    /opt/splunk/etc/apps/TA-synthgen/bin/synthgen_cli.py --report --world e8
```

Use `splunk cmd python3`, **not** `/opt/splunk/bin/python3` directly. The
latter fails with `ImportError: libssl.so.3`, because it needs the
`LD_LIBRARY_PATH` that splunkd's own environment supplies and a bare `python3`
invocation does not get. The reporting flags need none of that if you would
rather run them straight from a checkout: everything under `bin/lib/synthgen/`
is pure standard-library Python, so `PYTHONPATH=bin/lib python3 -m synthgen.cli
--report --world e8 --apps-root ..` works on a laptop with no Splunk container
involved.

`--generate-inventory` writes the two CSVs a world is built on from a size, a
shape and a seed. It is what World builder's inventory generator calls, so
running it here and using the button there produce the same files. It prints
the `[world:<id>]` stanza the files imply, ready to paste, with a `host_fields`
that matches their header exactly, which is the detail worth having printed
rather than re-derived: `world._read_csv` skips the header row only when it
matches the declared fields exactly, and treats it as a host called
"machinename" when it does not.

Every row is drawn from `(seed, index)` alone, never from the rows around it,
so the inventory is a property of the seed. Regenerating with the same seed and
counts rewrites byte-identical files, and growing it from 40 hosts to 60 leaves
the first 40 exactly as they were.

### `| synthgen`

The same reports, in a search. World Explorer reads its projections through
this rather than through a lookup:

```
| synthgen behaviours                    every behaviour, built-in and pack-provided
| synthgen worlds                        every configured world
| synthgen activities world=e8           one row per activity that world resolves
| synthgen volume world=e8               projected per-activity events and bytes a day
| synthgen hourly world=e8               projected events by hour of day
| synthgen cohorts world=e8              each cohort's resolved size and what draws on it
| synthgen preview world=e8 count=10     rendered events, nothing sent
```

Omit `world` and the world-scoped modes report on every configured world.
`date`, `scale`, `seed` and `apps` mirror the CLI flags of the same names. A
mode is handed only the options it takes, so `| synthgen behaviours world=e8`
is an error rather than a filter silently ignored. `default/searchbnf.conf`
carries the syntax and examples for the search assistant, exported to system so
they are offered from any app's search bar.

Every row carries `_raw`, built as `key="value"` from the row's own fields, so
the events view and a bare `| search <term>` both work on them. `preview` is
the exception: its `_raw` is the rendered event itself. Its `count` is events
**returned**, per world. It prefers events still to come today, because a
preview should look like what the input is about to emit, and tops up backwards
through earlier today when the day is nearly over, so the answer does not
depend on what time you ask. Fewer rows than requested means the day genuinely
holds fewer, and the command says so.

There is deliberately **no `apps_root` option**. It would be a directory name
arriving from a search string, and `behaviours.load_plugins()` imports
`<root>/*/bin/synthgen_behaviours.py` from whatever it is handed, so an option
there would be arbitrary code execution as the search process for anyone able
to run the command, whatever their index permissions. The root is resolved from
the command file's own location.

Nothing on this path writes to the file system. The engine's write paths (the
inventory generator, the modular input's checkpoint, and the authoring pages'
sample upload) belong to the CLI, the input and the REST handler, and none is
reachable by naming it as a mode. Config is read through `splunk cmd btool` and
never edited here: writes go through the REST API in `synthgen_setup_rest.py`,
which is what makes them replicate across a search head cluster where a file
written on one member would not. If a mode ever needs scratch space, it belongs
under `searchinfo.dispatch_dir` from the getinfo metadata, which Splunk purges
when the search expires, never `/tmp`.

**`volume` and `hourly` plan a full day to size it**, so for a large world they
cost seconds of CPU rather than milliseconds: about 13s for a world of 65
activities over 162 hosts, against ~0.4s for a small one. `behaviours`,
`worlds` and `cohorts` are cheap. World Explorer runs `volume` once as a base
search that seven panels post-process, rather than once per panel, and a new
panel needing it should do the same.

The numbers are projections computed from config: deterministic given the same
seed, but never reconciled against what a running input actually generates.
Real per-activity reconciliation would need `synthgen.py` to log per-activity
counts, which it does not do today. The Generation panel on `synthgen_status`
is the closest thing to ground truth currently available, and it only tracks a
world's total throughput.

## Troubleshooting

**splunkd reads a modular input's scheme, and its allowlist of accepted
arguments, from `README/inputs.conf.spec`.** Without a spec file there the
scheme does not register at all, and nothing about it is even logged. If an
input produces nothing:

1. Check the scheme is actually registered: `GET /services/data/modular-inputs`
   should list `synthgen`. If it is not there, `README/inputs.conf.spec` is
   missing or unreadable.
2. Check every key the stanza sets is declared in `README/inputs.conf.spec`. An
   undeclared key is rejected by splunkd with a 400 and silently dropped, so
   the stanza looks like it exists but runs with that key absent, with no error
   visible anywhere in the UI.
3. Check the scheme XML says `use_single_instance false`. If it says `true`,
   splunkd ignores `interval` entirely and runs the input as a single
   persistent process instead of a scheduled one.

`README/synthgen.conf.spec` is hand-maintained: a behaviour that gains a
`params` key needs that key added to the spec by hand, or `splunk btool check`
calls it an invalid key. `inputs.conf.spec` is different: ucc-gen generates it
from `globalConfig.json` at build time, so it is not committed under
`package/`. `bin/synthgen.py --spec` prints the modular input's own spec to
stdout for splunkd's benefit at introspection time.
