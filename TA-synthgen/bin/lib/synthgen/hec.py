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
"""A standard-library HTTP Event Collector client: gzips events, POSTs them in batches with retry and backoff, tracks sent and failed counts, and probes receiver health.

Authored by Claude.
"""

import gzip
import io
import json
import ssl
import time
import urllib.error
import urllib.request


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect. urllib would otherwise follow one and carry the
    Authorization header (the HEC token) to wherever it points, another host
    or a plain-http URL included. A redirect surfaces as an HTTPError."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class HEC:
    def __init__(self, url, token, verify=True, batch=500, timeout=30, log=None, cafile=None):
        self.url = url.rstrip("/") + "/services/collector/event"
        self.health_url = url.rstrip("/") + "/services/collector/health"
        self.token = token
        self.batch = batch
        self.timeout = timeout
        self.log = log or (lambda *a: None)
        self._ctx = ssl.create_default_context(cafile=cafile)
        if not verify:
            self._ctx.check_hostname = False
            self._ctx.verify_mode = ssl.CERT_NONE
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=self._ctx), _NoRedirect()
        )
        self.sent = 0
        self.failed = 0

    def close(self):
        pass

    def health(self):
        req = urllib.request.Request(
            self.health_url, headers={"Authorization": "Splunk " + self.token}
        )
        with self._opener.open(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def send(self, envelopes):
        pending = list(envelopes)
        while pending:
            chunk, pending = pending[: self.batch], pending[self.batch :]
            body = "".join(json.dumps(e, separators=(",", ":")) + "\n" for e in chunk).encode(
                "utf-8"
            )
            self._post(body, len(chunk))

    def _post(self, body, count):
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=6) as gz:
            gz.write(body)
        payload = buf.getvalue()

        for attempt in range(5):
            req = urllib.request.Request(
                self.url,
                data=payload,
                headers={
                    "Authorization": "Splunk " + self.token,
                    "Content-Type": "application/json",
                    "Content-Encoding": "gzip",
                },
            )
            try:
                with self._opener.open(req, timeout=self.timeout) as resp:
                    resp.read()
                self.sent += count
                return
            except (urllib.error.HTTPError, urllib.error.URLError, OSError) as exc:
                status = getattr(exc, "code", None)
                if status is not None and 300 <= status < 400:
                    self.failed += count
                    self.log(
                        f"HEC answered {status} with a redirect to "
                        f"{exc.headers.get('Location', '?')}; not followed, so the "
                        "token stays with this receiver. Point hec_url at the "
                        "final address."
                    )
                    return
                if status == 400:
                    detail = ""
                    try:
                        detail = exc.read().decode("utf-8", "replace")[:400]
                    except Exception:
                        pass
                    self.failed += count
                    raise RuntimeError(f"HEC rejected {count} events: {detail}") from exc
                if attempt == 4:
                    self.failed += count
                    raise RuntimeError(f"HEC gave up on {count} events: {exc}") from exc
                wait = min(30, 2**attempt)
                self.log(f"HEC post failed ({exc}), retry in {wait}s")
                time.sleep(wait)
