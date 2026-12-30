"""Time the local offensive-language check, one message at a time.

    python ml/benchmark_latency.py

Timed: moderation.local_offensive_score, which cleans the text, builds the TF-IDF features and scores it.
Not timed: loading the model, the database, the network and the other checks.
Input: every post in the OffensEval test split, after 100 warm-up calls, repeated 5 times.
The raw timings go to ml/latency_raw.csv.
"""

import csv
import platform
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend' / 'safechat'))

from moderation import local_offensive_score  # noqa: E402

WARM_UP = 100
RUNS = 5


def main():
    with (ROOT / 'ml' / 'data' / 'offenseval_test.csv').open(encoding='utf-8', newline='') as handle:
        texts = [row['text'] for row in csv.DictReader(handle)]
    if local_offensive_score(texts[0]) is None:
        raise SystemExit('The model file is missing.')
    for text in texts[:WARM_UP]:
        local_offensive_score(text)

    rows = []
    for run in range(1, RUNS + 1):
        for index, text in enumerate(texts):
            start = time.perf_counter_ns()
            local_offensive_score(text)
            rows.append((run, index, (time.perf_counter_ns() - start) / 1e6))

    with (ROOT / 'ml' / 'latency_raw.csv').open('w', encoding='utf-8', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['run', 'message', 'milliseconds'])
        writer.writerows(rows)

    times = [ms for _, _, ms in rows]
    print(f'Machine: {platform.processor() or platform.machine()}, Python {platform.python_version()}, {platform.system()}')
    print(f'Calls: {len(times)} ({len(texts)} messages x {RUNS} runs)')
    for run in range(1, RUNS + 1):
        print(f'Run {run} median: {statistics.median(ms for r, _, ms in rows if r == run):.2f} ms')
    print(f'Median {statistics.median(times):.2f} ms, 95th percentile {statistics.quantiles(times, n=20)[18]:.2f} ms, '
          f'maximum {max(times):.2f} ms')


if __name__ == '__main__':
    main()
