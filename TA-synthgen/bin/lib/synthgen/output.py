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
"""envelope() packs a rendered event with its metadata; StreamOutput writes those events to stdout as modular-input stream XML, opening and closing the stream.

Authored by Claude.
"""

import io
import re
import sys
from xml.sax.saxutils import escape, quoteattr

OUT_STREAM = "stream"
OUT_HEC = "hec"
OUT_MODES = (OUT_STREAM, OUT_HEC)


def envelope(event, when, host, source, sourcetype, index):
    return {
        "time": round(when.timestamp(), 3),
        "host": host,
        "source": source,
        "sourcetype": sourcetype,
        "index": index,
        "event": event,
    }


_ILLEGAL_XML = re.compile("[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _text(value):
    return escape(_ILLEGAL_XML.sub("", str(value)))


class StreamOutput:
    def __init__(self, stanza, stream=None, log=None):
        self.stanza = stanza
        self.log = log or (lambda *a: None)
        self._out = stream or io.TextIOWrapper(
            sys.stdout.buffer, encoding="utf-8", errors="replace", newline="\n"
        )
        self._opened = False
        self.sent = 0
        self.failed = 0

    def health(self):
        return {"text": "stdout", "code": 0}

    def send(self, envelopes):
        if not self._opened:
            self._out.write("<stream>\n")
            self._opened = True
        for env in envelopes:
            self._out.write(self._event_xml(env))
            self.sent += 1
        self._out.flush()

    def _event_xml(self, env):
        parts = [
            f"  <event stanza={quoteattr(self.stanza)}>\n",
            "    <data>{}</data>\n".format(_text(env["event"])),
            "    <time>{:.3f}</time>\n".format(env["time"]),
        ]
        for tag in ("index", "host", "source", "sourcetype"):
            value = env.get(tag)
            if value:
                parts.append(f"    <{tag}>{_text(value)}</{tag}>\n")
        parts.append("  </event>\n")
        return "".join(parts)

    def close(self):
        if self._opened:
            self._out.write("</stream>\n")
        self._out.flush()
