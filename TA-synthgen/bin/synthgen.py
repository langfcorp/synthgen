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
"""synthgen -- the modular input entry point.

The filename must equal the scheme name (`synthgen`) or splunkd registers
the spec and never actually runs anything.
"""

import os
import sys

_BIN = os.path.dirname(os.path.abspath(__file__))
# The engine lives under bin/lib, UCC vendors solnlib under the app's lib.
sys.path[:0] = [os.path.join(_BIN, "lib"), os.path.join(os.path.dirname(_BIN), "lib")]

from synthgen.modinput import main  # noqa: E402


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
