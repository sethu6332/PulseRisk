# PulseRisk 2.0 | BTCUSDT trend intelligence

## Executive summary

**PROMISING — MORE VALIDATION REQUIRED.** A regularized discrete-time hazard model estimated whether a precisely defined direction would persist. It beat age-conditioned persistence in both test months through 30 minutes. The strongest evidence is at 5 and 15 minutes. Keep 60 minutes out of user-facing forecasts. An exit includes losing direction, so none of these figures estimates the probability of a profitable trade or a price reversal.

| Evaluation | Best model | Baseline | Improvement | Verdict |
|---|---|---|---|---|
| Trend classification | Stateful rule | Instant threshold | Small-move flips about halved | Use the definition directly |
| 5-minute trend survival | Logistic hazard | Age KM 0.13127 | 46.0% lower Brier | Strong |
| 15-minute trend survival | Logistic hazard | Age KM 0.22655 | 37.1% lower | Strong |
| 30-minute trend survival | Logistic hazard | Age KM 0.15796 | 7.4% lower | Modest |
| 60-minute trend survival | Retain empirical reference | Age KM 0.03510 | Logistic 2.4% worse | Withhold |
| Remaining duration | Logistic curve | Age KM grid IBS 0.13161 | 22.2% lower | Coarse intervals only |
| Anomaly-score contribution | Omit | Logistic without scores | No consistent gain | Keep surveillance separate |

Best means the validation-selected recommendation. Tree hazards scored slightly better on some final rows. Switching based on those results would consume the test for selection.

## Data and audit

Git HEAD at inspection was c545bace3b60f1755dadff203f722df9a21bc8dc. The working tree already had untracked anomaly and hybrid reports, research/evaluate.py, research/replay_month.py and research/hybrid_forecasting/. No tracked edits were present. The production Kline service distinguishes finalized candles and the candle table keys on market, interval and open time. The research used no database writes or live partial candles.

