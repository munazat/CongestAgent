"""
Live decision-logic experiment: compares a static baseline (B1, always on
path A) against a classifier-driven CongestAgent-simple controller that
detects congestion on path A and switches the generating flow to path B.

Both runs use the SAME congestion condition on path A (bw=2Mbit,
offered=8Mbit -> guaranteed real congestion), so the only difference
between the two conditions is whether the controller reacts to it.

--- FIX (2026-11-15): input-feature mismatch ---
The first version of this script fed `tc -s qdisc show` CUMULATIVE
Sent-bytes/Sent-packets counters directly into the classifier as if they
were `offered_rate_mbps` / `traffic_packets`. Those two features were
trained on iperf3's own per-INTERVAL bits_per_second / packets (see
collect_run.py line ~134), which are small, bounded, roughly-stationary
values (~0.6-10 Mbps). A raw cumulative byte counter grows unboundedly
over a run and is a completely different quantity -- feeding it into a
MinMaxScaler fit on the bounded training range pushes the input far
outside the training distribution, so any prediction built on it is not
trustworthy evidence, even if it happens to look "correct".

Fixed here by tracking (prev_bytes, prev_packets, prev_t) per sampling
tick and converting to an actual per-second rate and a per-tick packet
delta -- the live equivalent of what collect_run.py captures from iperf3.
This is still an approximation (iperf3's own interval accounting and our
tc-delta/elapsed-time accounting won't match to the decimal), and that
approximation is disclosed, but it is now the same *kind* of quantity the
model was trained on, not a different one by several orders of magnitude.

Every sample's raw inputs AND the resulting prediction are written to
<mode>_log.json so results are independently checkable from the log file,
not just from this script's printed summary.

--- Scope note on what "switching" means here ---
"CongestAgent-simple" does NOT perform in-network SDN flow migration of
an ongoing flow (no OpenFlow rule swap preserving in-flight packets).
It is a client-side proxy for a controller's rerouting decision: on
detection it kills the UDP generator on path A and starts a new one on
path B. This is the right scope for what's being tested here (does
detect-then-reroute beat never-rerouting?) but it should be described
in the write-up exactly this way -- a controller-decision simulation via
flow restart on an alternate path -- not as demonstrated mid-flow SDN
rerouting, which this does not implement or claim.

CongestAgent-simple: samples path-A telemetry every ~0.8s, runs the
trained perception classifier, and switches to path B after 2
consecutive "congestion" predictions (scaled-down version of Phase 2's
"3 consecutive intervals" rule, since our windows are ~1s not 250ms here).
"""
import time
import subprocess
import json
import re
import statistics as stats
import joblib
import pandas as pd
from pathlib import Path

from topo_multipath import build_net

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parents[1]
MODEL = joblib.load(PROJECT_ROOT / 'models' / 'perception_model.joblib')
CLF, SCALER, FEATURES = MODEL['model'], MODEL['scaler'], MODEL['features']

OUT = PROJECT_ROOT / 'results' / 'live_trials'
OUT.mkdir(exist_ok=True)


def new_counter_state():
    return {'prev_bytes': None, 'prev_packets': None, 'prev_t': None}


