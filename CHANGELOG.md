# Changelog

## 1.1.3 (2026-12-14)

#### Fixed

- **A click on a builder field's "?" no longer reaches the field.** Each
  label is tied to its control, so a click on the help icon inside it
  toggled a checkbox, or moved focus into the input and closed the tip. The
  icon now opens its tip alone, and the field's name leaves out "Help".
- HEC inputs load their packaged dependencies and fail the run on a rejected
  batch or exhausted retries. The checkpoint stays at the last successful run.
- Inputs whose names formerly shared a checkpoint now have separate cursors.
  The engine rejects duplicate activity identities within a world. Rate and
  run limits count the events produced by multiline and multi-variant formats.
- Fleet check-ins keep their interval across midnight, and generated hosts
  retain unique addresses when the server and workstation subnets overlap.
- The builders persist cleared fields, removed tokens, cohorts and lookups,
  and restored schedule defaults. They check required cohorts and integer
  settings before saving. World builder shows validation results on Review.
- World builder refuses to remove a cohort or user cohort that an enabled
  activity still uses, and names the activity, instead of saving a world in
  which that activity silently produces no events.
- Coverage and Explorer show the default `main` index for formats that omit it.
- The UCC build retains the pure Python `typing_extensions` dependency.

#### Security

- **`GET /synthgen/setup/sample` read any file on the host.** Its `app` and
  `file` parameters went straight into a path, and the route needs only a
  login, so `../` or an absolute path returned up to 256 KB of any file
  splunkd could read (`splunk.secret` among them). Both are now checked, and
  the path must resolve inside `<app>/samples`. `split_preview` and the world
  builder's host, user and lookup files get the same check.
- **HEC redirects no longer carry the token.** urllib followed a redirect and
  sent the `Authorization` header with it. The client now refuses redirects
  and logs where the receiver tried to send it.
- **No tracebacks in setup replies.** A failing setup request logs its
  traceback to splunkd.log and answers with one line.
- **A plain-http HEC receiver logs a warning** at the start of each run.
- **Bounds on sizes.** `| synthgen` takes `scale` above 0 and up to 100 and
  `count` up to 10,000; generating an inventory takes 1 to 100,000 hosts or
  people.

## 1.1.2 (2026-12-12)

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
