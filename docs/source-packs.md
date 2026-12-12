---
sidebar_position: 4
---

# Writing a source pack

Synthgen ships the engine and a small `demo` world. It carries no vendor sample
data of its own, on purpose: vendor content has its own licensing, its own
release cadence, and its own audience. All of it belongs in a **source pack**.

A source pack is an ordinary Splunk app that adds activities, formats and
optionally a world of its own. It needs nothing that registers it with
Synthgen. Configuration merging in Splunk is the discovery mechanism.

---

## Layout

```
MyPack/
  default/
    synthgen.conf             # required: the activities this pack adds, the
                              # format each renders through, and optionally a
                              # world of its own
    app.conf
  bin/
    synthgen_behaviours.py    # optional: a behaviour of your own
  README/
    synthgen.conf.spec        # only if bin/synthgen_behaviours.py adds keys
  samples/                    # the raw template text each format renders from
  lookups/                    # every table the engine reads by row
  metadata/
    default.meta
```

Tables live in `lookups/` rather than in a private directory so that Splunk can
read them too, which needs a `transforms.conf` definition per file and a header
row. The engine skips that header row when it matches the declared
`host_fields` or `user_fields` exactly.

---

## Three rules that matter more than the rest

### Every stanza name carries its kind and its world

There are seven kinds: `world:`, `schedule:`, `cohort:`, `usercohort:`,
`lookup:`, `activity:` and `format:`. The segment after the kind is the world
identifier. So `[activity:acme:sysmon_process_1]`, never `[sysmon_process_1]`.

Merged configuration is why. An unprefixed `[sysmon_sample]` shipped by two
different packs becomes a *single* merged stanza, with keys overwritten by
whichever app sorts last. The world segment is what keeps two packs apart, and
the kind is what keeps an activity apart from the format of the same name, now
that both live in one file.

### `metadata/default.meta` must export to system

Without it, this pack's `synthgen.conf` stanzas do not appear in the merged
view Synthgen reads, and the pack's activities silently do not exist.

```
[]
access = read : [ * ], write : [ admin, sc_admin ]
export = system
```

### `world` decides whether a pack brings its own inventory

Leave the pack's own `[world:<id>]` out of `synthgen.conf` entirely and set
`world = acme`, or whichever identifier, on every activity stanza. The pack's
activities then run against somebody else's hosts and users instead of shipping
a redundant inventory of their own.

A pack that *is* the world defines `[world:acme]` and lets each activity's world
segment resolve `world` implicitly.

---

## Descriptions

Every `[cohort:...]`, `[usercohort:...]`, `[lookup:...]` and `[format:...]`
stanza takes an optional `description`: one line of prose for a human, or for
World Explorer, to read. The engine never parses it.

It is worth setting. A stanza name is the only other place a format's "which
vendor format is this" or a cohort's "who is actually in this" gets written
down at all.

---

## Correlated records

Some records only exist because another record did: an MFA challenge after a
login, a session on a target after the vault opened it. Author the first as any
activity, and the second as a `derived` activity that names it:

```ini
[activity:acme:acme_portal_mfa@login]
behaviour   = derived
world       = acme
parent      = activity:acme:acme_portal_audit
parent_only = "action": "login", "result": "success"
delay       = 5s:90s
format      = format:acme:acme_portal_mfa@login

[format:acme:acme_portal_mfa@login]
sample     = acme_portal_mfa.log
sourcetype = acme:portal:mfa
token.2.token           = "login_request_id": "([0-9A-Fa-f]{8})"
token.2.replacementType = parent
token.2.replacement     = "request_id": "([0-9A-F]{8})"
```

The child fires once per parent event that `parent_only` admits, `delay`
later, with the parent event's user and host, and renders from its own sample
and token table. A `parent` token copies a value out of the parent's rendered
text, so an id or an address passes hop by hop; every lookup along a chain
draws with the chain root's key, so the records of one occurrence agree on
their site or node. `cohort` redraws the child's host instead, for a record
written on a different machine (the target a vault session opens). A parent
can itself be derived, which is how a three-record chain is built.

The parent activity is untouched: adding a derived activity to a world moves
none of the events the world already produced, and the added activity backfills
its own window alone. A derived activity whose parent is missing, skipped or in
a loop, or whose `delay` or `parent_only` is malformed, is skipped with a
load-time log line, together with everything derived from it.

---

## A behaviour of your own

The six built-in behaviours decide *when* an activity fires. If a format needs
a shape none of them gives, such as a compliance survey that reports every
setting over several days, then a pack ships its own behaviour at
`bin/synthgen_behaviours.py`:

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

`plan` returns every `PlannedEvent` this activity produces on one local date.
`ctx` carries `.world`, `.seed` and `.scale`, and `source` is the
`catalogue.Activity` the engine built from the activity stanza. The engine's
own keys, such as `cohort`, `users`, `cycle`, `start` and `end`, are
attributes on it. A key only your behaviour reads is not: read it with
`source.get("key", "default")`, which returns the stanza's string, and
convert it yourself.

The engine walks every installed app for that file and imports it on load, so
`@register` runs exactly as it does for a built-in, and
`behaviour = registry_survey` then resolves on any activity stanza.

Four rules apply:

- **The module imports with only the standard library and `synthgen.*`.** A
  pack has no vendored `lib/` directory, so `import requests` at the top of it
  is a load failure. The engine logs and skips a pack whose module raises.
- **`name` must not collide** with a built-in or with another pack's behaviour.
  A clash is refused rather than silently resolved, so pick a prefixed name.
- **An edit takes effect on the input's next scheduled run.** Each run is its
  own process and imports the module afresh. This is `bin/` Python rather than
  configuration, so `reload.*` in `app.conf` does nothing for it.
- **Document its `params` keys** in the pack's own
  `README/synthgen.conf.spec`, in the same shape the built-ins use, or
  `splunk btool check` calls every one of them an invalid key.

---

## Checking a pack

Before shipping, install the pack on a Splunk instance alongside TA-synthgen
and run the reports from the command line. They read configuration, plan a
day, and render events without sending anything. They read configuration
through Splunk's `btool`, so they run through `splunk cmd python3` on that
instance:

```sh
CLI="/opt/splunk/bin/splunk cmd python3 /opt/splunk/etc/apps/TA-synthgen/bin/synthgen_cli.py"
$CLI --list-activities
$CLI --report --world acme
$CLI --preview 20 --world acme
```

Then, on an instance with the pack installed, check that the sourcetypes it
emits are actually parsed by something. The **Add-on coverage** page reports
which Splunk add-ons the installed source packs need, worked out from the
sourcetypes their formats emit rather than from a list anybody maintains. A
sourcetype no installed app defines `props.conf` for still indexes perfectly
happily. It simply arrives as unstructured text, with no field extractions and
nothing for a data model to accelerate, which is the one failure mode of this
add-on that looks exactly like success.

---

## Licensing

Synthgen is Apache 2.0, which covers the engine and its `demo` world. A source
pack is a separate app with its own terms, and a pack built from a vendor's
sample data is unlikely to be redistributable under them. Check before
publishing one.
