[synthgen://<name>]
account = Which configured HEC receiver to post to. Required when Output is `hec`, ignored otherwise.
apps = Comma-separated app names to read conf from. Blank means every app under the apps directory.
backfill_days = How many days of history to fill in on the first run.  Default: 7
backfill_max_eps = Rate limit applied while catching up on history.  Default: 2000
index_override = Force every event's index to this value regardless of what the activity's format says. Leave blank to let each format decide.
interval = How often to generate, in seconds.  Default: 60
max_events_per_run = How many events one run sends before it stops and the next interval carries on from there -- what paces a backfill across runs. 0 means no limit.  Default: 1000000
max_seconds_per_run = How long one run may spend before it stops and the next interval carries on from there. 0 means no limit.  Default: 3600
output = Where events go. `stream` writes them to this splunkd as modular input XML. `hec` posts them to the receiver named below.  Default: stream
reset_state = Discard saved checkpoint state and start over on the next run. Turn this back off afterwards: while it is on, every run discards the checkpoint and re-emits the backfill window.  Default: 0
scale = Multiplier applied to planned event volume.  Default: 1.0
seed = Deterministic seed for every draw this world makes. The same seed always reproduces the same world and the same events.
world = Which [world:<id>] to run, from the merged synthgen.conf.
