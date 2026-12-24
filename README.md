<img src="docs/card.svg" width="100%" alt="CongestAgent: spots a jammed network link and moves traffic to a free path in about 2.4 s. Lab test, 3 trials.">

**Tells a jammed network link from a lossy one, and moves traffic only when moving helps.**

# CongestAgent

CongestAgent is a Mininet prototype that tests whether network telemetry can distinguish queue congestion from packet-loss degradation before a path-change decision. This repository includes the experiment code, the collected data, trained model artifacts, repeat-trial outputs, ablation evidence, and report figures.

## Results at a glance

- **Dataset:** 179 one-second windows from 18 short collection runs: 60 normal, 60 congestion, and 59 degradation windows.
- **Three-class classifier:** 1.00 precision, recall, and F1 for each class on 30 held-out windows (10 per class). The split holds out one run per scenario. This is a small evaluation and should not be presented as proof of general performance.
- **Temporal-feature ablation:** Removing the four temporal/delta features kept Macro F1 at 1.00 on the same 30 held-out windows. This shows no measurable change on this split, not that temporal features cannot help on other data.
- **Congestion routing comparison:** Three paired trials recorded mean sampled RTT of 294.77 ms (sample SD 1.14) for static B1 and 44.53 ms (sample SD 0.60) for CongestAgent, with mean decision-to-switch time of 2.44 s (sample SD 0.01).
- **Fixed-RTT baseline:** Across three congestion trials, mean RTT was 45.72 ms (sample SD 0.64) and mean switch time was 2.44 s (sample SD 0.01). It had zero false switches in three 6% packet-loss trials.
- **Degradation checks:** The three-class classifier also had no congestion prediction streak or path change in its three 6% packet-loss trials. The separate binary ablation has five archived trial records; all show no false reroute, with 17–19 observed prediction windows per trial.

These are prototype-scale observations. The fixed-RTT baseline's mean RTT was about 1.19 ms higher than CongestAgent's across three trials, so these results do not establish an ML advantage. Both methods avoided switches in the tested packet-loss condition. The ablation model is trained on normal and congestion only; it has no degradation output class. In the degradation trials it predicted normal throughout, which avoided a false congestion reroute but does not mean the binary model identified degradation as a class.

## Data provenance

The current classifier dataset (`data/processed/dataset_v2.csv`) contains 179 windows from 18 Mininet collection runs using generated UDP traffic. These runs are separate from the roughly 1,800-row dataset provided earlier; that earlier dataset was not used for the current classifier results. Ablation training and the temporal-feature comparison reuse the 179-window dataset and do not create new traffic samples. The fixed-threshold trial files are from a separate Ubuntu run.

## Repository contents

```text
data/
  raw/experiments/       Raw Mininet outputs for the 18 collection runs
  processed/             Feature dataset used for training and evaluation
models/                   Three-class model and binary ablation model
results/
  classifier/            Held-out metrics, predictions, and training output
  figures/               RTT plots and held-out confusion matrix
  repeat_trials/         B1/CongestAgent trials, degradation checks, and threshold-baseline outputs
  ablation/               Binary and feature ablation summaries and logs
reports/                  Experiment status, findings, and limitations
src/congestagent/          Collection, training, plotting, and experiment scripts
```

The compact results workbook is `reports/Experimental_Results.xlsx`. Raw trial traces and machine-readable summaries remain under `results/`.

## Environment

The network experiments require Linux, Mininet, Open vSwitch, `iperf3`, `tc`, `iptables`, and `ethtool`. Python dependencies are listed in `requirements.txt`. On Ubuntu, create an environment that can access the system Mininet package:

```bash
sudo apt update
sudo apt install -y mininet openvswitch-switch iperf3 iptables ethtool iproute2 python3-venv
python3 -m venv --system-site-packages .venv
./.venv/bin/python -m pip install -r requirements.txt
```

Check Mininet before running a live experiment:

```bash
sudo mn --switch ovsbr --test pingall
sudo mn -c
```

## Reproduce saved-data evaluation and figures

From the repository root, these commands do not run Mininet:

```bash
./.venv/bin/python src/congestagent/train_classifier.py
./.venv/bin/python src/congestagent/plot_results.py
```

The metrics and per-window predictions are written to `results/classifier/`; figures are written to `results/figures/`.

Run the temporal-feature ablation offline with:

```bash
./.venv/bin/python src/congestagent/run_feature_ablation.py
```

This compares the full feature set with a set that removes the temporal/delta features, using the same run-held-out split and classifier settings. The saved comparison is `results/ablation/feature_ablation_no_temporal.json`.

## Reproduce network experiments

Live Mininet commands require `sudo`:

```bash
sudo .venv/bin/python src/congestagent/repeat_trials.py
sudo .venv/bin/python src/congestagent/run_ablation.py
sudo .venv/bin/python src/congestagent/repeat_threshold_trials.py
```

The fixed-RTT baseline uses no classifier for its decision: it switches once after two consecutive ping RTT samples exceed the fixed 100 ms threshold. The repeat runner performs three 15-second congestion trials at the same offered rates as B1/CongestAgent (7.6, 8.0, and 8.4 Mbps), plus three 6% packet-loss checks for false switches. The committed summary is `results/repeat_trials/threshold_trials_summary.json`; detailed traces and traffic logs use the `threshold` filename prefix.

The no-degradation-class ablation writes a separate binary model under `models/` and its result files under `results/ablation/`. It leaves the three-class model unchanged. Data collection can be run with `sudo .venv/bin/python src/congestagent/batch_collect.py 6`; this writes into existing run-ID folders, so back up the current raw data before collecting again.

## Interpretation and limits

- The path-change experiment stops the UDP generator on Path A and starts a new generator on Path B. It does not migrate an ongoing flow with OpenFlow.
- The interrupted CongestAgent runs do not contain complete Path A iperf outputs, so the saved trials do not support a paired throughput claim.
- The threshold-baseline Path A iperf clients were also stopped at the switch and produced empty output files. Its comparison is based on sampled RTT and switching behavior, not paired throughput.
- Under the tested 6% packet-loss condition, threshold-baseline ping RTT stayed below 1.30 ms, far below the 100 ms trigger. The zero false-switch result is specific to this condition.
- Labels in the current dataset come from the configured experiment scenario. Backlog and qdisc counters are not classifier inputs. RTT values can be forward-filled in preprocessing, so missing raw RTT samples should be disclosed.
- The current prototype does not evaluate a full NSFNET SDN controller, CUBIC/BBR fairness, PPO/DQN baselines, or OpenFlow control overhead. Do not claim these as completed results.

See [`reports/EXPERIMENT_STATUS.md`](reports/EXPERIMENT_STATUS.md) for the detailed evidence and remaining report work.
