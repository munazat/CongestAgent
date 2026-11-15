# Experiment status and evidence

This file summarizes the artifacts committed under `results/`. Report conclusions should stay within the conditions and sample sizes shown here.

## Congestion path-change comparison

Source: `results/repeat_trials/repeat_trials_summary.json` and the corresponding per-trial logs.

| Measure | B1 static path | CongestAgent | Runs |
|---|---:|---:|---:|
| Mean sampled RTT | 294.77 ms (SD 1.14) | 44.53 ms (SD 0.60) | 3 paired trials |
| Mean decision-to-switch time | — | 2.44 s (SD 0.01) | 3 trials |

The offered rates were 7.6, 8.0, and 8.4 Mbps against a 2 Mbps bottleneck on Path A. RTT values are ping samples collected by the experiment script. CongestAgent's path change stops the UDP client on Path A and starts a new client on Path B; it is not an OpenFlow rule update or migration of an ongoing flow.

The killed Path A iperf output is empty in the CongestAgent trials. The saved repeat bundle therefore cannot establish a paired throughput comparison. B1 and Path B iperf summaries are retained where non-empty.

## Three-class classifier

Source: `results/classifier/heldout_metrics.json`, `heldout_predictions.csv`, and `results/figures/classifier_confusion_matrix.png`.

The dataset contains 179 one-second windows: 60 normal, 60 congestion, and 59 degradation, from six short runs per class. The saved run-level evaluation trains on 149 windows and evaluates on 30 held-out windows: 10 from one held-out run per scenario. The reported precision, recall, F1, and accuracy are all 1.00 on that split; the confusion matrix has 10 correct predictions for each class and no errors.

The current 179-window dataset was collected in the later Claude-assisted Mininet workflow using generated UDP traffic. It is separate from the roughly 1,800-row dataset described in the original partner ZIP; those earlier rows were not used for the current model or these classifier metrics. The temporal-feature and binary ablations reuse the current dataset, while the fixed-threshold results come from a separate live Ubuntu experiment.

This is a perfect score on a small holdout, not evidence of guaranteed performance on new networks or conditions. The dataset is small, the holdout contains only one run per scenario, and the setup produces strongly separated scenario conditions. The feature CSV uses scenario-configured labels; it does not infer labels from backlog thresholds. Backlog and qdisc counters are not classifier inputs. RTT values are forward-filled when missing during preprocessing, so the raw missing measurements should be acknowledged.

## Binary no-degradation-class ablation

Source: `results/ablation/ablation_binary_no_degradation.json`, `trial_1.json` through `trial_5.json`, and their saved prediction logs and terminal output.

The binary model was trained on 120 rows: 60 normal and 60 congestion. It was tested on configured 6% packet-loss degradation trials and has only two possible outputs: normal (0) and congestion (1). Across the five archived trials, every observed window was predicted as normal; each trial contains 17–19 prediction windows, and none triggered a congestion streak or path change. The additional canonical output files (`degtest_binary_no_degradation_log.json`, `degtest_binary_no_degradation_iperf.json`, and `srvA_deg_binary_no_degradation.log`) preserve the live trial artifacts.

Interpretation: in these five tested runs, the binary model did not mistake the tested packet-loss condition for congestion strongly enough to reroute. Because degradation was excluded from its training labels, this ablation does not show that the binary model can identify degradation as a separate class. The result is limited to the tested condition and small number of trials.

The original three-class classifier's separate degradation check is in `results/repeat_trials/`: across three 6% packet-loss trials it had no congestion prediction streak or switch event, and at least one degradation prediction per trial.

## Temporal-feature ablation

Source: `src/congestagent/run_feature_ablation.py` and `results/ablation/feature_ablation_no_temporal.json`.

The full eight-feature model and a reduced four-feature model were trained with the same Gradient Boosting settings and the same run-held-out split (149 training windows and 30 test windows). The reduced set removes `rtt_delta1`, `rtt_delta2`, `rtt_variance_w3`, and `rate_delta1`. Both variants achieved Macro F1 = 1.00, with identical 10/10 correct predictions in each class on this held-out split; the measured Macro F1 difference was 0.00.

This ablation found no measurable contribution from those four temporal features on this dataset and split. It does not show that temporal features are generally useless: the test contains only 30 windows from one held-out run per class, and the class conditions are strongly separated. Treat this as a limited, neutral ablation result.

## Fixed-RTT-threshold baseline

Implementation: `src/congestagent/run_threshold_baseline.py`, driven by `src/congestagent/repeat_threshold_trials.py`. This is an additional, non-ML decision baseline that switches once from Path A to Path B after two consecutive ping RTT samples exceed a fixed 100 ms. It is configured for three congestion trials at the same offered rates as B1/CongestAgent (7.6, 8.0, and 8.4 Mbps), plus three 6% packet-loss checks for false switches.

The 100 ms threshold was fixed before the live trials based on the training portion of the existing run-level split: non-congestion RTT is at most about 1.37 ms and congestion RTT is at least 245 ms. It is not fitted to the new live-trial outcomes.

The live Ubuntu handoff contains three completed congestion trials. Each switched from Path A to Path B after about 2.44 s. Mean sampled RTT was 45.72 ms (sample SD 0.64), compared with 44.53 ms (sample SD 0.60) for CongestAgent in its three trials. The threshold baseline was about 1.19 ms slower on this small set; no significance test establishes that this difference is meaningful. Both methods had zero false switches in three 6% packet-loss checks. In the threshold degradation logs, observed RTT never exceeded 1.30 ms, far below its 100 ms trigger, so this result only covers a clearly separated loss condition.

The threshold Path A iperf client output files were empty after the client was stopped at the path change. The threshold experiment therefore supports an RTT and switching comparison, not a paired throughput comparison. Ubuntu release/kernel details were not included in the handoff bundle.

## Included figures

- `results/figures/rtt_over_time.png`: one paired congestion trial with the observed switch point.
- `results/figures/repeat_trial_rtt.png`: mean sampled RTT across the three paired trials with sample SD bars.
- `results/figures/classifier_confusion_matrix.png`: held-out predictions for the three-class model.

The temporal-feature comparison is tabulated in `results/ablation/feature_ablation_no_temporal.json`; it does not have a separate figure because both confusion matrices are identical.

The three-sheet summary workbook is `reports/Experimental_Results.xlsx`. Raw threshold trial traces and summaries are stored with the other Mininet artifacts in `results/repeat_trials/`.

## Remaining report work and scope limits

- Complete the Phase 3 write-up and map each claim to the assignment rubric and the evidence files above.
- Clearly separate implemented prototype behavior from broader planned system claims.
- The current prototype does not evaluate a full NSFNET SDN controller, ongoing-flow OpenFlow migration, TCP CUBIC/BBR fairness, PPO/DQN baselines, or OpenFlow control overhead. Confirm whether the assignment requires any of these; if required, they remain unimplemented and must not be described as completed.
