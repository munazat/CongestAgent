# Current experiment status

## Repeated congestion comparison

Source: `results/repeat_trials/repeat_trials_summary.json` and the corresponding per-trial logs.

| Measure | B1 | CongestAgent | Runs |
|---|---:|---:|---:|
| Mean sampled RTT | 294.77 ms (SD 1.14) | 44.53 ms (SD 0.60) | 3 paired trials |
| Mean decision-to-switch time | — | 2.44 s (SD 0.01) | 3 trials |

The offered rates were 7.6, 8.0, and 8.4 Mbps against a 2 Mbps bottleneck on Path A. The measured RTT values are the ping samples collected by the experiment script. CongestAgent's implementation stops the UDP client on Path A and starts another UDP client on Path B; it is not an OpenFlow rule update or migration of an existing flow.

The killed Path A iperf output is empty in the CongestAgent trials. The repeat package therefore cannot establish a paired throughput comparison. B1 and Path B iperf summaries are retained where non-empty.

## False-reroute check

At a configured 6% packet-loss condition, the three repeated trials had zero `congestion` predictions, zero switch events, and at least one `degradation` prediction in each trial. This supports the narrow observation that the controller did not reroute during these three loss-only trials. It is not a broad statistical guarantee.

## Perception dataset and classifier

The feature CSV has 179 rows: 60 normal, 60 congestion, and 59 degradation rows. There are six short raw collection runs per class. The windows are one second long. Scenario labels come from the configured experiment condition; the dataset builder does not apply backlog-based label thresholds. Backlog and qdisc counters are excluded from the classifier inputs. RTT values are forward-filled when missing during preprocessing, so missing raw measurements should be acknowledged when interpreting classifier performance.

The saved model is a three-class Gradient Boosting classifier trained on the available dataset. `train_classifier.py` defines a held-out split by run, fits the scaler on training rows, and writes metrics and predictions when rerun. A verified held-out metrics file is not included in this repository snapshot, so no classifier score is asserted here.

## Remaining items

- Run and save the no-degradation-class ablation with `src/congestagent/run_ablation.py`.
- Generate the classifier metrics/prediction artifacts and plots from the saved data.
- Prepare the Phase 3 report against the assignment rubric, clearly distinguishing recorded results from limitations.
- The current prototype does not evaluate the full NSFNET SDN controller, CUBIC/BBR fairness, PPO/DQN baselines, or OpenFlow control overhead.
