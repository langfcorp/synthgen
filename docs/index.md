---
sidebar_position: 1
---

# Synthgen

Synthgen (`TA-synthgen`) is a Splunk add-on that generates deterministic
synthetic telemetry. It simulates a world of hosts and people, decides who is
logged in to what and when, and renders the result as events in whatever log
formats you give it. A modular input delivers those events on an interval,
either into the local instance or to an HTTP Event Collector (HEC) receiver
somewhere else.

Everything derives from a seed. The same seed always produces the same world
and the same events for the same window, so restarting the process does not
give anyone a new laptop, and a week of backfilled history joins the live
stream without a seam.

Synthgen suits the cases a replay tool cannot cover: events that have to agree
with each other across activities, hosts and users that persist between runs,
and a history you can fill in and then continue.

![The Synthgen status page, listing every input and the activities each world runs](./img/01-status.png)

---

## Features

- **Deterministic generation.** A world of hosts and people derives from a
  seed. Regenerating with the same seed and the same counts rewrites
  byte-identical files, and growing a world from 40 hosts to 60 leaves the
  first 40 exactly as they were.
- **One input per world.** A `synthgen://<name>` modular input runs exactly one
  named world on an interval. Each run emits the window of events that fell due
  since the previous run, then exits.
- **Two delivery modes.** `stream` hands events to the local `splunkd` process
  as modular input XML. `hec` posts them to any HTTP Event Collector receiver.
  The events are identical either way.
- **Backfill.** On its first run an input fills in `backfill_days` of history
  under a rate limit, then continues forward from the same story. An activity
  added later backfills its own window alone; everything else carries on.
- **Source packs.** Vendor-specific activities ship as separate Splunk apps and
  are discovered through configuration merging. This add-on carries no vendor
  sample data of its own.
- **Authoring pages.** World builder creates and edits a world without hand
  editing a configuration file. Activity builder turns a pasted sample into a
  working activity and previews the events it produces.
- **Reporting in search.** The `| synthgen` generating command reports the
  engine's own view of the installed worlds: activities, cohorts, projected
  volume, hour-of-day shape, and rendered previews.

---

## Getting started

> Synthgen ships a `demo` world of 6 hosts, 3 people and 4 activities, so
> there is something to run the moment the add-on is installed.

---

### Requirements

- Splunk Enterprise 9.3 or 10.0, on Linux. This release has not been vetted
  for Splunk Cloud Platform.
- The `admin_all_objects` capability, to save from the authoring pages.
  Reading them needs nothing beyond access to the add-on.
