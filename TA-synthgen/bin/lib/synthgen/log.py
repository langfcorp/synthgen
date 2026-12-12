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
"""Minimal stderr logger shared by the package: log() writes a level-prefixed, timestamped, single-line message; set_writer() swaps the sink; level defaults to INFO.

Authored by Claude.
"""

import datetime
import sys

_LEVELS = ("DEBUG", "INFO", "WARN", "ERROR", "FATAL")
_writer = None


def _default_writer(level, message):
    sys.stderr.write(
        "{} {} {}\n".format(level, datetime.datetime.now().strftime("%H:%M:%S"), message)
    )
    sys.stderr.flush()


def set_writer(fn):
    global _writer
    _writer = fn


def log(*args):
    if args and args[0] in _LEVELS:
        level, rest = args[0], args[1:]
    else:
        level, rest = "INFO", args
    message = " ".join(str(a) for a in rest).replace("\n", " ")
    (_writer or _default_writer)(level, message)
