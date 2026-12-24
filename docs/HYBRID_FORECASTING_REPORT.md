# PulseRisk 2.0 | Volatility forecasting benchmark

## Decision — SUPERVISED ONLY

Use **Model B, eight-feature ridge regression**, as the reference forecaster for forward validation. Keep Online Isolation Forest for surveillance and investigation. Exclude its scores from the default forecast inputs. No application changes were made.

Across 68,764 fresh forecast origins in November and December, ridge had the lowest pooled MAE and RMSE at every horizon. Relative to volatility persistence it reduced MAE by 14.62%, 12.76% and 11.20% at 5, 15 and 30 minutes. RMSE fell by 8.12%, 6.76% and 5.92%. All six paired intervals exclude zero. The pooled ranking does not establish that ridge beats every competitor in every period.

**Incremental value.** Adding both scores to XGBoost increased pooled MAE by 0.07%, 0.25% and 0.38%. Each paired interval includes zero. At 30 minutes the hybrid reduced November MAE by 0.96% but increased December MAE by 1.46%. November's 1.96% RMSE improvement at that horizon also reversed in December. A modest true benefit remains possible, especially at 30 minutes. No repeatable improvement cleared the practical threshold.

**Where the ranking changes.** Ridge won all three December MAE comparisons. November favored C at 5 minutes and D at 15 and 30. In the pooled high-volatility regime ridge led at all three horizons. In quiet markets D improved on C by about 1% at 15 and 30 minutes, yet simple persistence beat both at those horizons. Treat subgroup patterns as exploratory. Check quiet-market overprediction and underprediction separately before introducing any regime switch.

**Interpretation.** Hourly volatility accounted for 54–65% of absolute hybrid attribution. Raw score contributed 2.27–4.51% and rank 0.41–0.82%. The trees use these signals, but the paired results do not justify the extra state. The prior small linear gains do not establish added value for trees. This study did not retest a score-augmented ridge on the new months. That comparison and a longer locked forward study would be needed to generalize the decision beyond these four specifications. Both fresh periods are now consumed.

## Data and replication

The original [linear study](ANOMALY_PREDICTIVE_VALUE_REPORT.md) reproduced byte for byte against its saved output when rerunning `research/evaluate.py` on the cached July–October replay CSVs. The original A also used momentum. Here A is pure volatility persistence, and the expanding training set differs from the original fixed split. The old D was linear.

