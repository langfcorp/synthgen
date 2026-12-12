# Agent Skills for synthgen

Three [Agent Skills](https://support.claude.com/en/articles/12512180-use-skills-in-claude) that teach an AI assistant to build content for the TA-synthgen Splunk add-on:

| Skill | Does |
| --- | --- |
| [synthgen-create-world](synthgen-create-world/SKILL.md) | Builds a world: hosts, users, schedule and cohorts |
| [synthgen-create-activity](synthgen-create-activity/SKILL.md) | Adds a data source, which synthgen calls an activity: when events happen and what they look like |
| [synthgen-create-behaviour](synthgen-create-behaviour/SKILL.md) | Writes a Python plugin for a timing pattern the built-in behaviours can't express |

`dist/` holds a zip of each skill to upload. `examples/synthgen_acme/` is the complete pack the three worked examples build, tested against TA-synthgen 1.1.0. Every name and address in it is made up.

Install instructions are in the docs: https://langfcorp.github.io/synthgen/docs/skills
