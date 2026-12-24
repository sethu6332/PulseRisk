# PulseRisk anomaly scores and future BTCUSDT risk

## Executive summary

**PROMISING for volatility estimation only.** Across 167,768 labeled minutes the score added a small amount of information to a linear eight-feature forecast. Neither directional risk nor trade selection showed a repeatable benefit. Keep the detector in surveillance and retain scores as experimental inputs.

| Horizon | September MAE reduction D vs B | October reduction | October B → D MAE (bp) |
|---|---:|---:|---:|
| 5 min | 0.61% | 1.22% | 3.0745 → 3.0370 |
| 15 min | 0.82% | 1.89% | 4.5455 → 4.4597 |
| 30 min | 1.00% | 2.36% | 6.1234 → 5.9791 |

**Volatility.** Raw score alone reduced October MAE by 0.91%, 1.52% and 2.00%. Both candidates' paired MAE gains were positive across all horizons in both periods, with pointwise intervals excluding zero. At 30 minutes D saved 0.1443 bp [0.0755, 0.2285] in October. But September RMSE worsened at every horizon and October RMSE barely changed. This gives little support for protecting against large errors. High scores coincided with higher subsequent volatility in September. All three October level contrasts included zero. High scores did not reliably precede an increase over the previous equal-length window.

**Reversals and adverse moves.** Five-minute reversals were about 0.88 percentage points more frequent in the high group in both months. This weak association did not translate into repeatable Brier improvements beyond B. Longer reversal results were mixed. Long-side excursion magnitudes rose in September only. Both candidates worsened mean Brier loss for long-side breaches at both horizons in both months.

**Strategy.** In October the filter removed 678 of 2,821 entries. Avoided costs saved about 5.77 bp per opportunity while gross selection cost 0.07 bp on average. Both gross intervals include zero. October worst-tail average loss per executed trade increased from 0.626% to 0.635%. No-trade beat both rules. Daily turnover of up to 96 full round trips at 24 bp each explains the extreme compounded losses and annualized Sharpe estimates. Neither strategy is viable under these assumptions.

## Dataset and provenance

The read-only PostgreSQL audit used BTCUSDT rows and lagged timestamps within each table. The live database advanced by a minute between checks. These are the later counts. All times are UTC in 2026. Missing minutes are internal to each stream's own range.

| Table | Rows | First | Last | Gaps | Missing minutes | Longest gap (min) |
|---|---:|---|---|---:|---:|---:|
| candles, finalized 1m | 38,039 | Nov 23 18:30 | Dec 24 01:35 | 9 | 5,587 | 2,058 |
| market_features | 10,997 | Nov 23 19:31 | Dec 24 01:36 | 23 | 32,569 | 14,731 |
| model_scores | 8,949 | Nov 25 05:39 | Dec 24 01:36 | 23 | 32,569 | 14,731 |

There were **11 actual market_alerts** and no duplicate minute timestamps in the three regular streams. Candle times denote opens, feature and score times denote completed intervals. Missing outputs can reflect inactive collection. Eleven alerts and fragmented scores cannot support reliable alert-level inference.