- A restart of `splunkd` after installing or upgrading. See
  [Installation](#installation) for why this one is not optional.
- Nothing else. The engine is pure standard library Python, and the add-on
  vendors its own runtime dependencies.

Install the add-on on the tier that should generate the events, which is
normally a heavy forwarder or a standalone instance. Only that tier needs it:
the events it produces are ordinary events, and the indexers and search heads
that receive them need no part of Synthgen.

---

### Installation

1. In Splunk Web, select **Apps**, then **Find More Apps**, and search for
   **Synthgen**. Alternatively, download the package from Splunkbase, then
   select **Apps**, **Manage Apps** and **Install app from file**, and upload it.
2. Confirm the installation.
3. **Restart Splunk.**

For the general procedure, see the
[Splunk documentation on installing add-ons](https://docs.splunk.com/Documentation/AddOns/released/Overview/Installingadd-ons).

The restart matters more here than it does for most add-ons. The `splunkd`
process registers modular input schemes at startup only, never on a reload, and
it reads the scheme, including the list of settings the scheme accepts, from
`README/inputs.conf.spec`. Without a restart, `splunkd` knows the
configuration stanza but not the input kind, which looks exactly like a broken
input. The authoring pages need the restart for the same reason, because
`restmap.conf` and `web.conf` are also read at startup only.

Every input ships turned off. Installing Synthgen does not start writing events
into anyone's indexes. Turn a world's input on deliberately, once there is
somewhere for its events to go.

---

### Upgrading

Install the new version over the old one, from Splunkbase or from file, and
restart Splunk. Everything you configured lives in the add-on's `local/`
directory or in your own source pack apps, and an upgrade replaces neither.
Each input's checkpoint lives in Splunk's modular input checkpoint directory,
outside the add-on, so a running world resumes where it stopped rather than
backfilling again. The release notes on the add-on's Splunkbase page say when
a version changes that behaviour.

### Uninstalling

Turn off every Synthgen input first, then remove the add-on through **Manage
Apps** or by deleting `$SPLUNK_HOME/etc/apps/TA-synthgen`, and restart Splunk.
Events already indexed stay where they are. Source pack apps are separate apps
and stay installed until you remove them too.

---

### Configuration

A **world** is what an input simulates: its inventory of hosts and users, the
working day it models, and the cohorts its activities draw from. An
**activity** is something that world does on a schedule, and the **format** an
activity points at decides what the resulting events look like on the wire.
[Modelling a world](./worlds.md) covers all four in detail.

There are two ways to build one.

**Through the authoring pages.** Select **Synthgen** from the Splunk apps menu,
then **Build**, then **World builder**. The page creates or edits a
world and writes ordinary configuration into the app you name. It can also
generate the inventory itself, deriving hosts and people from a size, a shape
and a seed, so a world can be stood up on an instance that has no inventory
files to point at yet.

What the page saves is validated by the engine's own cohort resolver and file
reader rather than by a second set of rules living in a form, so a cohort that
validates in the page resolves when the input runs.

**By hand.** Write `[world:<id>]` and its cohort stanzas into
`local/synthgen.conf`. The [settings reference](./reference.md) documents every
key, and the generated specification files under `README/` carry the same
detail inside the add-on.

To send events to another Splunk deployment, configure a HEC receiver once
under **Configuration**, on the **HEC receivers** tab: its base URL, its token, and an explicit decision
about certificate verification. Splunk stores the token in its own credential
store rather than in a configuration file.

---

### Usage

Create one input for each world you want to run. In the add-on, select
**Configuration**, then **Inputs**; or select **Settings**, then **Data
inputs**, then **Synthgen**; or write the stanza into `local/inputs.conf`
directly.

| Setting | What it does |
| --- | --- |
| `world` | Which world this input runs |
| `seed` | The seed every draw this world makes derives from |
| `scale` | Multiplier applied to planned event volume |
| `interval` | How often to generate, in seconds |
| `backfill_days` | How much history to fill in on the first run |
| `backfill_max_eps` | Rate limit applied while catching up on history |
| `max_events_per_run` | Events one run sends before stopping; the next interval carries on. `0` for no limit |
| `max_seconds_per_run` | Seconds one run may spend before stopping. `0` for no limit |
| `output` | `stream` or `hec` |
| `account` | Which configured HEC receiver to post to, when `output` is `hec` |
| `index_override` | Force every event's index, whatever the format says |
| `apps` | Restrict which apps the engine reads configuration from |
| `reset_state` | Discard saved checkpoint state and start over |

Running two worlds means creating two inputs, which is also how each world gets
its own seed, scale, index and checkpoint state.

Each run is a separate process. It reads its checkpoint, emits the window of
events that fell due since the last run, writes the checkpoint back, and exits.
A single run stops at `max_events_per_run` events or `max_seconds_per_run`
seconds, whichever it reaches first, and resumes from that point on the next
interval. The defaults are a million events and an hour, so a backfill finishes
in a few runs; set either to `0` for no limit.

To post events elsewhere, set `output = hec` on the input and name a configured
receiver in **HEC receiver**. Nothing is discovered, defaulted or read out of
the environment in this mode. An input set to `hec` does not start unless the
receiver it names exists and is complete, and it says which part is missing. An
input that would rather have those things resolved for it is describing
`output = stream`.

Two dashboards report on what is running. **Synthgen status**, the landing
view, shows the configured inputs, how many stanzas of each kind the merged
`synthgen.conf` holds, the discovered activities, generation throughput, and
errors drawn from `_internal`. **World Explorer**
takes a world and reports what defines it: cohorts and their resolved sizes,
activities and the formats they render through (with the parent and delay of
a derived one), every sample and sourcetype the packs bring to the world and
whether the engine actually renders it, the behaviour catalogue, projected
volume, and the events-by-hour shape the world's schedule produces.
A third page, **Add-on coverage**, sits beside them and reports which Splunk
add-ons the installed source packs need, and whether anything on this instance
parses the sourcetypes they emit.

Each of the three exists twice: as a React page built with Splunk UI, which
the menu opens by default, and as a classic SimpleXML dashboard under
**Classic dashboards**. They show the same things. The React pages take
Splunk Web's theme for the app, let every table sort, filter and page, open a
row of the inputs, cohorts and activities tables to its detail, and read the
configuration once per page rather than once per panel.

![A Splunk search over events Synthgen generated, by sourcetype](./img/05-search.png)

---

## Examples

Preview what a world would generate, without sending a single event:

```
| synthgen preview world=demo count=10
```

Report the projected daily volume of every activity in a world:

```
| synthgen volume world=demo
```

The same reports run from the command line, which is useful while authoring a
source pack on a box with no Splunk Web in front of it:

```sh
/opt/splunk/bin/splunk cmd python3 \
    /opt/splunk/etc/apps/TA-synthgen/bin/synthgen_cli.py --report --world demo

/opt/splunk/bin/splunk cmd python3 \
    /opt/splunk/etc/apps/TA-synthgen/bin/synthgen_cli.py --list-worlds
```

Use `splunk cmd python3` rather than the bundled interpreter directly. A bare
invocation fails on a missing shared library, because it needs the library path
that the `splunkd` environment supplies.

The [settings reference](./reference.md) documents every mode of the
`| synthgen` command and every flag of the command line tool.

---

## Troubleshooting

Start here, in the add-on's own logging:

```
index=_internal sourcetype=splunkd component=ExecProcessor synthgen
```

**An input produces nothing.** Check that the scheme registered at all. A
request to `/services/data/modular-inputs` should list `synthgen`. If it does
not, then `README/inputs.conf.spec` is missing or unreadable, or Splunk has not
restarted since the add-on was installed. Nothing about this failure is logged.

**A setting appears to be ignored.** Every key a stanza sets must be declared in
`README/inputs.conf.spec`. The `splunkd` process rejects an undeclared key with
an HTTP 400 and drops it, so the stanza looks like it exists but runs with that
key absent, and no error is visible anywhere in Splunk Web.

**An input runs once and never again.** Check that the scheme reports it does
not use a single instance. If it says otherwise, `splunkd` ignores `interval`
entirely and runs the input as one persistent process instead of a scheduled
one.

**An authoring page reports HTTP 404.** A REST handler registered in
`restmap.conf` and exposed to Splunk Web in `web.conf` serves those pages, and
both files are read at startup only. Installing or upgrading therefore needs a
restart before the pages work. The two files fail differently: if the endpoint
answers on the management port but not through the browser, then the `web.conf`
exposure is the missing half.

```sh
# restmap.conf: is the endpoint registered at all?
curl -k -u admin:<password> \
    https://localhost:8089/services/synthgen/setup/worlds

# web.conf: can the browser reach it? This is the request that returns 404 on
# its own when the [expose] stanza is missing.
curl -k -u admin:<password> \
    https://localhost:8000/en-US/splunkd/__raw/services/synthgen/setup/worlds
```

**Events index as unstructured text.** A sourcetype that no installed app
defines extractions for still indexes perfectly happily. It simply arrives with
no fields, which is the one failure mode here that looks exactly like success.
The **Add-on coverage** page reports which sourcetypes the installed source
packs emit, and whether anything on this instance parses them.

**A world written into another app is invisible.** The engine skips a
deactivated app entirely, so a world written into one is configuration the
engine never reads, and the failure is silent because the stanzas are on disk
and look correct. Turn the app on first. World builder neither offers nor
accepts a deactivated app for the same reason.

---

## Versions supported

- Splunk Enterprise 9.3 and 10.0, on Linux
- Python 3.9 through 3.13, as shipped inside Splunk
- Not vetted for Splunk Cloud Platform

---

## Network connections and data handling

Synthgen makes no network connection of its own. It sends nothing to its
author or to any third party, and it collects no usage data.

The one outbound connection it can make is the one you configure: an input set
to `output = hec` posts its generated events to the HTTP Event Collector
receiver you name, at the URL you give, verifying that receiver's certificate
against the CA bundle you supply unless you turn verification off for that
receiver. The receiver's token is kept in Splunk's own credential store
(`storage/passwords`), never in a configuration file.

Every event Synthgen produces is synthetic. The bundled `demo` world's host
names, user names and private IP addresses are invented for the example.

---

## Support

Synthgen is developer-supported, on a best-effort basis. Report a problem or
ask a question by opening an issue at
[https://github.com/langfcorp/synthgen/issues](https://github.com/langfcorp/synthgen/issues).

When you report a problem, include the Splunk version, the add-on version, and
the output of this search over the period the problem happened:

```
index=_internal sourcetype=splunkd component=ExecProcessor synthgen
```

---

## Credits and acknowledgements

Built and maintained by Tom Langford.

---

## References

- [Modelling a world](./worlds.md), the concepts an input runs on
- [Settings reference](./reference.md), every key, mode and flag
- [Writing a source pack](./source-packs.md), for vendor-specific content
- [AI skills](./skills.md), for having an AI assistant build worlds, sources and behaviours
- [Splunk modular inputs](https://docs.splunk.com/Documentation/Splunk/latest/AdvancedDev/ModInputsIntro)
- [Splunk HTTP Event Collector](https://docs.splunk.com/Documentation/Splunk/latest/Data/UsetheHTTPEventCollector)

---

## Contributing

Report a problem or suggest a change by opening an issue at
[https://github.com/langfcorp/synthgen/issues](https://github.com/langfcorp/synthgen/issues).

---
