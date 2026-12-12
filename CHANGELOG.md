# Changelog

## 1.1.2 (unreleased)

- Splunkbase accepts the package. `app.manifest` named `CHANGELOG.md` as the
  release notes, but the file was not in the package, so the Splunk Packaging
  Toolkit rejected the upload. The manifest no longer names release notes.

## 1.1.1 (2026-12-12)

- The package passes AppInspect's ARM (aarch64) check. The gRPC, protobuf and
  OpenTelemetry libraries that solnlib 8 pulls in for an optional telemetry
  module are left out of the build; nothing in synthgen uses them, and two of
  them shipped x86-64-only compiled files. The app is pure Python again.
- Documentation corrections: six built-in behaviours, the reporting command
  line needs a Splunk installation, and a behaviour reads its own keys with
  `source.get()`.

## 1.1.0 (2026-12-12)

- Correlated records: `behaviour = derived` activities follow a parent
  activity's events, with parent tokens and chain-scoped lookups.
- Timestamp tokens relative to the event time (`token.<N>.offset`).
- React versions of the Status, World Explorer and Coverage dashboards, with
  sortable and filterable tables. The classic dashboards stay under a menu.
- World Explorer reports every sample and sourcetype a world uses, and whether
  the engine renders it.
- The per-run event and time budget is set on the input rather than fixed in
  code.
- The checkpoint tracks each activity, so an activity added later backfills
  its own window alone.
- World builder and Activity builder work with a screen reader and a keyboard:
  every field has a name, focus is visible, and text and outlines meet WCAG 2.1
  AA contrast.
- One chart palette for the classic and React dashboards, checked for
  colour-blind readers and contrast on white, with screen-reader text for
  every stacked bar.
- The Activity builder's event preview and Check work again. Since 1.0.0 the
  page called operations that the `activity:` rename had removed.
- Fixes to the React pages' searches, navigation and input listing, and to the
  `| synthgen` command's Python version declaration.

## 1.0.0 (2026-09-06)

- First release.