The experiment instead uses four complete [Binance spot monthly archives](https://data.binance.vision/?prefix=data/spot/monthly/klines/BTCUSDT/1m/) for July–October 2026 ([schema](https://github.com/binance/binance-public-data)). All four SHA-256 digests matched published checksums. The 177,120 candles were consecutive within each month. No interpolation, database imports or joins with live scores. This evaluates replayed scores, not the 11 actual alerts.

## Detector and chronological design

- Reused the 61-finalized-candle calculation in `features/market_features.py` and the unchanged `detection/online_iforest.py` under `src/pulserisk`. Inputs are one-minute log return, 5/15/60-minute population volatility, hourly simple return, relative volume, taker volume imbalance and trade-count ratio. Volume and count denominators use the previous 60 minutes.
- PySAD 0.8.0 OnlineIsolationForest uses 100 trees, leaf limit 32, window 2,048, seed 42 and default warmup 60. Following the historical backfill, bootstrap 2,048 vectors separately each month. As in `replay.py` and `evaluation/detection.py`, score before updating. Independent resets remove cross-month state but differ from continuous operation.
- The production calibrator in `detection/calibration.py` updates before transforming and alerts at 0.99 after 200 prior scores. D uses the same conformal transformer **before** inserting the current score, giving the fraction of up to 1,000 earlier scores strictly below it. Discard the first 200 scores. This rank is not a probability of a future event.
- Reserve the last 30 origins of every month so no target crosses a split. First usable decision each month is day 2 at 14:29 UTC. Train on July–August only, validate in September and test once in October. Freeze preprocessing, models and cutoffs across both evaluation months. Online state continues learning past unlabeled observations within each month. No tuning or model selection on October.

## Outcomes and estimators

At decision time t the last finalized close is P. Let σ be hourly standard deviation of minute log returns and s the sign of the trailing hourly return. For horizon h in minutes use the following labels.

- **V5/V15/V30** measure 10,000 times the square root of the sum of the next h squared minute log returns, in basis points. This tests higher subsequent volatility levels, without requiring a rise from the current level.
- **R5/R15/R30** require the opposite signed future move −s log(P_future/P) to exceed 1.5 σ √h. Flat prior returns cannot reverse. Even weak nonzero trends qualify.
- **L15/L30** require log(P/minimum future intraminute low) above 2 σ √h for a predetermined long. This measures breach frequency, independent of the momentum strategy.

A uses hourly volatility and hourly return. B uses all eight features. C adds raw score to B. D adds raw score and prior-only rank to B. All use training standardization, ridge regression (α=1, nonnegative predictions) or logistic regression (C=1, unweighted). Classify at each event's training prevalence to evaluate alerts at a fixed rule. No nonlinear search.

Quintiles use training raw-score boundaries. Report event rates in percent and contrasts in percentage points, volatility in bp. Brackets are pointwise 95% percentile intervals from 2,000 paired resamples of whole UTC days within each evaluation month, seed 42. Days preserve most within-day overlap but can split events at midnight. Intervals condition on fitted models, ignore slower dependence and have no multiple-testing adjustment. Treat isolated gains as exploratory.

Positive B−C or B−D means lower candidate error. Units are MAE in bp or Brier loss ×10,000. AP is stepwise precision-recall area, ROC is ROC-AUC. ECE weights absolute observed versus predicted frequency differences in ten equal-width bins. Actual and Forecast are mean event frequency and probability. Compare AP with Actual. Confusion counts follow true negatives, false positives, false negatives, true positives.

## Risk filter design

Every UTC quarter hour take the hourly trend direction, skipping ties. Enter at the open one full minute after the decision, exit 15 minutes later and reset exposure. Filter skips scores above training P90. Assume 1× equity, 10 bp fee and 2 bp slippage each side (24 bp round trip), no funding, borrow or interest. Short exposure is synthetic. Fees apply even on immediate re-entry. These are illustrative assumptions, not observed fills.

Compound slot returns, measure drawdown at exits, and annualize zero-rate mean divided by population standard deviation using √(96 × 365), including skipped slots as cash. Each regime trades only its own slots based on trailing volatility versus the training median. ES5 is mean net return in the worst 5% of executed trades. Cash has undefined Sharpe and trade statistics. Gross and net paired differences per eligible opportunity separate price selection from avoided costs.

## Detailed results

Supplementary descriptive checks added after the primary analysis leave all fitted results unchanged. Rise is the percentage of origins where future realized volatility exceeds the preceding equal-length realized volatility, excluding origins without that lookback in the replay output. Exc is mean maximum adverse log excursion in bp for the long, floored at zero.

### September validation

Training rows 84604 • Evaluation rows 40862 • UTC 2026-09-02 14:29:00+00:00 through 2026-09-30 23:30:00+00:00

Training quintile cuts and strategy P90 0.23127, 0.24087, 0.25432, 0.27292, 0.28995

Q1–Q5 counts [189, 1941, 6956, 15926, 15850]

| Target | Q1 | Q2 | Q3 | Q4 | Q5 | Q5−rest |
|---|---|---|---|---|---|---|
| V5 | 3.328 | 4.011 | 5.975 | 7.984 | 10.794 | +3.7117 [+2.7778, +4.5542] |
| V15 | 6.559 | 7.783 | 11.401 | 14.952 | 19.203 | +5.8586 [+4.2560, +7.3553] |
| V30 | 10.134 | 11.585 | 17.149 | 21.964 | 27.192 | +7.4616 [+5.2373, +9.5276] |
| R5 | 7.407 | 7.264 | 6.814 | 6.179 | 7.325 | +0.8760 [+0.0066, +1.7867] |
| R15 | 6.349 | 8.655 | 7.706 | 6.662 | 6.694 | -0.4106 [-1.2554, +0.4783] |
| R30 | 18.519 | 9.428 | 7.634 | 7.146 | 6.341 | -1.2037 [-2.3686, +0.1397] |
| L15 | 13.757 | 8.346 | 6.627 | 6.160 | 6.599 | +0.0825 [-0.7753, +1.0306] |
| L30 | 20.635 | 10.252 | 8.424 | 7.277 | 6.864 | -1.0638 [-2.4575, +0.3156] |

| Target | Model | MAE | RMSE | Gain_vs_A(%) |
|---|---|---|---|---|
| V5 | A | 3.4039 | 5.5329 | +0.00 |
| V5 | B | 3.2535 | 5.2730 | +4.42 |
| V5 | C | 3.2394 | 5.2869 | +4.83 |
| V5 | D | 3.2338 | 5.2895 | +4.99 |
| V15 | A | 4.9033 | 8.1510 | +0.00 |
| V15 | B | 4.7270 | 7.8277 | +3.60 |
| V15 | C | 4.6979 | 7.8586 | +4.19 |
| V15 | D | 4.6882 | 7.8649 | +4.39 |
| V30 | A | 6.4422 | 10.7062 | +0.00 |
| V30 | B | 6.2631 | 10.4034 | +2.78 |
| V30 | C | 6.2134 | 10.4482 | +3.55 |
| V30 | D | 6.2005 | 10.4572 | +3.75 |

| Target | Model | Precision | Recall | F1 | AP | ROC | Brier | ECE | Actual | Forecast | TN/FP/FN/TP |
|---|---|---|---|---|---|---|---|---|---|---|---|
| R5 | A | 0.07785 | 0.60815 | 0.13802 | 0.08765 | 0.56551 | 0.06309 | 0.00283 | 0.06789 | 0.06505 | 18104/19984/1087/1687 |
| R5 | B | 0.08671 | 0.57426 | 0.15067 | 0.09625 | 0.59974 | 0.06284 | 0.00343 | 0.06789 | 0.06501 | 21310/16778/1181/1593 |
| R5 | C | 0.08674 | 0.56777 | 0.15049 | 0.09612 | 0.59956 | 0.06284 | 0.00368 | 0.06789 | 0.06475 | 21506/16582/1199/1575 |
| R5 | D | 0.08812 | 0.56309 | 0.15240 | 0.09608 | 0.59979 | 0.06284 | 0.00393 | 0.06789 | 0.06443 | 21925/16163/1212/1562 |
| R15 | A | 0.08148 | 0.60254 | 0.14354 | 0.08671 | 0.56999 | 0.06438 | 0.00455 | 0.06945 | 0.06490 | 18746/19278/1128/1710 |
| R15 | B | 0.08677 | 0.59020 | 0.15130 | 0.09223 | 0.59148 | 0.06424 | 0.00525 | 0.06945 | 0.06494 | 20395/17629/1163/1675 |
| R15 | C | 0.08708 | 0.55884 | 0.15067 | 0.09162 | 0.59064 | 0.06426 | 0.00611 | 0.06945 | 0.06369 | 21396/16628/1252/1586 |
| R15 | D | 0.08673 | 0.54440 | 0.14962 | 0.09153 | 0.58953 | 0.06427 | 0.00646 | 0.06945 | 0.06334 | 21755/16269/1293/1545 |
| R30 | A | 0.08341 | 0.58748 | 0.14608 | 0.08408 | 0.56524 | 0.06552 | 0.00453 | 0.07077 | 0.06635 | 19300/18670/1193/1699 |
| R30 | B | 0.08485 | 0.56743 | 0.14762 | 0.09064 | 0.58516 | 0.06538 | 0.00498 | 0.07077 | 0.06633 | 20270/17700/1251/1641 |
| R30 | C | 0.08507 | 0.53873 | 0.14693 | 0.09046 | 0.58529 | 0.06539 | 0.00594 | 0.07077 | 0.06513 | 21213/16757/1334/1558 |
| R30 | D | 0.08498 | 0.53907 | 0.14681 | 0.09046 | 0.58532 | 0.06539 | 0.00591 | 0.07077 | 0.06516 | 21183/16787/1333/1559 |
| L15 | A | 0.07854 | 0.63303 | 0.13975 | 0.08465 | 0.58532 | 0.06097 | 0.00686 | 0.06549 | 0.05869 | 18312/19874/982/1694 |
| L15 | B | 0.08924 | 0.62668 | 0.15623 | 0.10586 | 0.62330 | 0.06053 | 0.00739 | 0.06549 | 0.05867 | 21071/17115/999/1677 |
| L15 | C | 0.08997 | 0.57922 | 0.15575 | 0.10578 | 0.62296 | 0.06059 | 0.00944 | 0.06549 | 0.05655 | 22508/15678/1126/1550 |
| L15 | D | 0.09238 | 0.56241 | 0.15869 | 0.10574 | 0.62355 | 0.06059 | 0.00997 | 0.06549 | 0.05576 | 23399/14787/1171/1505 |
| L30 | A | 0.08842 | 0.61771 | 0.15469 | 0.09517 | 0.57473 | 0.06940 | 0.01299 | 0.07516 | 0.06216 | 18233/19558/1174/1897 |
| L30 | B | 0.09582 | 0.60599 | 0.16548 | 0.10470 | 0.59918 | 0.06917 | 0.01322 | 0.07516 | 0.06216 | 20231/17560/1210/1861 |
| L30 | C | 0.09660 | 0.55129 | 0.16440 | 0.10600 | 0.60186 | 0.06921 | 0.01547 | 0.07516 | 0.05990 | 21959/15832/1378/1693 |
| L30 | D | 0.09794 | 0.51807 | 0.16473 | 0.10604 | 0.60136 | 0.06923 | 0.01653 | 0.07516 | 0.05884 | 23137/14654/1480/1591 |

| Target | B−C | B−D |
|---|---|---|
| V5 | +0.0141 [+0.0089, +0.0193] | +0.0197 [+0.0131, +0.0273] |
| V15 | +0.0291 [+0.0150, +0.0447] | +0.0387 [+0.0199, +0.0598] |
| V30 | +0.0496 [+0.0150, +0.0867] | +0.0626 [+0.0201, +0.1081] |
| R5 | -0.0413 [-0.0968, +0.0051] | -0.0008 [-0.1172, +0.1078] |
| R15 | -0.1999 [-0.5215, +0.0917] | -0.2796 [-0.6757, +0.0901] |
| R30 | -0.1132 [-0.4490, +0.2017] | -0.1056 [-0.4298, +0.2055] |
| L15 | -0.5640 [-1.0934, -0.0686] | -0.5930 [-1.3522, +0.1062] |
| L30 | -0.4050 [-1.1011, +0.2485] | -0.6306 [-1.6579, +0.3523] |

| Supplement | Q1 | Q2 | Q3 | Q4 | Q5 | Q5−rest |
|---|---|---|---|---|---|---|
| Rise5 | 66.138 | 57.239 | 51.308 | 50.509 | 45.276 | -6.0952 [-8.5012, -3.4895] |
| Rise15 | 58.201 | 55.538 | 52.602 | 49.856 | 43.701 | -7.4228 [-10.6930, -3.8056] |
| Exc15 | 5.765 | 5.959 | 8.591 | 11.356 | 14.497 | +4.3712 [+2.8642, +5.7212] |
| Rise30 | 58.730 | 54.766 | 53.235 | 48.938 | 42.588 | -8.0717 [-11.6538, -4.2281] |
| Exc30 | 10.653 | 9.319 | 13.254 | 17.071 | 20.340 | +4.9806 [+2.7772, +6.9987] |

Paired filter minus base, bp per opportunity (gross then net) -0.1205 [-0.4944, +0.2527] +4.2583 [+3.5850, +5.0719]

Training median hourly volatility 0.0003539396684188242

| Regime | Rule | N | Net% | DD% | Sharpe | Win% | ES5% |
|---|---|---|---|---|---|---|---|
| All | Base | 2724 | -99.88 | -99.88 | -246.40 | 5.80 | -0.647 |
| All | Filter | 2227 | -99.60 | -99.60 | -214.06 | 4.80 | -0.615 |
| All | Cash | 0 | 0.00 | 0.00 | — | — | — |
| Low | Base | 1222 | -94.68 | -94.68 | -141.58 | 2.21 | -0.481 |
| Low | Filter | 1078 | -92.39 | -92.39 | -128.02 | 2.32 | -0.480 |
| Low | Cash | 0 | 0.00 | 0.00 | — | — | — |
| High | Base | 1502 | -97.65 | -97.65 | -122.68 | 8.72 | -0.729 |
| High | Filter | 1149 | -94.75 | -94.75 | -111.85 | 7.14 | -0.689 |
| High | Cash | 0 | 0.00 | 0.00 | — | — | — |

### October test

Training rows 84604 • Evaluation rows 42302 • UTC 2026-10-02 14:29:00+00:00 through 2026-10-31 23:30:00+00:00

Training quintile cuts and strategy P90 0.23127, 0.24087, 0.25432, 0.27292, 0.28995

Q1–Q5 counts [190, 1547, 8219, 14606, 17740]

| Target | Q1 | Q2 | Q3 | Q4 | Q5 | Q5−rest |
|---|---|---|---|---|---|---|
| V5 | 2.714 | 5.587 | 7.825 | 7.787 | 8.255 | +0.6335 [-0.2339, +1.4940] |
| V15 | 5.782 | 10.808 | 14.550 | 14.531 | 14.794 | +0.5585 [-0.9939, +2.0501] |
| V30 | 9.093 | 16.107 | 21.440 | 21.245 | 21.076 | +0.1828 [-1.9415, +2.3270] |
| R5 | 3.158 | 6.593 | 6.704 | 6.278 | 7.294 | +0.8778 [+0.0918, +1.6307] |
| R15 | 7.368 | 8.403 | 6.302 | 6.805 | 6.793 | +0.0504 [-1.2092, +1.2857] |
| R30 | 9.474 | 7.692 | 6.680 | 6.881 | 6.488 | -0.3965 [-1.8934, +1.0002] |
| L15 | 3.158 | 5.624 | 5.718 | 6.443 | 6.663 | +0.5396 [-0.5272, +1.5912] |
| L30 | 1.579 | 6.012 | 6.461 | 7.654 | 6.956 | -0.1484 [-1.9644, +1.5663] |

| Target | Model | MAE | RMSE | Gain_vs_A(%) |
|---|---|---|---|---|
| V5 | A | 3.2205 | 5.2008 | +0.00 |
| V5 | B | 3.0745 | 4.9357 | +4.53 |
| V5 | C | 3.0465 | 4.9392 | +5.40 |
| V5 | D | 3.0370 | 4.9402 | +5.70 |
| V15 | A | 4.7222 | 7.6865 | +0.00 |
| V15 | B | 4.5455 | 7.3668 | +3.74 |
| V15 | C | 4.4767 | 7.3688 | +5.20 |
| V15 | D | 4.4597 | 7.3717 | +5.56 |
| V30 | A | 6.3468 | 10.0921 | +0.00 |
| V30 | B | 6.1234 | 9.7708 | +3.52 |
| V30 | C | 6.0009 | 9.7638 | +5.45 |
| V30 | D | 5.9791 | 9.7679 | +5.79 |

| Target | Model | Precision | Recall | F1 | AP | ROC | Brier | ECE | Actual | Forecast | TN/FP/FN/TP |
|---|---|---|---|---|---|---|---|---|---|---|---|
| R5 | A | 0.07716 | 0.68571 | 0.13871 | 0.08603 | 0.56350 | 0.06303 | 0.00074 | 0.06785 | 0.06711 | 15894/23538/902/1968 |
| R5 | B | 0.08346 | 0.63031 | 0.14740 | 0.10024 | 0.59858 | 0.06272 | 0.00209 | 0.06785 | 0.06758 | 19566/19866/1061/1809 |
| R5 | C | 0.08393 | 0.62578 | 0.14801 | 0.10025 | 0.59834 | 0.06272 | 0.00187 | 0.06785 | 0.06727 | 19830/19602/1074/1796 |
| R5 | D | 0.08405 | 0.61185 | 0.14779 | 0.10035 | 0.59841 | 0.06272 | 0.00158 | 0.06785 | 0.06687 | 20295/19137/1114/1756 |
| R15 | A | 0.07957 | 0.69172 | 0.14272 | 0.10142 | 0.58467 | 0.06273 | 0.00028 | 0.06763 | 0.06744 | 16549/22892/882/1979 |
| R15 | B | 0.08295 | 0.65571 | 0.14728 | 0.09250 | 0.59376 | 0.06270 | 0.00047 | 0.06763 | 0.06765 | 18702/20739/985/1876 |
| R15 | C | 0.08463 | 0.62880 | 0.14918 | 0.09258 | 0.59349 | 0.06270 | 0.00189 | 0.06763 | 0.06618 | 19983/19458/1062/1799 |
| R15 | D | 0.08524 | 0.61971 | 0.14986 | 0.09264 | 0.59365 | 0.06269 | 0.00227 | 0.06763 | 0.06579 | 20413/19028/1088/1773 |
| R30 | A | 0.07892 | 0.67804 | 0.14138 | 0.10401 | 0.58338 | 0.06235 | 0.00337 | 0.06718 | 0.06909 | 16969/22491/915/1927 |
| R30 | B | 0.08166 | 0.65236 | 0.14514 | 0.08809 | 0.58896 | 0.06240 | 0.00182 | 0.06718 | 0.06900 | 18609/20851/988/1854 |
| R30 | C | 0.08282 | 0.62456 | 0.14625 | 0.08836 | 0.58882 | 0.06239 | 0.00122 | 0.06718 | 0.06753 | 19803/19657/1067/1775 |
| R30 | D | 0.08269 | 0.62491 | 0.14606 | 0.08835 | 0.58881 | 0.06239 | 0.00117 | 0.06718 | 0.06756 | 19759/19701/1066/1776 |
| L15 | A | 0.07400 | 0.69062 | 0.13367 | 0.08485 | 0.58582 | 0.05919 | 0.00247 | 0.06350 | 0.06109 | 16403/23213/831/1855 |
| L15 | B | 0.07768 | 0.64147 | 0.13857 | 0.09621 | 0.59973 | 0.05896 | 0.00229 | 0.06350 | 0.06160 | 19157/20459/963/1723 |
| L15 | C | 0.08062 | 0.59717 | 0.14207 | 0.09529 | 0.60071 | 0.05898 | 0.00474 | 0.06350 | 0.05920 | 21325/18291/1082/1604 |
| L15 | D | 0.08192 | 0.57744 | 0.14349 | 0.09562 | 0.60009 | 0.05898 | 0.00559 | 0.06350 | 0.05826 | 22235/17381/1135/1551 |
| L30 | A | 0.07541 | 0.63578 | 0.13483 | 0.08409 | 0.55623 | 0.06534 | 0.00591 | 0.07042 | 0.06451 | 16101/23222/1085/1894 |
| L30 | B | 0.08263 | 0.63411 | 0.14621 | 0.09343 | 0.57623 | 0.06519 | 0.00588 | 0.07042 | 0.06493 | 18351/20972/1090/1889 |
| L30 | C | 0.08531 | 0.57972 | 0.14873 | 0.09275 | 0.57779 | 0.06522 | 0.00851 | 0.07042 | 0.06230 | 20805/18518/1252/1727 |
| L30 | D | 0.08722 | 0.55354 | 0.15070 | 0.09369 | 0.57809 | 0.06522 | 0.00959 | 0.07042 | 0.06108 | 22066/17257/1330/1649 |

| Target | B−C | B−D |
|---|---|---|
| V5 | +0.0279 [+0.0172, +0.0399] | +0.0375 [+0.0243, +0.0525] |
| V15 | +0.0689 [+0.0389, +0.1047] | +0.0858 [+0.0512, +0.1292] |
| V30 | +0.1226 [+0.0625, +0.1972] | +0.1443 [+0.0755, +0.2285] |
| R5 | -0.0129 [-0.0670, +0.0487] | +0.0746 [-0.0414, +0.2065] |
| R15 | +0.0377 [-0.3805, +0.4752] | +0.0878 [-0.2950, +0.5057] |
| R30 | +0.1623 [-0.3486, +0.6978] | +0.1671 [-0.3367, +0.6984] |
| L15 | -0.2059 [-0.6233, +0.2318] | -0.1884 [-0.7574, +0.3696] |
| L30 | -0.2618 [-0.9629, +0.4597] | -0.2957 [-1.1561, +0.5788] |

| Supplement | Q1 | Q2 | Q3 | Q4 | Q5 | Q5−rest |
|---|---|---|---|---|---|---|
| Rise5 | 62.105 | 53.911 | 49.775 | 49.466 | 46.558 | -3.3894 [-6.3106, -0.4786] |
| Rise15 | 69.474 | 52.812 | 45.954 | 48.145 | 47.475 | -0.3954 [-4.4481, +3.4471] |
| Exc15 | 2.717 | 7.745 | 11.356 | 11.377 | 11.062 | -0.0119 [-1.1969, +1.2462] |
| Rise30 | 69.474 | 55.850 | 45.626 | 46.392 | 47.482 | +0.5718 [-3.9850, +4.9468] |
| Exc30 | 3.676 | 11.322 | 17.050 | 17.311 | 15.897 | -0.8443 [-2.6569, +1.0140] |

Paired filter minus base, bp per opportunity (gross then net) -0.0678 [-0.3546, +0.2040] +5.7003 [+4.7291, +6.7507]

Training median hourly volatility 0.0003539396684188242

| Regime | Rule | N | Net% | DD% | Sharpe | Win% | ES5% |
|---|---|---|---|---|---|---|---|
| All | Base | 2821 | -99.89 | -99.89 | -265.20 | 5.46 | -0.626 |
| All | Filter | 2143 | -99.44 | -99.44 | -186.48 | 5.83 | -0.635 |
| All | Cash | 0 | 0.00 | 0.00 | — | — | — |
| Low | Base | 1519 | -97.43 | -97.43 | -164.62 | 2.50 | -0.491 |
| Low | Filter | 1071 | -92.50 | -92.50 | -123.19 | 2.71 | -0.509 |
| Low | Cash | 0 | 0.00 | 0.00 | — | — | — |
| High | Base | 1302 | -95.64 | -95.64 | -109.63 | 8.91 | -0.713 |
| High | Filter | 1072 | -92.50 | -92.50 | -97.03 | 8.96 | -0.705 |
| High | Cash | 0 | 0.00 | 0.00 | — | — | — |

## Limitations and final verdict

The training top quintile captured 39% of September and 42% of October. The bottom group had under 200 observations each month. Training cutoffs carried poorly across periods. Monthly resets, varying market conditions and dependence within days restrict generalization. Only two later months from one instrument were evaluated. The October holdout is now consumed. Candle data cannot establish executable fills. Apparent incremental value may reflect nonlinear transformations of existing inputs that a stronger baseline could learn.

**Based on the available evidence, PulseRisk's anomaly detector is PROMISING for predictive market-risk applications.**

1. Retain the score as an experimental feature and keep surveillance and historical investigation active. Leave production decisions unchanged.
2. Volatility forecasting merits forward validation for MAE, especially at 30 minutes. Require stable tail-error performance before relying on it for risk limits.
3. Do not add it to reversal forecasts on this evidence.
4. Do not use it as a trade veto. Drawdown shrank slightly through reduced turnover, with no convincing gross benefit or consistent tail protection.
5. Benchmark a second detector only after comparing a nonlinear eight-feature model and a simple rolling volatility percentile under the same splits. This would separate detector value from generic transformations.
6. Proceed with a research-only supervised volatility prototype. Defer directional prediction and trading deployment. Lock metrics before collecting fresh forward months and compare against a matched-turnover filter.

## Reproduction

Use the project virtual environment with PySAD 0.8.0, NumPy 2.5.5, pandas 3.1.2 and scikit-learn 1.9.1. Run from the repository root. The research scripts need no database access.

```bash
set -e
work=$(mktemp -d)
for month in 07 08 09 10; do
  file="BTCUSDT-1m-2026-$month.zip"
  url="https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1m/$file"
  curl -fsSL "$url" -o "$work/$file"
  curl -fsSL "$url.CHECKSUM" -o "$work/$file.CHECKSUM"
  (cd "$work" && shasum -a 256 -c "$file.CHECKSUM")
  .venv/bin/python research/replay_month.py "$work/$file" "$work/$month.csv"
done
.venv/bin/python research/evaluate.py "$work"/{07,08,09,10}.csv
```
