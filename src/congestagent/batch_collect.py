import random
import subprocess
import sys
from pathlib import Path

from collect_run import collect

PROJECT_ROOT = Path(__file__).resolve().parents[2]

random.seed(42)
N_PER_CLASS = int(sys.argv[1]) if len(sys.argv) > 1 else 12

jobs = []
for i in range(1, N_PER_CLASS + 1):
    jobs.append(('normal', i, dict(bw=10, offered=round(random.uniform(0.6, 1.4), 2),
                                    path='A', loss=0)))
for i in range(1, N_PER_CLASS + 1):
    jobs.append(('congestion', i, dict(bw=round(random.uniform(1.5, 3.0), 2),
                                        offered=round(random.uniform(6, 10), 2),
                                        path='A', loss=0)))
for i in range(1, N_PER_CLASS + 1):
    jobs.append(('degradation', i, dict(bw=10, offered=round(random.uniform(0.6, 1.4), 2),
                                         path='A', loss=round(random.uniform(2, 8), 1)))
                 )

random.shuffle(jobs)

for idx, (scenario, run_id, params) in enumerate(jobs):
    print(f"\n=== [{idx+1}/{len(jobs)}] {scenario} run_{run_id:03d} params={params} ===", flush=True)
    collect(scenario, run_id, bw=params['bw'], offered_mbit=params['offered'],
            path=params['path'], loss_pct=params['loss'], duration=15)
    subprocess.run(['mn', '-c'], capture_output=True, check=True)

print("\nALL DONE", flush=True)
