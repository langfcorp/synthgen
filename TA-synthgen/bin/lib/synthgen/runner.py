#
# Copyright 2026 Tom Langford
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""Runner runs the modular input's single pass: resolve the output, replay from checkpoint state day by day under event and time budgets (the live window first, then the history any added activity still owes), then save progress.

Authored by Claude.
"""

import datetime
import hashlib
import json
import os
import re
import socket
import ssl
import time
import urllib.parse

from . import conf as C
from .credentials import AccountError, resolve_account
from .generator import Generator
from .hec import HEC
from .log import log
from .output import OUT_MODES, OUT_STREAM, StreamOutput
from .world import list_worlds

_SAFE_RE = re.compile(r"[^A-Za-z0-9_.-]")

#: The checkpoint file's layout. Version 2 records which activities it
#: covers and a hash of seed, scale and world separately, so an activity
#: added later backfills its own window alone instead of restarting
#: everyone's. Version 1 was one hash over all of it.
STATE_VERSION = 2


def _safe(name):
    return _SAFE_RE.sub("_", name)


_TRUE = ("1", "true", "yes", "t", "on")
_FALSE = ("0", "false", "no", "f", "off")


def _bool(value):
    text = ("" if value is None else str(value)).strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    return None


def _truthy(value, default=False):
    parsed = _bool(value)
    return default if parsed is None else parsed


def _float(value, default):
    return float(value) if value not in (None, "") else default


def _int(value, default):
    return int(value) if value not in (None, "") else default


def _apps_root():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.normpath(os.path.join(here, "..", "..", "..", ".."))
    if os.path.isdir(root):
        return root
    return os.path.join(os.environ.get("SPLUNK_HOME", ""), "etc", "apps")


HEC_KEYS = ("hec_url", "hec_token", "hec_verify_tls", "hec_ca_file")


def hec_config_error(params):
    missing = [
        k for k in ("hec_url", "hec_token", "hec_verify_tls") if not (params.get(k) or "").strip()
    ]
    if missing:
        return (
            "output = hec requires the receiver spelled out on the "
            "stanza: {} not set. Nothing is resolved for you in this "
            "mode; for the local instance, use output = stream instead.".format(", ".join(missing))
        )

    url = (params.get("hec_url") or "").strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return (
            f"hec_url {url!r} is not an absolute http(s) URL -- it wants the "
            "receiver's base, e.g. https://hec.example.net:8088"
        )
    if parsed.path.strip("/"):
        return (
            f"hec_url {url!r} must be the base URL only: /services/collector/"
            "event is appended to it"
        )

    verify = _bool(params.get("hec_verify_tls"))
    if verify is None:
        return "hec_verify_tls must be 1 or 0, not %r" % (params.get("hec_verify_tls") or "")
    if verify and parsed.scheme == "http":
        return (
            "hec_verify_tls = 1 against an http:// hec_url -- a plaintext "
            "connection has no certificate to verify"
        )

    ca_file = (params.get("hec_ca_file") or "").strip()
    if verify and not ca_file:
        return (
            "hec_verify_tls = 1 requires hec_ca_file: the CA bundle the "
            "receiver's certificate is checked against. Name the system "
            "bundle explicitly if that is what issued it."
        )
    if ca_file and not (os.path.isfile(ca_file) and os.access(ca_file, os.R_OK)):
        return f"hec_ca_file {ca_file!r} does not exist or is not readable"
    return None


# How much one run may send before it stops and leaves the rest of the window
# to the next interval: `max_events_per_run` events or `max_seconds_per_run`
# seconds, whichever comes first. Both are arguments on the input, so what
# paces a backfill is the input's own conf and never a number in this file;
# 0 on either lifts that limit. The defaults are large on purpose -- a week of
# a 470k-events-a-day world finishes in a few runs -- and a cap is still worth
# keeping on a very large backfill: the checkpoint is written when a run
# finishes, so a run that dies part-way re-emits from the previous one.
DEFAULT_MAX_EVENTS_PER_RUN = 1000000
DEFAULT_MAX_SECONDS_PER_RUN = 3600


class Runner:
    def __init__(self, stanza_name, params, checkpoint_dir, input_name=None, session_key=None):
        self.stanza_name = stanza_name
        self.safe_stanza = _safe(stanza_name)
        self.checkpoint_dir = checkpoint_dir
        self.input_name = input_name or ("synthgen://" + stanza_name)
        self.params = dict(params)

        self.world_id = (params.get("world") or "").strip()
        self.seed = (params.get("seed") or "").strip() or stanza_name
        self._legacy_seed = False
        self.scale = _float(params.get("scale"), 1.0)
        self.backfill_days = _int(params.get("backfill_days"), 7)
        self.backfill_max_eps = _int(params.get("backfill_max_eps"), 2000)
        self.max_events_per_run = _int(params.get("max_events_per_run"), DEFAULT_MAX_EVENTS_PER_RUN)
        self.max_seconds_per_run = _int(
            params.get("max_seconds_per_run"), DEFAULT_MAX_SECONDS_PER_RUN
        )
        self.output = (params.get("output") or OUT_STREAM).strip().lower()
        self.account = (params.get("account") or "").strip()
        self.session_key = session_key
        self.hec_url = ""
        self.hec_token = ""
        self.hec_verify_tls = True
        self.hec_ca_file = None
        self.index_override = (params.get("index_override") or "").strip() or None
        apps_raw = (params.get("apps") or "").strip()
        self.apps = [a.strip() for a in apps_raw.split(",") if a.strip()] or None
        self.reset_state = _truthy(params.get("reset_state"), False)

        self.gen = None
        self.out = None

        self._eps_window_start = None
        self._eps_window_count = 0

    def run_once(self):
        try:
            self._emit_window()
            return 0
        except Exception as exc:
            log("ERROR", f"{type(exc).__name__}: {exc}")
            return 1
        finally:
            if self.out is not None:
                try:
                    self.out.close()
                except Exception as exc:
                    log("WARN", f"closing the output: {exc}")

    def ensure_config(self):
        if self.gen is not None:
            return
        if not self.world_id:
            raise ValueError(
                f"no `world` set on {self.stanza_name} -- every input runs exactly one named "
                "world; see --list-worlds for what is installed"
            )
        apps_root = _apps_root()
        gen = Generator(
            apps_root,
            scale=self.scale,
            seed=self.seed,
            apps=self.apps,
            world=self.world_id,
        )
        gen.load()
        cohorts = ", ".join(f"{n} {len(m)}" for n, m in sorted(gen.world.user_cohorts.items()))
        log(
            "DEBUG",
            f"world {gen.world.id}: {len(gen.world.hosts)} hosts, "
            f"{len(gen.world.users)} users ({cohorts or 'no user cohorts'}), "
            f"{len(gen.catalogue)} sources",
        )
        self.gen = gen

    def ensure_output(self):
        if self.out is not None:
            return

        if self.output not in OUT_MODES:
            raise ValueError(
                "unknown output {!r} on {} -- output is {}".format(
                    self.output,
                    self.stanza_name,
                    " or ".join(repr(m) for m in OUT_MODES),
                )
            )

        if self.output == OUT_STREAM:
            stray = [k for k in HEC_KEYS if (self.params.get(k) or "").strip()]
            if self.account:
                stray.append("account")
            if stray:
                log(
                    "WARN",
                    "{}: output = stream, so {} on this stanza {} "
                    "ignored -- set output = hec to send to a receiver".format(
                        self.stanza_name,
                        ", ".join(stray),
                        "is" if len(stray) == 1 else "are",
                    ),
                )
            self.out = StreamOutput(self.input_name, log=log)
            log("DEBUG", f"streaming XML to splunkd as {self.input_name}")
            return

        try:
            resolved = resolve_account(self.session_key, self.account)
        except AccountError as exc:
            raise ValueError(f"{self.stanza_name}: {exc}") from exc

        problem = hec_config_error(resolved)
        if problem:
            raise ValueError(f"{self.stanza_name}: HEC receiver {self.account!r}: {problem}")

        self.hec_url = resolved["hec_url"].rstrip("/")
        self.hec_token = resolved["hec_token"]
        self.hec_verify_tls = _truthy(resolved["hec_verify_tls"], True)
        self.hec_ca_file = resolved["hec_ca_file"] or None
        if urllib.parse.urlparse(self.hec_url).scheme == "http":
            log(
                "WARN",
                f"{self.stanza_name}: HEC receiver {self.account!r} is plain http "
                f"({self.hec_url}), so its token and every event cross the "
                "network unencrypted -- use https unless the link is trusted",
            )

        out = HEC(
            self.hec_url,
            self.hec_token,
            verify=self.hec_verify_tls,
            cafile=self.hec_ca_file,
            log=log,
        )
        out.health()
        log(
            "DEBUG",
            "HEC ready at {} (TLS verification {})".format(
                self.hec_url, "on" if self.hec_verify_tls else "off"
            ),
        )
        self.out = out

    def _fingerprint(self, identities=None):
        """The version 1 fingerprint: seed, scale, world and every activity
        identity in one hash. Still written into every checkpoint so that an
        engine downgrade resumes from it; `identities` lets the migration
        below try the lists an older checkpoint might have covered."""
        if identities is None:
            identities = [s.identity for s in self.gen.catalogue]
        ids = sorted(identities)
        key = "\x1f".join([str(self.seed), str(self.scale), str(self.world_id), *ids]).encode(
            "utf-8"
        )
        return hashlib.blake2b(key, digest_size=16).hexdigest()

    def _base(self):
        """What every activity's draws depend on: seed, scale and world. A
        change to any of these restarts the whole window, as it always has;
        a change to the activity list no longer does."""
        key = "\x1f".join([str(self.seed), str(self.scale), str(self.world_id)]).encode("utf-8")
        return hashlib.blake2b(key, digest_size=16).hexdigest()

    def _state_path(self):
        # '~' can't occur in an old sanitized filename. Preserve existing
        # paths for ordinary names and keep space for the temporary suffix.
        name = self.safe_stanza
        if name != self.stanza_name or len(name) > 200:
            digest = hashlib.blake2b(self.stanza_name.encode(), digest_size=16).hexdigest()
            name = f"{name[:160]}~{digest}"
        return os.path.join(self.checkpoint_dir, f"state-{name}.json")

    def _read_state(self, path):
        if self.reset_state:
            log(
                "WARN",
                f"reset_state was set for {self.stanza_name} -- state discarded; "
                "set the reset_state param back to 0",
            )
            self.reset_state = False
            return None
        legacy = os.path.join(self.checkpoint_dir, f"state-{self.safe_stanza}.json")
        if not os.path.exists(path):
            if path == legacy or not os.path.exists(legacy):
                return None
            path = legacy
        with open(path, encoding="utf-8") as fh:
            state = json.load(fh)
        owner = state.get("stanza")
        if owner is not None and owner != self.stanza_name:
            return None
        keep_seed = (
            self.safe_stanza != self.stanza_name
            and not (self.params.get("seed") or "").strip()
            and (owner is None or state.get("legacy_seed", False))
        )
        if (owner is None or keep_seed) and "_" in self.safe_stanza:
            # Old files carried no owner. An ambiguous cursor could skip
            # history in either input. A later name collision also ends
            # compatibility with the old shared default seed.
            inputs = C.load_merged(_apps_root(), "inputs")
            names = (
                key.removeprefix("synthgen://") for key in inputs if key.startswith("synthgen://")
            )
            if any(
                other != self.stanza_name and _safe(other) == self.safe_stanza for other in names
            ):
                log("WARN", f"ambiguous legacy checkpoint for {self.stanza_name}, restarting")
                return None
        if path != self._state_path():
            os.replace(path, self._state_path())
        # Keep the old deterministic draws across an unambiguous migration.
        if keep_seed:
            self.seed = self.safe_stanza
            self._legacy_seed = True
        return state

    @staticmethod
    def _iso(naive):
        """A naive local time as the checkpoint stores it: zoned, and to the
        microsecond. Whole seconds re-sent the events of the second a run
        stopped in on every run."""
        return naive.astimezone().isoformat(timespec="microseconds")

    @staticmethod
    def _parse(text):
        return datetime.datetime.fromisoformat(text).replace(tzinfo=None)

    def _write_state(self, path, emitted_through_naive, jobs):
        state = {
            "version": STATE_VERSION,
            "stanza": self.stanza_name,
            "legacy_seed": self._legacy_seed,
            # The version 1 hash of the current activity list, so that an
            # engine that only knows version 1 resumes from this file.
            "fingerprint": self._fingerprint(),
            "base": self._base(),
            "activities": sorted(s.identity for s in self.gen.catalogue),
            "emitted_through": self._iso(emitted_through_naive),
            "backfill": [
                {
                    "activities": sorted(job["activities"]),
                    "through": self._iso(job["through"]),
                    "end": self._iso(job["end"]),
                }
                for job in jobs
            ],
            "updated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        os.replace(tmp, path)

    def _v1_candidates(self):
        """The activity lists a version 1 checkpoint might have covered, most
        likely first: no change; everything but the derived activities (an
        engine upgrade shipped with the stanzas that need it); everything
        but one app's activities (a new pack shipped with the upgrade); and
        both. Each is (label, identities)."""
        catalogue = self.gen.catalogue
        everything = [s.identity for s in catalogue]
        out = [("the same activities", everything)]
        not_derived = [s.identity for s in catalogue if s.behaviour != "derived"]
        if len(not_derived) < len(everything):
            out.append(("the activities that are not derived", not_derived))
        for app in sorted({s.app for s in catalogue if s.app}):
            without = [s.identity for s in catalogue if s.app != app]
            if len(without) < len(everything):
                out.append((f"the activities outside {app}", without))
                also = [s.identity for s in catalogue if s.app != app and s.behaviour != "derived"]
                if len(also) < len(without):
                    out.append((f"the activities outside {app} that are not derived", also))
        return out

    def _resume_from(self, state, now_naive):
        """(live_start, jobs): where the live window resumes from, and the
        backfill jobs still to work. Each job is {activities, through, end}
        with naive datetimes: the activities' history from `through` up to
        `end`, the live cursor at the moment they were added."""
        full_restart = now_naive - datetime.timedelta(days=self.backfill_days)
        if state is None:
            return full_restart, []

        ids = [s.identity for s in self.gen.catalogue]
        if state.get("version") == STATE_VERSION:
            if state.get("base") != self._base():
                log(
                    "WARN",
                    f"seed, scale or world changed for {self.stanza_name} -- "
                    f"resetting emitted_through to {self.backfill_days} days back",
                )
                return full_restart, []
            live_start = self._parse(state["emitted_through"])
            covered = set(state.get("activities", []))
            jobs = []
            for raw in state.get("backfill", []):
                activities = [i for i in raw.get("activities", []) if i in ids]
                if activities:
                    jobs.append(
                        {
                            "activities": activities,
                            "through": self._parse(raw["through"]),
                            "end": self._parse(raw["end"]),
                        }
                    )
            new = [i for i in ids if i not in covered]
            return live_start, jobs + self._jobs_for(new, now_naive, live_start)

        # A version 1 checkpoint: one hash over seed, scale, world and the
        # activity list. It can only be read by guessing the list it covered.
        old = state.get("fingerprint")
        emitted_through = state.get("emitted_through")
        if old and emitted_through:
            live_start = self._parse(emitted_through)
            for label, identities in self._v1_candidates():
                if self._fingerprint(identities) != old:
                    continue
                new = [i for i in ids if i not in set(identities)]
                if new:
                    log(
                        "INFO",
                        f"{self.stanza_name}: version 1 checkpoint covered {label}; "
                        f"{len(new)} added activit{'y' if len(new) == 1 else 'ies'} "
                        "will backfill alone",
                    )
                return live_start, self._jobs_for(new, now_naive, live_start)
        log(
            "WARN",
            f"fingerprint changed for {self.stanza_name} "
            f"(was {old}, now {self._fingerprint()}) -- "
            f"resetting emitted_through to {self.backfill_days} days back",
        )
        return full_restart, []

    def _jobs_for(self, new, now_naive, live_start):
        """One backfill job for activities that were just added: their own
        `backfill_days` of history, up to where the live window resumes."""
        if not new:
            return []
        start = now_naive - datetime.timedelta(days=self.backfill_days)
        if start >= live_start:
            return []
        log(
            "INFO",
            "{}: backfilling {} alone, {}".format(
                self.stanza_name, ", ".join(sorted(new)), self._fmt_range(start, live_start)
            ),
        )
        return [{"activities": list(new), "through": start, "end": live_start}]

    @staticmethod
    def _fmt_range(a, b):
        if a.date() == b.date():
            return "{}T{}..{}".format(
                a.date().isoformat(),
                a.strftime("%H:%M"),
                b.strftime("%H:%M"),
            )
        return "{}..{}".format(a.strftime("%Y-%m-%dT%H:%M"), b.strftime("%Y-%m-%dT%H:%M"))

    def _apply_override(self, envs):
        if self.index_override:
            for env in envs:
                env["index"] = self.index_override
        return envs

    def _send(self, envelopes):
        """Share each second's allowance across flushes and backfill jobs."""
        start = 0
        while start < len(envelopes):
            now = time.monotonic()
            if self._eps_window_start is None or now - self._eps_window_start >= 1:
                self._eps_window_start = now
                self._eps_window_count = 0
            available = self.backfill_max_eps - self._eps_window_count
            if available <= 0:
                time.sleep(1 - (now - self._eps_window_start))
                self._eps_window_start = None
                continue
            end = min(start + available, start + 500, len(envelopes))
            self.out.send(envelopes[start:end])
            self._eps_window_count += end - start
            start = end

    def _emit_range(self, budget, start_naive, end_naive, only=None):
        """Emit every event in [start, end) -- of the activities in `only`,
        or all of them -- until the run's budget is spent. Returns (sent,
        last_when, budget_hit), budget_hit naming the limit reached or None.
        A budget that runs out mid-second finishes that second first, so the
        cursor it leaves never splits a second: the next run resumes strictly
        after everything already sent."""
        sent = 0
        last_when = None
        budget_hit = None
        buf = []
        day = start_naive.date()
        end_date = end_naive.date()
        while day <= end_date and not budget_hit:
            for planned in self.gen.plan_day(day, only=only):
                if planned.when < start_naive:
                    continue
                if planned.when >= end_naive:
                    break
                if planned.when != last_when:
                    # The budget is checked between instants, never inside one:
                    # every event planned at one time goes out in the same run,
                    # so the checkpoint can name the first instant not yet sent.
                    budget_hit = budget.spent()
                    if budget_hit:
                        break
                envs = self.gen.render(planned)
                self._apply_override(envs)
                buf.extend(envs)
                sent += len(envs)
                budget.sent += len(envs)
                last_when = planned.when
                if len(buf) >= min(500, self.backfill_max_eps):
                    self._send(buf)
                    buf = []
            day += datetime.timedelta(days=1)
        if buf:
            self._send(buf)
        return sent, last_when, budget_hit

    def _emit_window(self):
        if self.backfill_max_eps <= 0:
            raise ValueError("backfill_max_eps must be > 0")
        path = self._state_path()
        state = self._read_state(path)
        self.ensure_config()
        self.ensure_output()
        now = datetime.datetime.now().astimezone()
        now_naive = now.replace(tzinfo=None)

        live_start, jobs = self._resume_from(state, now_naive)

        budget = _Budget(self.max_events_per_run, self.max_seconds_per_run)

        # The live window first, for every activity; then whatever history
        # added activities still owe, with what is left of the budget.
        sent, last_when, budget_hit = self._emit_range(budget, live_start, now_naive)
        if budget_hit:
            emitted_through = last_when if last_when is not None else live_start
            # The cursor sits on the last second sent, which the next run
            # skips: everything at that second went out with this one.
            resume = last_when + datetime.timedelta(microseconds=1) if last_when else live_start
            remaining = now_naive - emitted_through
            log(
                "INFO",
                f"{self.stanza_name}: hit the per-run budget ({budget_hit}) after {sent} "
                f"events, emitted through {emitted_through.isoformat(timespec='seconds')} -- "
                f"{remaining} of window remains for the next interval; raise that argument "
                "on the input, or set it to 0, to finish in fewer runs",
            )
            emitted_through = resume
        else:
            emitted_through = now_naive
            if sent:
                log("INFO", f"{sent} events for {self._fmt_range(live_start, now_naive)}")

        remaining_jobs = []
        for job in jobs:
            if budget.spent():
                remaining_jobs.append(job)
                continue
            job_sent, job_last, job_hit = self._emit_range(
                budget, job["through"], job["end"], only=set(job["activities"])
            )
            names = ", ".join(sorted(job["activities"]))
            if job_hit:
                through = job_last if job_last is not None else job["through"]
                if job_last is not None:
                    job["through"] = job_last + datetime.timedelta(microseconds=1)
                remaining_jobs.append(job)
                log(
                    "INFO",
                    f"{self.stanza_name}: backfill of {names} hit the per-run budget "
                    f"({job_hit}) after "
                    f"{job_sent} events, through {through.isoformat(timespec='seconds')} -- "
                    "resumes on the next interval",
                )
            else:
                log(
                    "INFO",
                    f"{self.stanza_name}: backfill of {names} done, {job_sent} events for "
                    f"{self._fmt_range(job['through'], job['end'])}",
                )

        self.gen.renderer.report_unmatched()
        self._write_state(path, emitted_through, remaining_jobs)


