# Synthgen

Synthgen (`TA-synthgen`) is a Splunk add-on that generates deterministic
synthetic telemetry. It simulates a world of hosts and people, decides who is
logged in to what and when, and renders the result as events in the log
formats you give it. A modular input delivers those events on an interval,
into the local instance or to an HTTP Event Collector (HEC) receiver.

Everything derives from a seed, so the same seed always produces the same world
and the same events for the same time window.

## Get it

- **Splunkbase:** in Splunk, open **Apps > Find More Apps** and search for
  Synthgen.
- **This repository:** download `TA-synthgen-<version>.tar.gz` from the
  [latest release](https://github.com/langfcorp/synthgen/releases/latest) and
  install it through **Apps > Manage Apps > Install app from file**.

Restart Splunk after installing. Every input ships turned off, so installing
writes no events until you turn one on.

## Requirements

- Splunk Enterprise 9.3 or 10.0, on Linux. Splunk Cloud Platform is not vetted
  for this release.
- The `admin_all_objects` capability, to save from the authoring pages.

## Documentation

The full documentation is at https://langfcorp.github.io/synthgen/, and its
source is in [`docs/`](docs/):

- [Overview, installation and first run](docs/index.md)
- [Modelling a world](docs/worlds.md)
- [Settings reference](docs/reference.md)
- [Writing a source pack](docs/source-packs.md)
- [AI skills for building synthgen content](docs/skills.md)

## What's in this repository

- `TA-synthgen/`: the contents of the current release's package, for browsing.
  Install from the release download, not from this folder.
- `docs/`: the documentation, served by GitHub Pages.
- `skills/`: Agent Skills for creating worlds, activities and behaviours.
- `CHANGELOG.md`: what changed in each release.

Development happens in a separate repository, and this one is updated with
each release.

## Support

Synthgen is developer-supported, on a best-effort basis. Report a problem or
ask a question by opening an
[issue](https://github.com/langfcorp/synthgen/issues). Include the Splunk
version, the add-on version and the output of this search over the period the
problem happened:

```
index=_internal sourcetype=splunkd component=ExecProcessor synthgen
```

## Licence

Apache License 2.0. See [LICENSE](LICENSE). Third-party libraries bundled in
the package keep their own licences, listed under `TA-synthgen/lib/`.
