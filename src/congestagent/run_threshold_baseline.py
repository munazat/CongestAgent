"""
Second baseline: a simple fixed-threshold RTT switcher, with NO machine
learning and NO perception classifier involved at all.

Rule: sample RTT on Path A every ~0.8s; if RTT exceeds `threshold_ms` for
`consecutive` samples in a row, kill the Path-A flow and start a new one
on Path B for the remainder of the run (same client-side switch mechanism
as CongestAgent and B1 -- same caveat applies: this is not OpenFlow flow
migration).

Why this baseline matters: B1 (never switches) shows the cost of doing
nothing. This threshold baseline shows the cost/benefit of switching on a
SIMPLE RULE, with no learned model at all. CongestAgent should ideally
beat or match this while ALSO avoiding false switches under degradation
(the thing a naive RTT threshold cannot do, since it can't distinguish
"RTT is high because of a real queue" from "RTT is occasionally high
because of random non-congestive loss/retransmission" -- it just reacts to
the number). That distinction is exactly your research gap, so running
this baseline under BOTH the congestion condition and the degradation
condition is the most informative version of this experiment, not just
the congestion one.

No model file, no joblib dependency -- this script only needs
topo_multipath.py and Mininet/OVS, same as the other live scripts.

Run on the Linux/Mininet machine from the src/congestagent/ directory:
    sudo .venv/bin/python run_threshold_baseline.py
"""
from __future__ import annotations

import re
import subprocess
import time
import json
from pathlib import Path

from topo_multipath import build_net, apply_degradation_loss

ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = ROOT.parents[1]
OUT = PROJECT_ROOT / "results" / "repeat_trials"
OUT.mkdir(parents=True, exist_ok=True)

# Fixed before the live baseline trials. In the non-held-out rows of the
# current run-level split, non-congestion RTT is <=1.37 ms and congestion RTT
# is >=245 ms, so 100 ms lies in the observed training-data gap.
THRESHOLD_MS = 100.0
CONSECUTIVE = 2


def sample_rtt(h1, ip):
    proc = h1.popen(['ping', '-c', '1', '-W', '1', ip],
                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out, _ = proc.communicate(timeout=2)
    m = re.search(rb'time=([\d.]+)', out)
    return float(m.group(1)) if m else None


def run_congestion_trial(duration=15, bw_bad=2.0, offered=8.0,
                          threshold_ms=THRESHOLD_MS, consecutive=CONSECUTIVE, tag=''):
    """Same congestion condition as B1/CongestAgent trials: bw=2Mbit on Path A,
    offered=8Mbit -> guaranteed real congestion. No classifier -- pure RTT
    threshold decides the switch."""
    net, h1, h2 = build_net(bw_a=bw_bad, bw_b=10.0)
    h2.cmd(f'iperf3 -s -1 -p 5401 -D --logfile {OUT}/srvA_threshold{tag}.log')
    h2.cmd(f'iperf3 -s -1 -p 5402 -D --logfile {OUT}/srvB_threshold{tag}.log')
    time.sleep(0.5)

    current_path = 'A'
    proc = h1.popen(['iperf3', '-c', '10.0.1.2', '-p', '5401', '-u',
                      '-b', f'{offered}M', '-t', str(duration), '-i', '1', '-J'],
                     stdout=open(OUT / f'threshold{tag}_iperf.json', 'w'), stderr=subprocess.STDOUT)

    t0 = time.time()
    over_streak = 0
    switch_time = None
    log = []
    while time.time() - t0 < duration:
        ip_now = '10.0.1.2' if current_path == 'A' else '10.0.2.2'
        rtt = sample_rtt(h1, ip_now)
        log.append({'t': round(time.time() - t0, 2), 'path': current_path, 'rtt_ms': rtt})

        if current_path == 'A':
            if rtt is not None and rtt > threshold_ms:
                over_streak += 1
            else:
                over_streak = 0
            if over_streak >= consecutive:
                switch_time = round(time.time() - t0, 2)
                proc.kill()
                remaining = max(1, int(duration - (time.time() - t0)))
                current_path = 'B'
                proc = h1.popen(['iperf3', '-c', '10.0.2.2', '-p', '5402', '-u',
                                  '-b', f'{offered}M', '-t', str(remaining), '-i', '1', '-J'],
                                 stdout=open(OUT / f'threshold{tag}_iperfB.json', 'w'),
                                 stderr=subprocess.STDOUT)
                over_streak = 0
        time.sleep(0.8)

    try:
        proc.wait(timeout=5)
    except Exception:
        proc.kill()

    (OUT / f'threshold{tag}_log.json').write_text(json.dumps(log, indent=2))
    net.stop()

    valid_rtts = [r['rtt_ms'] for r in log if r['rtt_ms'] is not None]
    avg_rtt = sum(valid_rtts) / len(valid_rtts) if valid_rtts else None
    return {'mode': 'threshold', 'switch_time_s': switch_time,
            'avg_rtt_ms': round(avg_rtt, 2) if avg_rtt is not None else None,
            'n_samples': len(log), 'final_path': current_path}


def run_degradation_trial(duration=15, offered=1.0, loss_pct=6.0,
                           threshold_ms=THRESHOLD_MS, consecutive=CONSECUTIVE, tag=''):
    """Same non-congestive degradation condition as the false-reroute check.
    This is the IMPORTANT run for this baseline: does a naive RTT threshold
    false-switch under random packet loss, where CongestAgent (the 3-class
    model) does not?"""
    net, h1, h2 = build_net(bw_a=10.0, bw_b=10.0)
    apply_degradation_loss(h2, 'h2-ethA', loss_pct)
    h2.cmd(f'iperf3 -s -1 -p 5401 -D --logfile {OUT}/srvA_deg_threshold{tag}.log')
    time.sleep(0.5)

    proc = h1.popen(['iperf3', '-c', '10.0.1.2', '-p', '5401', '-u',
                      '-b', f'{offered}M', '-t', str(duration), '-i', '1', '-J'],
                     stdout=open(OUT / f'degtest_threshold{tag}_iperf.json', 'w'), stderr=subprocess.STDOUT)

    t0 = time.time()
    over_streak = 0
    switched = False
    switch_time = None
    log = []
    while time.time() - t0 < duration:
        rtt = sample_rtt(h1, '10.0.1.2')
        log.append({'t': round(time.time() - t0, 2), 'rtt_ms': rtt})
        if rtt is not None and rtt > threshold_ms:
            over_streak += 1
        else:
            over_streak = 0
        if over_streak >= consecutive:
            switched = True
            switch_time = round(time.time() - t0, 2)
            break
        time.sleep(0.8)

    try:
        proc.wait(timeout=duration + 3)
    except Exception:
        proc.kill()
    net.stop()

    (OUT / f'degtest_threshold{tag}_log.json').write_text(json.dumps(log, indent=2))
    return switched, switch_time, log


if __name__ == '__main__':
    import subprocess as sp
    print("=== Threshold baseline: congestion trial ===", flush=True)
    r1 = run_congestion_trial(tag='_demo')
    print(r1, flush=True)
    sp.run(['mn', '-c'], capture_output=True)

    print("\n=== Threshold baseline: degradation (false-switch check) ===", flush=True)
    switched, switch_time, log = run_degradation_trial(tag='_demo')
    print(f"False switch triggered? {'YES at t=' + str(switch_time) + 's' if switched else 'NO'}", flush=True)
    sp.run(['mn', '-c'], capture_output=True)
