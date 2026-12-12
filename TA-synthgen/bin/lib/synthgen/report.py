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
"""Samples a planned day to estimate each source's event fan-out and average size, then projects per-source, per-hour and total daily volume.

Authored by Claude.
"""


def measure_sources(gen, plan):
    passes = {}
    for planned in plan:
        passes[planned.source] = passes.get(planned.source, 0) + 1

    fanout = {}
    avg_bytes = {}
    for source in passes:
        sample = [p for p in plan if p.source == source][:5]
        rendered = [e for p in sample for e in gen.render(p)]
        if not rendered:
            fanout[source], avg_bytes[source] = 1.0, 0.0
            continue
        fanout[source] = len(rendered) / float(len(sample))
        avg_bytes[source] = sum(len(e["event"]) for e in rendered) / len(rendered)
    return fanout, avg_bytes


def compute_volume_report(gen, day):
    plan = gen.plan_day(day)
    passes = {}
    for planned in plan:
        passes[planned.source] = passes.get(planned.source, 0) + 1

    fanout, avg_bytes = measure_sources(gen, plan)

    per_source = {}
    total_bytes = 0
    for source, n in passes.items():
        count = round(n * fanout[source])
        size = int(avg_bytes[source] * count)
        per_source[source] = (count, size)
        total_bytes += size

    per_hour = {}
    for planned in plan:
        n = fanout[planned.source]
        per_hour[planned.when.hour] = per_hour.get(planned.when.hour, 0) + n
    total_events = sum(count for count, _size in per_source.values())

    return {
        "per_source": per_source,
        "total_events": total_events,
        "total_bytes": total_bytes,
        "per_hour": per_hour,
    }