Reused the [hybrid study](HYBRID_FORECASTING_REPORT.md) replays of [Binance BTCUSDT spot archives](https://data.binance.vision/?prefix=data/spot/monthly/klines/BTCUSDT/1m/) from July 1 through December 21, 2026 UTC. The 250,560 finalized minutes had no reported gaps. Each month removes 60 feature-history minutes, 2,048 forest bootstrap vectors and 200 calibration scores. All 236,712 remaining rows passed expected-length, continuity and finite-input checks. The research discards another 60 origins per month, waiting for an observed sideways state to eliminate unknown entry ages. Gaps fail validation rather than becoming synthetic observations. The six monthly initialization gaps intentionally break trajectories.

| Usable minutes | Up | Down | Sideways | Directional episodes | Confirmed ends | Censored |
|---:|---:|---:|---:|---:|---:|---:|
| 236,352 | 35,589 | 36,330 | 164,433 | 2,506 | 2,504 | 2 |

Completed durations in minutes had mean 28.72, median 27, quartiles 17–34, 10th and 90th percentiles 10 and 50, range 3–133. Distinct episodes are the sampling units for duration estimation. Market dependence prevents claiming 2,506 independent trials. There were 675 distinct test episodes and 19,832 eligible directional test minutes.

## What counts as a trend

At the close of minute t, let z be the trailing 30-minute log return divided by √30 times the population standard deviation of the last 60 one-minute returns, floored at 1e−10 before scaling. The proposed state is UPTREND at z ≥ 1.25, DOWNTREND at z ≤ −1.25. Otherwise retain the previous direction s if s × z > 0.35 and propose SIDEWAYS elsewhere. Commit after three consecutive identical proposals. A run of opposite proposals can directly reverse direction. The first confirmed different state ends the episode at that minute, without backdating. Age starts at zero. Signed strength s × z measures alignment and can become negative before confirmation. It is not a probability.

Entry sensitivity at thresholds 1.00, 1.25 and 1.50 gave 3,456, 2,506 and 1,740 starts and respective mean monthly directional shares 40.4%, 30.3% and 21.7%. These are descriptive counts on the same analysis windows. Forecasts apply only to the middle definition. The definition is a research convention without independent ground truth. Adjacent rolling windows share prices. Short-horizon forecasts can exploit that mechanical persistence.

## Current direction

The definition reproduces its own labels exactly by construction. Learned proxies use the eight market inputs plus normalized 5/15-minute momentum, normalized 20-minute log-price regression slope and 5–30-minute average log-price spread. They omit the exact state and age. Three-way probabilities measure agreement with the definition. They do not forecast subsequent returns.

| Method | Macro F1 Nov / Dec | Balanced accuracy | Confidence ECE | Transition F1 | Small-move flip rate |
|---|---|---|---|---|---|
| Instant z | .706 / .678 | .651 / .622 | .180 / .188 | .923 / .892 | .042 / .042 |
| Multinomial logistic | .729 / .718 | .703 / .709 | .022 / .057 | .671 / .650 | .052 / .053 |
| XGBoost | .705 / .694 | .674 / .681 | .054 / .048 | .732 / .735 | .044 / .050 |
| Stateful definition | 1 / 1 | 1 / 1 | 0 / 0 | 1 / 1 | .022 / .019 |

Transitions cover the first three minutes of a state. Small moves are absolute one-minute returns at or below the training median. Flip rate counts changes from the preceding prediction. See test_direction.csv for per-class precision, recall, multiclass Brier and confusion matrices in down, sideways, up order with actual classes on rows. The deterministic outputs are one-hot encodings, unsuitable as market confidence estimates.

## Survival design and validation

For a trend still active at age a, S(h) is the probability of no confirmed exit through the next h closes. An exit exactly at h counts as failure. Labels derive from later state changes only after causal feature construction. Baselines are episode Kaplan–Meier S(h), conditional S(a+h)/S(a) with pooled fallback below ten at risk at a+1, and a logistic hazard using age and aligned five-minute momentum. Censored spells contribute through their last observed age. No future pivot or completed episode length enters any predictor.

Fit separate binary hazards over (0,5], (5,15], (15,30], (30,60] using only landmarks surviving to each interval and having observation coverage through its endpoint. Multiply conditional nonfailure probabilities to enforce monotonicity. Models condition on the current snapshot, never on future features. Long spells contribute more landmarks by design because the target is a randomly observed active minute. The entry analysis checks that weighting separately.

PulseRisk inputs are minute log return, 5/15/60-minute volatility, hourly return, relative volume, aggressor imbalance and trade-count ratio. The eight-input control also includes side and age. The extended block adds aligned strength, aligned momentum, slope and spread, distance from the directional 30-minute extreme in volatility units, switches over 60 minutes and an exit-zone indicator. Evaluated jointly, so individual necessity is unproven. Standardization uses training rows at risk only. Logistic C=0.5. XGBoost uses 90 depth-three trees. Separate interval hazards allow different effects over time. No proportional-hazards assumption was needed. Cox and random survival forests were not run. Neither lifelines nor scikit-survival was installed, and the discrete grid was directly supported by existing classifiers.

Train July–August for September, add September for October. Select the lowest equal-month, equal-horizon mean validation Brier among the five non-anomaly hazard specifications. Extended logistic won at .094239 versus tree .094645, strength .108762, momentum .129076 and eight .135341. Freeze the specification, refit through October for November, then through November for December 1–21. These periods were unused for trend selection but previously examined for volatility. Monthly resets, a sideways restart, disjoint episode IDs and complete training label windows prevent episode overlap. No score tuning on test results.

Only origins with 60 minutes of administrative follow-up enter test metrics, even when an earlier exit was observed. This avoids censoring weights and targets interior minutes. It assumes scheduled exclusions are acceptable for the intended use. No inference about outage periods. Pointwise 95% intervals resample whole UTC days jointly across models 4,000 times within each month. This retains most episode and label dependence but misses some cross-day and longer dependence and excludes fit uncertainty. No multiple-comparison adjustment.

## Survival results

Lower Brier is better. Gain is age-conditioned KM minus logistic Brier. AUC compares surviving and ended landmarks at the specified horizon. ECE uses ten equal-width probability bins. Predicted and observed are pooled proportions.

| Minutes | Brier Nov / Dec | Gain and 95% interval | AUC | Predicted | Observed | ECE model / age KM |
|---|---|---|---:|---:|---:|---|
| 5 | .07015 / .07205 | .06036 [.05668, .06377] | .933 | .836 | .830 | .0075 / .0108 |
| 15 | .14579 / .13739 | .08412 [.07488, .09314] | .877 | .530 | .521 | .0098 / .0142 |
| 30 | .14501 / .14803 | .01173 [.00575, .01777] | .717 | .201 | .200 | .0196 / .0126 |
| 60 | .03565 / .03641 | −.00086 [−.00186, .00003] | .611 | .035 | .036 | .0129 / .0076 |

| Pooled Brier | 5 | 15 | 30 | 60 |
|---|---:|---:|---:|---:|
| Duration KM | .16511 | .31142 | .17776 | .03536 |
| Age KM | .13127 | .22655 | .15796 | .03510 |
| Momentum | .12801 | .21785 | .14953 | .03494 |
| Age, strength, exit zone | .07792 | .18288 | .15084 | .03489 |
| Eight plus age and side | .13298 | .21925 | .15918 | .03596 |
| Selected logistic | .07091 | .14242 | .14622 | .03595 |
| Logistic + raw | .07095 | .14246 | .14607 | .03600 |
| Logistic + raw + rank | .07096 | .14246 | .14619 | .03608 |
| XGBoost | .07018 | .14189 | .14610 | .03586 |
| XGBoost + raw | .07024 | .14209 | .14624 | .03592 |
| XGBoost + raw + rank | .07030 | .14204 | .14581 | .03597 |

The strength control captures much of the five-minute gain. At 15 minutes the extended model saves a further .04046 [.03532, .04539] over this control. The 30-minute gain over momentum is only .00331. A lower Brier does not guarantee better calibration. At 30 and 60 minutes age KM has lower ECE. In low-volatility test minutes there were zero 60-minute survivors among 1,151 landmarks versus 2.81% predicted. The high-volatility group dominated with 15,690 landmarks. Its 60-minute survival was 4.37% against 3.64% forecast. Regimes use training directional volatility terciles.

At 30 minutes Brier was .120 up and .167 down. For ages 0–4, 5–14, 15–29 and 30+ it was .203, .152, .116 and .137. Different base rates preclude a direct ranking by these scores alone. The [subgroup file](../research/trend_intelligence/groups.csv) includes observed rates and comparators.

**At entry only**, 675 equally weighted episodes gave logistic versus age KM Brier .00995 vs .01027, .13625 vs .16328, .22373 vs .22864 and .05847 vs .05711. Only seven ended within five minutes. At 15 minutes entry AUC was .770, declining to .603 at 30 minutes. The large five-minute advantage in active minutes mostly arises later in the spell.

**Early warning.** When five-minute exit probability exceeded 50%, 2,558 test minutes were flagged. Precision was 77.5% and recall 59.0% versus momentum 39.7% and 7.8%. Age KM never flagged. Repeated warnings can target the same exit. These are landmark statistics without proof of unique-event lead time or trading utility.

**Anomaly ablation.** Original replays scored before updating the Online Isolation Forest and ranked each score against up to 1,000 previous scores excluding itself. Both families used identical folds and rows for all variants. The small logistic raw-score gain at 30 minutes was .00016 [−.00035, .00071] and reversed in December. None of the logistic score additions reliably improved the paired results. Leave the detector in surveillance.

## Duration, explanations and example

Grid-integrated Brier uses trapezoids at 0, 5, 15, 30 and 60 minutes with S(0)=1. It approximates a continuous integral. Logistic scored .10236 versus .12620 for momentum. Restricted concordance was .749 versus .647 and age KM .605. It compares area under S with remaining time capped at 61 on random distinct-episode landmark pairs, omitting tied outcomes and giving tied predictions half credit. It is a truncated ranking statistic, not unrestricted lifetime concordance. Pairs were sampled separately per model. A missing quantile means the curve never crossed its cutoff. Median was unavailable in .03% and the 90th percentile in 4.49%. Do not extrapolate or advertise nominal interval coverage.

For the selected model, exact linear interventional SHAP is the standardized value times the coefficient with each hazard's training mean as reference. Contributions sum with the intercept to conditional exit log odds. In the five-minute interval, absolute contributions averaged across months were largest for aligned average spread (2.41), slope (1.31) and strength (1.15). Slope led the next two intervals (1.81 and .78). Age enters every hazard but its direct linear contribution was small (≤.03 rounded). Covariates share information. Explanations are associations and depend on the chosen rule.

A historical prefix ending **Dec 21 at 23:00 UTC** reproduced the held-out example. UPTREND, age 52, z=0.93, five-minute survival 88.0%, then 24.8%, 11.1% and 1.2%. The median falls in (5,15] minutes. The 10th and 90th percentiles fall in (0,5] and (30,60]. Average spread raised near-term exit log odds by 1.97 while slope reduced them by 1.13. This is a historical illustration only. The weak 60-minute model makes the upper tail particularly uncertain.

## Integration recommendation and limitations

Prototype offline in shadow mode for 5 and 15 minutes. Keep 30 experimental and suppress 60 pending more forward data. Before rollout, lock thresholds, collect additional independent calendar periods, evaluate non-overlapping episodes and alternate trend labels, compare unique alerts and lead times, monitor reliability by age, direction and volatility, and test the transition from monthly resets to continuous operation. One instrument, two test periods, overlapping rolling returns and a convention-defined target limit generalization. No claim about profitability, intent or exact reversal timing is supported.

For a future dashboard, expose timestamp, version, input freshness, state, z, age, supported continuation probabilities, quantile brackets, signed contributions and historical calibration with block intervals. Hide forecasts during sideways, gaps, stale data or unknown starts. Distinguish historical metric uncertainty from individual forecast uncertainty. Do not assign market confidence to a deterministic state. LangGraph should quote only versioned model output and link to the observed candle window and validation record, abstaining when unavailable. No application integration was performed.

## Reproduction

Use the project environment and [hybrid replay instructions](HYBRID_FORECASTING_REPORT.md) to regenerate pr07.csv through pr12.csv and the isolated XGBoost 3.1.3 dependency. No additional survival package is needed. From the repository root, with work set to that replay directory and libomp available as described there, run

```bash
export PYTHONPATH="$work/lib:$PWD/research/trend_intelligence"
export DYLD_LIBRARY_PATH="$PWD/.venv/lib/python3.13/site-packages/sklearn/.dylibs"
r=research/trend_intelligence
.venv/bin/python -m pytest -q "$r/test_research.py"
.venv/bin/python "$r/validate.py" "$work" validation
.venv/bin/python "$r/validate.py" "$work" test
.venv/bin/python "$r/forecast.py" "$work" 2026-12-21T23:00Z
```

[Research files](../research/trend_intelligence/) include coverage and sensitivity, monthly validation and test metrics, entry-only checks, pooled paired intervals, calibration bins, duration statistics and signed example contributions. In pooled.csv positive vsAge means lower loss than age KM. Positive vsSelected means lower loss than the selected logistic model. Five automated checks cover confirmation and reversals, boundary censoring, feature prefix invariance, unsupported quantiles and empirical survival.