class _Budget:
    """The per-run limits, shared by the live window and the backfill jobs."""

    __slots__ = ("deadline", "max_events", "max_seconds", "sent")

    def __init__(self, max_events, max_seconds):
        self.max_events = max_events
        self.max_seconds = max_seconds
        self.deadline = time.time() + max_seconds if max_seconds else None
        self.sent = 0

    def spent(self):
        """The limit reached, named as the input argument that set it, or
        None. A limit of 0 never binds."""
        if self.max_events and self.sent >= self.max_events:
            return f"max_events_per_run = {self.max_events}"
        if self.deadline is not None and time.time() >= self.deadline:
            return f"max_seconds_per_run = {self.max_seconds}"
        return None


def validate(params, session_key=None):

    scale = _float(params.get("scale"), 1.0)
    if scale <= 0:
        return "scale must be > 0"

    interval = (params.get("interval") or "").strip()
    if interval:
        try:
            interval_ok = float(interval) > 0
        except ValueError:
            interval_ok = False
        if not interval_ok:
            return "interval must be a positive number"

    backfill_days = _int(params.get("backfill_days"), 7)
    if backfill_days < 0:
        return "backfill_days must be >= 0"

    backfill_max_eps = _int(params.get("backfill_max_eps"), 2000)
    if backfill_max_eps <= 0:
        return "backfill_max_eps must be > 0"

    for key, unit in (("max_events_per_run", "events"), ("max_seconds_per_run", "seconds")):
        raw = (params.get(key) or "").strip()
        if not raw:
            continue
        try:
            value = int(raw)
        except ValueError:
            return f"{key} must be a whole number of {unit}, or 0 for no limit -- not {raw!r}"
        if value < 0:
            return f"{key} must be >= 0 (0 means no limit)"

    world_id = (params.get("world") or "").strip()
    if not world_id:
        return "world must not be empty"

    apps_raw = (params.get("apps") or "").strip()
    apps = [a.strip() for a in apps_raw.split(",") if a.strip()] or None
    apps_root = _apps_root()
    try:
        world_conf, _, _ = C.load_synthgen(apps_root, apps)
        ids = [w[0] for w in list_worlds(world_conf)]
    except Exception as exc:
        return f"could not read world configuration: {exc}"
    if world_id not in ids:
        return "unknown world {!r} (configured: {})".format(world_id, ", ".join(ids))

    output = (params.get("output") or OUT_STREAM).strip().lower()
    if output not in OUT_MODES:
        return "output must be {} -- {!r} is neither".format(
            " or ".join(repr(m) for m in OUT_MODES),
            output,
        )

    if output == OUT_STREAM:
        return None

    try:
        params = resolve_account(session_key, params.get("account"))
    except AccountError as exc:
        return str(exc)

    problem = hec_config_error(params)
    if problem:
        return problem

    if _bool(params.get("hec_verify_tls")):
        hec_url = (params.get("hec_url") or "").strip()
        hec_ca_file = (params.get("hec_ca_file") or "").strip()
        parsed = urllib.parse.urlparse(hec_url)
        host = parsed.hostname
        port = parsed.port or 443
        ctx = ssl.create_default_context(cafile=hec_ca_file or None)
        try:
            with socket.create_connection((host, port), timeout=5) as sock:
                with ctx.wrap_socket(sock, server_hostname=host):
                    pass
        except ssl.SSLCertVerificationError as exc:
            return str(exc)
        except Exception as exc:
            return f"TLS handshake against {hec_url} failed: {exc}"

    return None
