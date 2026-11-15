"""
Real Mininet data collection for CongestAgent, fixed version.

Fixes vs. the partner's original collect_experiment.py / generate_dataset.py:
  1. Disables NIC offloads (ethtool -K ... off) on every host interface --
     required in this sandbox's kernel or TCP/UDP data silently never flows
     at all (only ARP/ICMP work) due to a checksum-offload + OVS-userspace-
     datapath interaction. Not needed on a normal Linux box with the OVS
     kernel module, but harmless there either way.
  2. Reads tc stats via host.cmd(...) (inside the host's own network
     namespace), not via a bare subprocess.run from the root namespace --
     the latter silently returns nothing because h1-ethA/h2-ethA live
     inside h1/h2's namespaces, not the root namespace.
  3. Samples tc stats on a background thread every 0.25s (not 1s), and
     keeps sampling for the *entire* run including a couple of seconds
     after the offered traffic starts, fixing the dropped-RTT-samples bug
     in the original (316/600 congestion rows had empty RTT because ping
     and the queue sampler were racing against a short collection window).
  4. Uses a two-path topology (topo_multipath.py) instead of one dumbbell
     link, so a routing/decision layer has something real to choose between.
"""
import time
import subprocess
import threading
import json
import re
from pathlib import Path

from topo_multipath import build_net, apply_degradation_loss, clear_degradation_loss

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUT_BASE = PROJECT_ROOT / "data" / "raw" / "experiments"


def collect(scenario, run_id, bw=10, offered_mbit=1.0, path='A', loss_pct=0,
            duration=20, warmup_discard=5):
    """
    scenario: 'normal' | 'congestion' | 'degradation'
    path: 'A' or 'B' -- which physical path carries the flow
    """
    out_dir = OUT_BASE / scenario / f"run_{run_id:03d}"
    out_dir.mkdir(parents=True, exist_ok=True)

    net, h1, h2 = build_net(bw_a=bw, bw_b=bw)
    dst_ip = '10.0.1.2' if path == 'A' else '10.0.2.2'
    dst_intf = 'h2-ethA' if path == 'A' else 'h2-ethB'
    src_intf = 'h1-ethA' if path == 'A' else 'h1-ethB'

    if loss_pct > 0:
        apply_degradation_loss(h2, dst_intf, loss_pct)

    try:
        h2.cmd(f'iperf3 -s -1 -p 5301 -D --logfile {out_dir}/server.log')
        time.sleep(0.5)

        # --- background samplers: queue stats + RTT, both inside h1's ns ---
        tc_samples = []
        ping_samples = []
        stop_flag = {'stop': False}

        # NOTE: mininet's host.cmd() shares ONE pexpect-style shell per host
        # and asserts if two threads call it concurrently ("not self.waiting").
        # host.popen() spawns an independent subprocess instead and is safe
        # to call from multiple threads at once -- use that here, not .cmd().
        def tc_sampler():
            while not stop_flag['stop']:
                t0 = time.time()
                proc = h1.popen(['tc', '-s', 'qdisc', 'show', 'dev', src_intf],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                out, _ = proc.communicate(timeout=2)
                tc_samples.append((t0, out.decode(errors='replace')))
                time.sleep(0.25)

        def ping_sampler():
            # one ping every 0.2s, parsed immediately -- avoids the
            # original bug of running one big `ping -c N` that could be
            # starved out entirely under heavy congestion.
            while not stop_flag['stop']:
                t0 = time.time()
                proc = h1.popen(['ping', '-c', '1', '-W', '1', dst_ip],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                out, _ = proc.communicate(timeout=2)
                m = re.search(rb'time=([\d.]+)', out)
                if m:
                    ping_samples.append((t0, float(m.group(1))))
                time.sleep(0.2)

        t_tc = threading.Thread(target=tc_sampler, daemon=True)
        t_ping = threading.Thread(target=ping_sampler, daemon=True)
        t_tc.start()
        t_ping.start()

        # --- offered traffic ---
        iperf_path = out_dir / f"{scenario}_iperf.json"
        p = h1.popen(['iperf3', '-c', dst_ip, '-p', '5301', '-u',
                      '-b', f'{offered_mbit}M', '-t', str(duration),
                      '-i', '1', '-J'],
                     stdout=open(iperf_path, 'w'), stderr=subprocess.STDOUT)
        p.wait(timeout=duration + 10)

        stop_flag['stop'] = True
        t_tc.join(timeout=2)
        t_ping.join(timeout=2)

        # --- parse + window into 1s buckets, discard warmup ---
        iperf_data = json.loads(iperf_path.read_text())
        intervals = iperf_data.get('intervals', [])

        # Align ping/tc samples to iperf's own wall-clock start time, bucket
        # by integer second offset from run start.
        start_ts = iperf_data.get('start', {}).get('timestamp', {}).get('timesecs')

        windows = []
        for iv in intervals:
            s = iv.get('sum', {})
            if not s:
                continue
            t_rel = s['start']
            if t_rel < warmup_discard:
                continue
            w_start_abs = start_ts + t_rel
            w_end_abs = start_ts + t_rel + 1
            pings_in_w = [rtt for (ts, rtt) in ping_samples if w_start_abs <= ts < w_end_abs]
            tc_in_w = [txt for (ts, txt) in tc_samples if w_start_abs <= ts < w_end_abs]
            backlog = None
            overlimits = None
            if tc_in_w:
                last = tc_in_w[-1]
                mb = re.search(r'backlog\s+(\d+)b', last)
                mo = re.search(r'overlimits\s+(\d+)', last)
                backlog = int(mb.group(1)) if mb else None
                overlimits = int(mo.group(1)) if mo else None
            windows.append({
                'scenario': scenario, 'run_id': run_id, 'window_start': int(t_rel),
                'offered_rate_mbps': round(s.get('bits_per_second', 0) / 1e6, 4),
                'traffic_packets': s.get('packets', 0),
                'avg_rtt_ms': round(sum(pings_in_w) / len(pings_in_w), 4) if pings_in_w else '',
                'ping_samples': len(pings_in_w),
                'backlog_bytes': backlog if backlog is not None else '',
                'overlimits': overlimits if overlimits is not None else '',
                'path': path,
            })

        (out_dir / 'windows.json').write_text(json.dumps(windows, indent=2))
        print(f"[{scenario} run_{run_id:03d}] rows={len(windows)} "
              f"missing_rtt={sum(1 for w in windows if w['avg_rtt_ms']=='')}", flush=True)
        return windows
    finally:
        if loss_pct > 0:
            clear_degradation_loss(h2)
        net.stop()


if __name__ == '__main__':
    import sys
    scenario = sys.argv[1]
    run_id = int(sys.argv[2])
    if scenario == 'normal':
        collect('normal', run_id, bw=10, offered_mbit=1.0, path='A', loss_pct=0, duration=20)
    elif scenario == 'congestion':
        collect('congestion', run_id, bw=2, offered_mbit=8.0, path='A', loss_pct=0, duration=20)
    elif scenario == 'degradation':
        collect('degradation', run_id, bw=10, offered_mbit=1.0, path='A', loss_pct=5, duration=20)
    else:
        raise SystemExit('scenario must be normal|congestion|degradation')
