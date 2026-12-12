---
sidebar_position: 5
---

# AI skills for building synthgen content

Synthgen has three [Agent Skills](https://support.claude.com/en/articles/12512180-use-skills-in-claude).
An Agent Skill is a folder with a `SKILL.md` file that teaches an AI assistant
such as Claude how to do one job. With these installed, you can ask the
assistant to model a world, add a data source or write a behaviour, and it
writes the configuration the way synthgen expects, then checks it with the
synthgen CLI.

| Skill | What it does | Download |
| --- | --- | --- |
| `synthgen-create-world` | Builds a world: the hosts and users inventory, the working-day schedule, and the cohorts activities draw on | [zip](https://github.com/langfcorp/synthgen/raw/main/skills/dist/synthgen-create-world.zip) · [source](https://github.com/langfcorp/synthgen/blob/main/skills/synthgen-create-world/SKILL.md) |
| `synthgen-create-activity` | Adds a data source. Synthgen calls this an activity: an `[activity:]` stanza for when events happen and a `[format:]` stanza for what they look like | [zip](https://github.com/langfcorp/synthgen/raw/main/skills/dist/synthgen-create-activity.zip) · [source](https://github.com/langfcorp/synthgen/blob/main/skills/synthgen-create-activity/SKILL.md) |
| `synthgen-create-behaviour` | Writes a Python plugin for a timing pattern the built-in behaviours can't express, and wires an activity to it | [zip](https://github.com/langfcorp/synthgen/raw/main/skills/dist/synthgen-create-behaviour.zip) · [source](https://github.com/langfcorp/synthgen/blob/main/skills/synthgen-create-behaviour/SKILL.md) |

All three live in the [`skills` folder](https://github.com/langfcorp/synthgen/tree/main/skills)
of the repository.

## What each skill does

### Create a world

The assistant asks for a world id, a target app and the size of the estate.
It then generates the inventory with `synthgen_cli.py --generate-inventory`,
writes the `[world:]`, `[schedule:]`, `[cohort:]` and `[usercohort:]`
stanzas, registers the two lookups in `transforms.conf`, and sets
`export = system` in the app's metadata. It always defines the `endpoints`
and `interactive` cohorts the engine needs, and checks the world with
`--report`.

Try: *"Make a synthgen world called acme with 60 hosts and 40 users in its own
app."*

See [Modelling a world](worlds) for the concepts behind it.

### Create a data source (an activity)

The assistant takes a few sample log lines, saves them under `samples/`, and
writes a `[format:]` stanza with tokens that swap the sample's times, hosts,
users and ids for the world's values. It picks a built-in behaviour for the
`[activity:]` stanza, then previews the rendered events and reads any token
warnings.

Try: *"Add my portal's JSON audit log to the acme world as a source, one
record every ten minutes or so per staff member."*

In synthgen a source is an **activity**. The skill uses that term, and also
answers to "source", "feed" or "log type". See [Writing a source
pack](source-packs) and the [Configuration reference](reference).

### Create a behaviour

The assistant first checks whether one of the six built-in behaviours
(`session`, `presence`, `admin`, `fleet`, `window`, `derived`) already fits.
Only if none does, it writes `bin/synthgen_behaviours.py` in the pack app,
keeps `plan()` deterministic, reads the plugin's own keys with
`source.get()`, documents them in the pack's spec file, and previews a day
the shape should fire and a day it should skip.

Try: *"Our backups only run on working nights. Make a synthgen behaviour for
that and use it for a backup log on the acme servers."*

## Install the skills

### Claude apps (Claude.ai and Claude Desktop)

1. Download the zip for each skill you want from the table above.
2. In Claude, click **Plugins** in the sidebar.
3. Click **Add**, choose **Upload plugin**, and pick the zip. The skill shows
   under **Your plugins**. Repeat for each skill.

If your sidebar shows **Customize** instead, go to **Customize > Skills**,
click **+**, choose **Create skill**, then **Upload a skill**.

Skills need code execution. On Free, Pro and Max plans, turn on **Create and
edit files** under **Settings > Capabilities**. On Enterprise, an owner has to
allow code execution and skills for the organisation first. Anthropic's
[guide to using skills in Claude](https://support.claude.com/en/articles/12512180-use-skills-in-claude)
has the details.

### Claude Code

Copy the skill folders into your personal skills folder, so they work in
every project:

```sh
git clone https://github.com/langfcorp/synthgen.git
mkdir -p ~/.claude/skills
cp -r synthgen/skills/synthgen-create-* ~/.claude/skills/
```

Or put them in a project's `.claude/skills/` folder, for example the
repository where you keep your source packs, so everyone who works on it gets
them. Claude Code loads a skill when your request matches its description,
so you don't need to name it. See the
[Claude Code skills docs](https://code.claude.com/docs/en/skills).

### Other assistants

Each `SKILL.md` is plain Markdown with a short header. Any assistant that
supports Agent Skills can load the folders as they are. For one that
doesn't, paste the contents of the `SKILL.md` you need into the
conversation.

## What the skills need

- **TA-synthgen 1.1.0 or later** on a Splunk instance the assistant, or you,
  can run commands on. The checks use the synthgen CLI through
  `$SPLUNK_HOME/bin/splunk cmd python3`, because synthgen reads its
  configuration with Splunk's `btool`.
- **A pack app to write into.** The skills put worlds, activities and
  behaviours in an app of their own, such as `synthgen_acme`, never in
  `TA-synthgen`, so an upgrade doesn't remove them.

The skills write configuration files and preview events. They leave creating
or turning on a Synthgen input to you, because that starts writing events to
an index.

## The worked example

Each skill ends with a worked example. Together they build one small,
made-up pack: the `acme` world, a JSON audit log from a fictional web portal,
and a nightly backup log driven by a custom `acme_weekday_batch` behaviour.
The pack also has the MFA record from
[Correlated records](source-packs#correlated-records), which follows each
successful portal login.
Every name and address in it is invented.

The finished pack is in
[`skills/examples/synthgen_acme`](https://github.com/langfcorp/synthgen/tree/main/skills/examples/synthgen_acme).
To try it, copy that folder into `$SPLUNK_HOME/etc/apps/`, restart Splunk,
and run:

```sh
$SPLUNK_HOME/bin/splunk cmd python3 \
  $SPLUNK_HOME/etc/apps/TA-synthgen/bin/synthgen_cli.py \
  --report --world acme --date 2026-12-14
```

You should see 60 hosts and 40 users, and for that Monday about 1,860 portal
events, about 460 MFA events and 14 backup events.