def sample_tick(h1, ip, intf, state):
    """One sampling tick. Returns (rtt_ms_or_None, rate_mbps, packets_delta)
    where rate_mbps and packets_delta are PER-TICK quantities (bytes/packets
    sent since the previous tick, normalized by elapsed wall time for the
    rate) -- the same *kind* of quantity collect_run.py captured per-second
    from iperf3, not a raw cumulative counter."""
    now = time.time()
    tc_proc = h1.popen(['tc', '-s', 'qdisc', 'show', 'dev', intf],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    tc_out, _ = tc_proc.communicate(timeout=2)
    tc_out = tc_out.decode(errors='replace')
    m_sent = re.search(r'Sent (\d+) bytes (\d+) pkt', tc_out)
    cum_bytes = int(m_sent.group(1)) if m_sent else (state['prev_bytes'] or 0)
    cum_pkts = int(m_sent.group(2)) if m_sent else (state['prev_packets'] or 0)

    ping_proc = h1.popen(['ping', '-c', '1', '-W', '1', ip],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    ping_out, _ = ping_proc.communicate(timeout=2)
    m_rtt = re.search(rb'time=([\d.]+)', ping_out)
    rtt = float(m_rtt.group(1)) if m_rtt else None

    if state['prev_t'] is None:
        rate_mbps, pkt_delta = 0.0, 0
    else:
        elapsed = max(now - state['prev_t'], 0.1)
        delta_bytes = max(cum_bytes - state['prev_bytes'], 0)
        pkt_delta = max(cum_pkts - state['prev_packets'], 0)
        rate_mbps = round((delta_bytes * 8 / 1e6) / elapsed, 4)

    state['prev_bytes'], state['prev_packets'], state['prev_t'] = cum_bytes, cum_pkts, now
    return rtt, rate_mbps, pkt_delta


def classify(rtt_hist, rate_hist, packets_now):
    """rtt_hist / rate_hist are histories of the PER-TICK rtt/rate values
    already produced by sample_tick (i.e. already the right kind of
    quantity -- no further differencing-of-cumulative needed here)."""
    rtts = [r for r in rtt_hist[-3:] if r is not None]
    rtt_now = rtts[-1] if rtts else 0.0
    rtt_d1 = rtts[-1] - rtts[-2] if len(rtts) >= 2 else 0.0
    rtt_d2 = rtt_d1 - (rtts[-2] - rtts[-3]) if len(rtts) >= 3 else 0.0
    rtt_var = stats.pvariance(rtts) if len(rtts) >= 2 else 0.0

    rates = rate_hist[-2:]
    rate_now = rates[-1]
    rate_d1 = rates[-1] - rates[-2] if len(rates) >= 2 else 0.0
    max_rate = max(rate_hist) if rate_hist else 1.0
    util = (rate_now / max_rate) if max_rate > 0 else 0.0

    feat = {
        'offered_rate_mbps': rate_now, 'traffic_packets': packets_now,
        'avg_rtt_ms': rtt_now, 'rtt_delta1': rtt_d1, 'rtt_delta2': rtt_d2,
        'rtt_variance_w3': rtt_var, 'rate_delta1': rate_d1, 'rate_util_ratio': util,
    }
    x_df = pd.DataFrame([feat], columns=FEATURES)
    x_scaled = SCALER.transform(x_df)
    pred = int(CLF.predict(x_scaled)[0])
    return pred, feat


def run_trial(mode, duration=15, bw_bad=2.0, offered=8.0, switch_after=2, seed_tag=''):
    """mode: 'b1' (never switches) or 'congestagent' (switches on detection)"""
    net, h1, h2 = build_net(bw_a=bw_bad, bw_b=10.0)

    tag = f'{mode}{seed_tag}'
    h2.cmd(f'iperf3 -s -1 -p 5401 -D --logfile {OUT}/srvA_{tag}.log')
    h2.cmd(f'iperf3 -s -1 -p 5402 -D --logfile {OUT}/srvB_{tag}.log')
    time.sleep(0.5)

    log = []
    switch_time = None
    congestion_streak = 0

    current_path = 'A'
    proc = h1.popen(['iperf3', '-c', '10.0.1.2', '-p', '5401', '-u',
                      '-b', f'{offered}M', '-t', str(duration), '-i', '1', '-J'],
                     stdout=open(OUT / f'{tag}_iperf.json', 'w'), stderr=subprocess.STDOUT)

    t0 = time.time()
    rtt_hist, rate_hist = [], []
    counter_state = new_counter_state()

    while time.time() - t0 < duration:
        intf = 'h1-ethA' if current_path == 'A' else 'h1-ethB'
        ip_now = '10.0.1.2' if current_path == 'A' else '10.0.2.2'
        rtt, rate, pkts = sample_tick(h1, ip_now, intf, counter_state)
        rtt_hist.append(rtt)
        rate_hist.append(rate)
        if len(rate_hist) >= 2:
            pred, feat = classify(rtt_hist, rate_hist, pkts)
        else:
            pred, feat = 0, {}
        log.append({'t': round(time.time() - t0, 2), 'path': current_path,
                     'rtt_ms': rtt, 'pred': pred, 'features': feat})

        if mode == 'congestagent' and current_path == 'A':
            if pred == 1:
                congestion_streak += 1
            else:
                congestion_streak = 0
            if congestion_streak >= switch_after:
                switch_time = round(time.time() - t0, 2)
                proc.kill()
                remaining = max(1, int(duration - (time.time() - t0)))
                current_path = 'B'
                proc = h1.popen(['iperf3', '-c', '10.0.2.2', '-p', '5402', '-u',
                                  '-b', f'{offered}M', '-t', str(remaining), '-i', '1', '-J'],
                                 stdout=open(OUT / f'{tag}_iperfB.json', 'w'),
                                 stderr=subprocess.STDOUT)
                rtt_hist, rate_hist = [], []
                counter_state = new_counter_state()  # new path = new interface counters
        time.sleep(0.8)

    try:
        proc.wait(timeout=5)
    except Exception:
        proc.kill()

    (OUT / f'{tag}_log.json').write_text(json.dumps(log, indent=2))
    net.stop()

    valid_rtts = [r['rtt_ms'] for r in log if r['rtt_ms'] is not None]
    avg_rtt = stats.mean(valid_rtts) if valid_rtts else None
    return {'mode': mode, 'switch_time_s': switch_time,
            'avg_rtt_ms': round(avg_rtt, 2) if avg_rtt is not None else None,
            'n_samples': len(log), 'final_path': current_path}


if __name__ == '__main__':
    import subprocess as sp
    print("=== Trial 1: B1 baseline (always path A, stays congested) ===", flush=True)
    r1 = run_trial('b1')
    print(r1, flush=True)
    sp.run(['mn', '-c'], capture_output=True)

    print("\n=== Trial 2: CongestAgent-simple (detects + switches to path B) ===", flush=True)
    r2 = run_trial('congestagent')
    print(r2, flush=True)
    sp.run(['mn', '-c'], capture_output=True)

    print("\n=== SUMMARY ===")
    print(f"B1 (never switches):        avg RTT over whole run = {r1['avg_rtt_ms']} ms")
    print(f"CongestAgent (switches at t={r2['switch_time_s']}s): avg RTT over whole run = {r2['avg_rtt_ms']} ms")
