from dataclasses import dataclass
from typing import Literal

Comparison = Literal["absolute_gte", "gte"]
DisplayUnit = Literal["signed_percent", "percent", "ratio", "multiple"]


@dataclass(frozen=True)
class FeatureThreshold:
    """Starter threshold rule for one persisted market feature."""

    key: str
    label: str
    description: str
    threshold: float
    comparison: Comparison
    unit: DisplayUnit
    threshold_label: str

    def is_triggered(self, value: float | None) -> bool:
        if value is None:
            return False

        numeric_value = float(value)
        if self.comparison == "absolute_gte":
            return abs(numeric_value) >= self.threshold

        return numeric_value >= self.threshold


# These are deliberately conservative starter rules, not statistically
# calibrated limits. Tune them against the symbol's historical distribution.
# All return and volatility thresholds are stored as decimal returns.
FEATURE_THRESHOLDS = (
    FeatureThreshold(
        key="log_return_1m",
        label="1-minute price move",
        description="Absolute logarithmic return over the latest finalized minute.",
        threshold=0.003,
        comparison="absolute_gte",
        unit="signed_percent",
        threshold_label="±0.30%",
    ),
    FeatureThreshold(
        key="return_1h",
        label="1-hour trend move",
        description="Absolute simple return across the trailing 60 minutes.",
        threshold=0.015,
        comparison="absolute_gte",
        unit="signed_percent",
        threshold_label="±1.50%",
    ),
    FeatureThreshold(
        key="volatility_5m",
        label="5-minute volatility",
        description="Standard deviation of the latest five 1-minute log returns.",
        threshold=0.0015,
        comparison="gte",
        unit="percent",
        threshold_label="≥0.15%",
    ),
    FeatureThreshold(
        key="volatility_15m",
        label="15-minute volatility",
        description="Standard deviation of the latest fifteen 1-minute log returns.",
        threshold=0.0012,
        comparison="gte",
        unit="percent",
        threshold_label="≥0.12%",
    ),
    FeatureThreshold(
        key="volatility_1h",
        label="1-hour volatility",
        description="Standard deviation of the latest sixty 1-minute log returns.",
        threshold=0.001,
        comparison="gte",
        unit="percent",
        threshold_label="≥0.10%",
    ),
    FeatureThreshold(
        key="relative_volume_1m",
        label="Relative volume",
        description="Latest minute base volume divided by its trailing baseline.",
        threshold=3.0,
        comparison="gte",
        unit="multiple",
        threshold_label="≥3.00×",
    ),
    FeatureThreshold(
        key="volume_imbalance_1m",
        label="Volume imbalance",
        description="Signed taker buy/sell volume imbalance for the latest minute.",
        threshold=0.60,
        comparison="absolute_gte",
        unit="ratio",
        threshold_label="±60%",
    ),
    FeatureThreshold(
        key="trade_count_ratio",
        label="Trade-count burst",
        description="Latest minute trade count divided by its trailing baseline.",
        threshold=2.5,
        comparison="gte",
        unit="multiple",
        threshold_label="≥2.50×",
    ),
)

FEATURE_THRESHOLDS_BY_KEY = {
    rule.key: rule for rule in FEATURE_THRESHOLDS
}
