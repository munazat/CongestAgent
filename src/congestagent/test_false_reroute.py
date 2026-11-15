"""
The single most important sanity check for RQ1: under NON-congestive
degradation (packet loss, no queueing), does CongestAgent-simple correctly
avoid switching paths? If it switches here too, it's not actually
distinguishing congestion from degradation -- it's just reacting to any
bad signal, which is exactly the failure mode the whole project is about.

FIX (2026-11-15): now uses the corrected per-tick rate/packet accounting
from run_decision_experiment.py (see the fix note there -- the original
version of this script fed a raw cumulative tc byte counter into the
classifier instead of a per-tick rate, which is an out-of-distribution
input relative to training and makes any prediction built on it
untrustworthy as evidence). Also now WRITES the full prediction log to
disk (decision_results/degtest<tag>_log.json) so the "did it switch"
result is independently checkable, not just printed to stdout.
"""
import time, subprocess, json
from pathlib import Path
from topo_multipath import build_net, apply_degradation_loss
from run_decision_experiment import sample_tick, classify, new_counter_state, OUT


def run_degradation_trial(duration=15, offered=1.0, loss_pct=6, switch_after=2, tag=''):
    net, h1, h2 = build_net(bw_a=10.0, bw_b=10.0)
    apply_degradation_loss(h2, 'h2-ethA', loss_pct)
    h2.cmd(f'iperf3 -s -1 -p 5401 -D --logfile {OUT}/srvA_deg{tag}.log')
    time.sleep(0.5)

    proc = h1.popen(['iperf3', '-c', '10.0.1.2', '-p', '5401', '-u',
                      '-b', f'{offered}M', '-t', str(duration), '-i', '1', '-J'],
                     stdout=open(OUT / f'degtest{tag}_iperf.json', 'w'), stderr=subprocess.STDOUT)

    t0 = time.time()
    rtt_hist, rate_hist = [], []
    counter_state = new_counter_state()
    congestion_streak = 0
    switched = False
    switch_time = None
    log = []
    while time.time() - t0 < duration:
        rtt, rate, pkts = sample_tick(h1, '10.0.1.2', 'h1-ethA', counter_state)
        rtt_hist.append(rtt); rate_hist.append(rate)
        if len(rate_hist) >= 2:
            pred, feat = classify(rtt_hist, rate_hist, pkts)
        else:
            pred, feat = 0, {}
        log.append({'t': round(time.time()-t0,2), 'pred': pred, 'rtt_ms': rtt, 'features': feat})
        if pred == 1:
            congestion_streak += 1
        else:
            congestion_streak = 0
        if congestion_streak >= switch_after:
            switched = True
            switch_time = round(time.time()-t0, 2)
            break
        time.sleep(0.8)

    try:
        proc.wait(timeout=duration+3)
    except Exception:
        proc.kill()
    net.stop()

    (OUT / f'degtest{tag}_log.json').write_text(json.dumps(log, indent=2))
    preds = [r['pred'] for r in log]
    print(f"Predictions over run: {preds}")
    print(f"False reroute triggered? {'YES - BUG (at t=' + str(switch_time) + 's)' if switched else 'NO - correct'}")
    return switched, log


if __name__ == '__main__':
    switched, log = run_degradation_trial()