A read-only PostgreSQL check found 38,050 finalized BTCUSDT minute candles (Nov 23 18:30 to Dec 24 01:46 UTC), 11,008 feature records (Nov 23 19:31 to Dec 24 01:47) and 8,960 scores (Nov 25 05:39 to Dec 24 01:47). The prior audit found substantial gaps. To avoid stitching incompatible state, all runs use [Binance spot archives](https://data.binance.vision/?prefix=data/spot/monthly/klines/BTCUSDT/1m/) exclusively, with no local rows appended. The research directory contains the published archive digests in archives.txt.

July 1–December 21, 2026 covers 250,560 one-minute candles including the 21 daily December files. November and December were replayed from checksum-verified archives. The original four months were reused. Inputs use UTC minutes, with no internal gaps. July and August initialize the supervised models. September and October were seen in previous research and are retrospective. November and December are new model evaluation periods, though some dates overlap the operational database. December refits on July through November. Model settings stayed fixed across all four monthly fits.

## Forecasting protocol

For each completed minute t predict **10,000 × √Σ log(Pᵢ/Pᵢ₋₁)²** over the next 5, 15 or 30 closes starting at t+1. Units are basis points of cumulative realized volatility. Directly checked rolling labels against forward slices. No annualization. Each monthly replay uses 60 minutes of feature history, then 2,048 bootstrap vectors and 200 calibration scores. The last 30 origins are purged from every month for all horizons. Each fit verifies that the latest training label ends before the first test decision. The split timestamps and training-only volatility terciles are in folds.csv.

The production 61-candle transform supplies minute log return, 5/15/60-minute return standard deviations, hourly return, relative volume, volume imbalance and trade-count ratio. The original PySAD forest uses 100 trees, leaf limit 32, window 2,048 and seed 42. Each observation is scored before update. The replay takes the fraction of up to 1,000 **prior** scores below the current raw score before adding it. This stricter ordering differs slightly from live calibration. Monthly state resets and warmup exclusions apply equally to all models.

- A scales trailing hourly minute-return standard deviation by √h and 10,000. No fitting or stored model.
- B fits training-only standardization and ridge regression with penalty 1 on eight inputs. Maintain coefficients and scaler per horizon.
- C fits 160 squared-error histogram trees per horizon on the eight inputs, depth at most four, learning rate 0.05, minimum child weight 40 and L2 penalty 5. Maintain three boosters, feature schema and monthly retraining.
- D adds raw score and historical rank with the same tree parameters. It additionally requires aligned detector state, calibration history, cold-start handling and parity between replay and serving. Predictions from B–D are floored at zero. No hyperparameter search, early stopping or test-based selection of settings.

Positive gain is 100 × (1 − model error / reference error). The hybrid decision threshold was set before fitting at 1% MAE reduction over C, with repetition across fresh periods and consideration of RMSE. This is a research criterion, not an economic valuation. Brackets show paired pointwise 95% percentile intervals using 4,000 whole UTC-day bootstrap draws within each month. All models share resampled days. Errors are pooled by observation before taking RMSE. Regimes use training terciles of trailing hourly volatility. Intervals condition on fitted models and omit multi-day dependence and multiple-testing corrections. The two fresh windows are adjacent and cover only part of two months.

## Fresh holdouts pooled

| Minutes | Model | MAE | RMSE | MAE_gain_vs_A% | RMSE_gain_vs_A% |
|---|---|---|---|---|---|
| 5 | A | 7.315 [6.415, 8.326] | 12.872 [10.350, 15.374] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| 5 | B | 6.245 [5.499, 7.078] | 11.826 [9.595, 14.049] | 14.621 [13.448, 15.838] | 8.121 [6.757, 9.095] |
| 5 | C | 6.267 [5.445, 7.211] | 12.383 [9.553, 15.219] | 14.323 [11.985, 16.470] | 3.794 [0.230, 8.324] |
| 5 | D | 6.272 [5.450, 7.217] | 12.388 [9.547, 15.175] | 14.260 [12.181, 16.167] | 3.759 [0.537, 7.909] |
| 15 | A | 10.644 [9.232, 12.189] | 19.287 [15.227, 23.311] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| 15 | B | 9.286 [8.124, 10.579] | 17.985 [14.333, 21.627] | 12.760 [11.257, 14.155] | 6.755 [5.299, 8.019] |
| 15 | C | 9.501 [8.071, 11.141] | 19.378 [14.344, 24.321] | 10.739 [6.437, 14.398] | -0.469 [-5.569, 6.615] |
| 15 | D | 9.524 [8.068, 11.182] | 19.411 [14.326, 24.301] | 10.516 [6.557, 13.978] | -0.642 [-5.071, 6.322] |
| 30 | A | 14.212 [12.270, 16.393] | 25.795 [19.982, 31.533] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| 30 | B | 12.620 [10.892, 14.531] | 24.267 [18.913, 29.585] | 11.200 [9.577, 12.766] | 5.923 [4.272, 7.510] |
| 30 | C | 13.109 [10.915, 15.647] | 26.424 [19.053, 33.548] | 7.765 [2.629, 12.493] | -2.439 [-7.302, 5.461] |
| 30 | D | 13.159 [10.944, 15.746] | 26.488 [19.062, 33.552] | 7.410 [2.601, 12.188] | -2.687 [-7.027, 5.500] |

## Walk-forward results and volatility regimes

### MAE

| Month | Regime | Minutes | A | B | C | D | D_gain_vs_C% |
|---|---|---|---|---|---|---|---|
| 9 | all | 5 | 3.699 | 3.254 | 3.230 | 3.213 | 0.517 [0.366, 0.658] |
| 10 | all | 5 | 3.476 | 3.082 | 3.022 | 3.018 | 0.121 [0.031, 0.216] |
| 11 | all | 5 | 5.680 | 4.907 | 4.870 | 4.880 | -0.205 [-0.526, 0.072] |
| 12 | all | 5 | 9.708 | 8.205 | 8.313 | 8.310 | 0.038 [-1.084, 0.874] |
| fresh | all | 5 | 7.315 | 6.245 | 6.267 | 6.272 | -0.074 [-0.695, 0.395] |
| fresh | low | 5 | 2.049 | 2.189 | 2.021 | 2.014 | 0.362 [0.039, 0.671] |
| fresh | mid | 5 | 3.485 | 3.429 | 3.403 | 3.402 | 0.040 [-0.028, 0.103] |
| fresh | high | 5 | 8.352 | 7.020 | 7.064 | 7.070 | -0.093 [-0.783, 0.430] |
| 9 | all | 15 | 5.257 | 4.727 | 4.738 | 4.690 | 1.030 [0.665, 1.455] |
| 10 | all | 15 | 4.979 | 4.556 | 4.450 | 4.433 | 0.383 [0.206, 0.564] |
| 11 | all | 15 | 8.174 | 7.220 | 7.198 | 7.168 | 0.430 [-0.361, 1.220] |
| 12 | all | 15 | 14.260 | 12.311 | 12.872 | 12.976 | -0.806 [-3.291, 0.912] |
| fresh | all | 15 | 10.644 | 9.286 | 9.501 | 9.524 | -0.250 [-1.679, 0.775] |
| fresh | low | 15 | 3.139 | 3.607 | 3.224 | 3.192 | 1.004 [0.259, 1.823] |
| fresh | mid | 15 | 5.207 | 5.233 | 5.135 | 5.133 | 0.036 [-0.101, 0.176] |
| fresh | high | 15 | 12.118 | 10.391 | 10.702 | 10.734 | -0.300 [-1.848, 0.862] |
| 9 | all | 30 | 6.963 | 6.263 | 6.310 | 6.262 | 0.760 [0.320, 1.228] |
| 10 | all | 30 | 6.610 | 6.149 | 6.023 | 6.001 | 0.356 [0.079, 0.635] |
| 11 | all | 30 | 10.864 | 9.735 | 9.808 | 9.714 | 0.958 [-0.068, 1.957] |
| 12 | all | 30 | 19.116 | 16.845 | 17.942 | 18.204 | -1.461 [-4.939, 1.113] |
| fresh | all | 30 | 14.212 | 12.620 | 13.109 | 13.159 | -0.385 [-2.432, 1.118] |
| fresh | low | 30 | 4.997 | 5.831 | 5.105 | 5.051 | 1.060 [0.265, 2.154] |
| fresh | mid | 30 | 7.330 | 7.291 | 7.105 | 7.103 | 0.026 [-0.178, 0.247] |
| fresh | high | 30 | 16.060 | 14.028 | 14.718 | 14.785 | -0.454 [-2.699, 1.257] |

### RMSE

| Month | Regime | Minutes | A | B | C | D | D_gain_vs_C% |
|---|---|---|---|---|---|---|---|
| 9 | all | 5 | 5.783 | 5.273 | 5.216 | 5.217 | -0.030 [-0.280, 0.209] |
| 10 | all | 5 | 5.432 | 4.932 | 4.818 | 4.820 | -0.051 [-0.127, 0.039] |
| 11 | all | 5 | 9.127 | 8.470 | 8.443 | 8.412 | 0.363 [-0.062, 0.746] |
| 12 | all | 5 | 16.921 | 15.480 | 16.538 | 16.570 | -0.190 [-1.585, 0.606] |
| fresh | all | 5 | 12.872 | 11.826 | 12.383 | 12.388 | -0.037 [-0.980, 0.561] |
| fresh | low | 5 | 3.262 | 3.351 | 3.236 | 3.227 | 0.295 [0.154, 0.491] |
| fresh | mid | 5 | 6.883 | 6.965 | 6.902 | 6.900 | 0.029 [-0.001, 0.096] |
| fresh | high | 5 | 14.043 | 12.838 | 13.484 | 13.489 | -0.042 [-1.050, 0.585] |
| 9 | all | 15 | 8.572 | 7.828 | 7.907 | 7.887 | 0.258 [-0.476, 1.352] |
| 10 | all | 15 | 8.071 | 7.363 | 7.212 | 7.203 | 0.132 [-0.003, 0.262] |
| 11 | all | 15 | 13.549 | 12.715 | 12.829 | 12.649 | 1.402 [0.447, 2.331] |
| 12 | all | 15 | 25.455 | 23.672 | 26.161 | 26.349 | -0.721 [-3.380, 0.674] |
| fresh | all | 15 | 19.287 | 17.985 | 19.378 | 19.411 | -0.172 [-1.918, 0.924] |
| fresh | low | 15 | 7.802 | 7.821 | 7.686 | 7.667 | 0.252 [0.016, 1.546] |
| fresh | mid | 15 | 11.120 | 11.190 | 11.022 | 11.025 | -0.020 [-0.159, 0.068] |
| fresh | high | 15 | 20.910 | 19.402 | 21.026 | 21.064 | -0.184 [-2.086, 1.009] |
| 9 | all | 30 | 11.430 | 10.403 | 10.508 | 10.511 | -0.029 [-0.795, 1.179] |
| 10 | all | 30 | 10.738 | 9.779 | 9.651 | 9.634 | 0.176 [-0.058, 0.425] |
| 11 | all | 30 | 18.117 | 17.065 | 17.401 | 17.061 | 1.956 [0.778, 3.149] |
| 12 | all | 30 | 34.046 | 32.012 | 35.739 | 36.094 | -0.994 [-4.821, 1.047] |
| fresh | all | 30 | 25.795 | 24.267 | 26.424 | 26.488 | -0.242 [-2.710, 1.324] |
| fresh | low | 30 | 14.387 | 14.223 | 14.064 | 14.059 | 0.041 [-0.119, 1.847] |
| fresh | mid | 30 | 15.258 | 15.230 | 14.943 | 14.937 | 0.038 [-0.068, 0.120] |
| fresh | high | 30 | 27.808 | 26.048 | 28.575 | 28.649 | -0.260 [-2.968, 1.451] |

## Compute and attribution

| Minutes | Model | Fit_seconds | Batch_µs/row | Booster_KiB |
|---|---|---|---|---|
| 5 | A | 0.0000 | 0.0002 | — |
| 5 | B | 0.0098 | 0.0107 | — |
| 5 | C | 0.4545 | 0.6454 | 260.7 |
| 5 | D | 0.5129 | 0.6564 | 262.0 |
| 15 | A | 0.0000 | 0.0002 | — |
| 15 | B | 0.0087 | 0.0105 | — |
| 15 | C | 0.4491 | 0.6510 | 260.0 |
| 15 | D | 0.5093 | 0.6553 | 260.3 |
| 30 | A | 0.0000 | 0.0002 | — |
| 30 | B | 0.0091 | 0.0116 | — |
| 30 | C | 0.4537 | 0.6444 | 261.1 |
| 30 | D | 0.5256 | 0.6439 | 261.9 |

| Feature | D_5m% | D_15m% | D_30m% |
|---|---|---|---|
| log_return_1m | 1.57 | 1.00 | 0.81 |
| rank | 0.41 | 0.62 | 0.82 |
| raw | 2.27 | 3.64 | 4.51 |
| relative_volume_1m | 3.99 | 3.72 | 3.53 |
| return_1h | 5.47 | 4.72 | 4.22 |
| trade_count_ratio | 6.78 | 5.05 | 4.34 |
| volatility_15m | 18.88 | 13.74 | 10.80 |
| volatility_1h | 54.11 | 61.83 | 65.10 |
| volatility_5m | 4.75 | 4.10 | 4.23 |
| volume_imbalance_1m | 1.76 | 1.58 | 1.64 |

Costs are fresh-fold medians on this Mac with one thread, excluding data preparation. Inference is median batch time over five runs per fit. Booster size excludes Python overhead. A and B need no booster. Full November and December feature and detector replays took 110 and 80 seconds respectively, roughly 2.6 ms per input minute including I/O, warmup and shared feature work. This is not an isolated estimate of detector latency. A running surveillance service could share the score.

TreeSHAP values use XGBoost's exact contribution method on every tenth fresh origin, checking additivity before clipping. Percentages average each month's share of mean absolute attribution, excluding the intercept. Correlated features may share attribution. These are model explanations, not causal effects or evidence of incremental value.

## Reproduction and supporting files

[Research directory](../research/hybrid_forecasting/) contains configuration, archive checksums, split metadata, raw timings, TreeSHAP summaries and [full metrics](../research/hybrid_forecasting/metrics.csv) including per-fold and regime intervals. Run from the project root with the project environment (PySAD 0.8.0, pandas 3.1.2, NumPy 2.5.5, scikit-learn 1.9.1). Use a temporary XGBoost installation. On macOS the dynamic loader must find libomp, available here with scikit-learn.

```bash
set -e
work=$(mktemp -d)
r=research/hybrid_forecasting
.venv/bin/python -m pip install --no-deps --target "$work/lib" xgboost==3.1.3
.venv/bin/python "$r/download.py" "$work" --all > "$work/digests"
diff <(sort "$r/archives.txt") <(sort "$work/digests")
for m in 07 08 09 10 11 12; do
  src="$work/pr$m.zip"
  if [ "$m" = 12 ]; then src="$work/dec.csv"; fi
  .venv/bin/python research/replay_month.py "$src" "$work/pr$m.csv"
done
.venv/bin/python research/evaluate.py "$work"/pr{07,08,09,10}.csv > "$work/replication.md"
DYLD_LIBRARY_PATH="$PWD/.venv/lib/python3.13/site-packages/sklearn/.dylibs" PYTHONPATH="$work/lib" .venv/bin/python "$r/benchmark.py" "$work"
.venv/bin/python "$r/tables.py"
```
