"""
Statistical significance test for the B1-vs-CongestAgent RTT comparison,
as specified in Phase 2 Step 9 (paired t-test when normality isn't
rejected by Shapiro-Wilk, Wilcoxon signed-rank otherwise; Holm correction
across multiple comparisons; effect size reported alongside p-values).

IMPORTANT, disclosed up front: Phase 2 specified 10 seeds per
configuration. This repo has 3 paired trials. Shapiro-Wilk is not
meaningful at n=3 (it needs at least ~3-5 points to even run, and has
essentially no power to detect non-normality at this size), so the
choice between t-test and Wilcoxon can't really be made the way Step 9
describes. Both are reported here for transparency, but neither should
be read as confirming the full statistical protocol Phase 2 promised --
this is a disclosed, reduced-scale attempt at the same analysis, not a
substitute for the 10-seed design.

Reads the existing results/repeat_trials/repeat_trials_summary.json and
results/repeat_trials/threshold_trials_summary.json -- no new Mininet
runs, no new data collection.
"""
import json
from pathlib import Path
import numpy as np
from scipy import stats

PROJECT_ROOT = Path(__file__).resolve().parents[2]
REPEAT = PROJECT_ROOT / 'results' / 'repeat_trials'
OUT = PROJECT_ROOT / 'results' / 'statistics'
OUT.mkdir(parents=True, exist_ok=True)

main_summary = json.loads((REPEAT / 'repeat_trials_summary.json').read_text())
threshold_summary = json.loads((REPEAT / 'threshold_trials_summary.json').read_text())

b1_rtt = [t['b1']['avg_rtt_ms'] for t in main_summary['congestion_trials']]
ca_rtt = [t['congestagent']['avg_rtt_ms'] for t in main_summary['congestion_trials']]
thr_rtt = [t['avg_rtt_ms'] for t in threshold_summary['congestion_trials']]

ca_switch = [t['congestagent']['switch_time_s'] for t in main_summary['congestion_trials']]
thr_switch = [t['switch_time_s'] for t in threshold_summary['congestion_trials']]


def paired_comparison(name, a, b, label_a, label_b):
    if len(a) != len(b) or not a:
        raise ValueError(f'{name}: paired samples must have equal, non-zero lengths')
    diffs = [x - y for x, y in zip(a, b)]
    result = {
        'comparison': name, 'n': len(a),
        label_a: a, label_b: b, 'paired_differences': diffs,
    }
    if all(d == 0 for d in diffs):
        result['paired_t_test'] = {
            't_statistic': None, 'p_value': None,
            'note': 'Undefined because all paired differences are zero.'
        }
    else:
        t_stat, t_p = stats.ttest_rel(a, b)
        result['paired_t_test'] = {
            't_statistic': round(float(t_stat), 4),
            'p_value': round(float(t_p), 6),
        }
    try:
        w_stat, w_p = stats.wilcoxon(a, b, alternative='two-sided', method='exact')
        result['wilcoxon_signed_rank'] = {
            'statistic': round(float(w_stat), 4),
            'p_value': float(w_p),
        }
    except Exception as e:
        result['wilcoxon_signed_rank'] = {'error': str(e),
                                           'note': 'The exact Wilcoxon result could not be computed for this sample.'}
    try:
        pooled_sd = ((np.std(a, ddof=1) ** 2 + np.std(b, ddof=1) ** 2) / 2) ** 0.5
        cohens_d = (sum(diffs) / len(diffs)) / pooled_sd if pooled_sd > 0 else None
        result['cohens_d_approx'] = round(float(cohens_d), 4) if cohens_d is not None else None
    except Exception as e:
        result['cohens_d_approx'] = None
    return result


def holm_adjust(comparisons, test_key):
    """Apply Holm-Bonferroni within one family of valid p-values."""
    entries = [
        (i, item[test_key]['p_value'])
        for i, item in enumerate(comparisons)
        if item[test_key].get('p_value') is not None
    ]
    ordered = sorted(entries, key=lambda entry: entry[1])
    adjusted = {}
    running_max = 0.0
    count = len(ordered)
    for rank, (index, p_value) in enumerate(ordered):
        running_max = max(running_max, min(1.0, (count - rank) * p_value))
        adjusted[index] = running_max
    for index, item in enumerate(comparisons):
        item[test_key]['holm_adjusted_p_value'] = (
            adjusted.get(index) if item[test_key].get('p_value') is not None else None
        )


results = {
    'disclosed_limitation': (
        'Phase 2 Step 9 specifies 10 seeds per configuration with a Shapiro-Wilk '
        'normality check deciding between a paired t-test and Wilcoxon signed-rank, '
        'Holm-corrected across comparisons. This repo has 3 paired trials per '
        'comparison, not 10. Shapiro-Wilk is not meaningful at n=3. Both tests are '
        'reported below for transparency; neither should be presented as fulfilling '
        'the full statistical protocol Phase 2 promised.'
    ),
    'comparisons': [
        paired_comparison('B1 vs CongestAgent (avg RTT, ms)', b1_rtt, ca_rtt, 'b1', 'congestagent'),
        paired_comparison('Threshold-baseline vs CongestAgent (avg RTT, ms)', thr_rtt, ca_rtt, 'threshold', 'congestagent'),
        paired_comparison('Threshold-baseline vs CongestAgent (switch time, s)', thr_switch, ca_switch, 'threshold', 'congestagent'),
    ],
    'multiple_comparison_correction': (
        'Holm-Bonferroni adjusted p-values are reported separately for the paired '
        't-test family and the Wilcoxon signed-rank family. Undefined tests are '
        'excluded from that test family.'
    ),
}

# Correct each test family across the comparisons that have a defined p-value.
holm_adjust(results['comparisons'], 'paired_t_test')
holm_adjust(results['comparisons'], 'wilcoxon_signed_rank')

(OUT / 'significance_tests.json').write_text(json.dumps(results, indent=2) + '\n')

print(results['disclosed_limitation'])
for c in results['comparisons']:
    print(f"\n=== {c['comparison']} ===")
    print(f"  n={c['n']}")
    print(f"  paired t-test: {c['paired_t_test']}")
    print(f"  Wilcoxon signed-rank: {c['wilcoxon_signed_rank']}")
    print(f"  cohen's d (approx): {c['cohens_d_approx']}")
print(f"\nSaved to {OUT / 'significance_tests.json'}")
