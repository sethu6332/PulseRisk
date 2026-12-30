"""Validated request and routing contracts for the unified assistant."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

AssistantRoute = Literal["general", "project", "market", "incident", "research"]
MarketToolName = Literal[
    "get_incidents",
    "get_incident_detail",
    "compare_incidents",
    "get_market_analytics",
    "get_alerts",
    "get_scores",
    "get_candles",
    "get_features",
    "get_overview",
    "get_system_health",
    "get_ingestion_health",
    "get_feature_health",
    "get_detector_health",
    "get_forecasting_health",
    "get_pipeline_health",
    "get_candle_count",
    "get_product_guide",
    "get_trend",
    "get_trend_history",
    "get_direction",
    "get_direction_accuracy",
]


class AssistantIntent(BaseModel):
    """Only approved routes and fixed, parameterized market tools are selectable."""

    model_config = ConfigDict(extra="forbid")

    route: AssistantRoute
    market_tool: MarketToolName | None = None
    symbol: str = Field(default="BTCUSDT", min_length=3, max_length=20)
    severity: Literal["medium", "high", "critical"] | None = None
    status: Literal["open", "acknowledged", "resolved"] | None = None
    since: datetime | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    limit: int = Field(default=20, ge=1, le=100)
    incident_id: int | None = Field(default=None, ge=1, lt=2**63)
    incident_ids: list[int] = Field(default_factory=list, max_length=10)
    alert_ids: list[int] = Field(default_factory=list, max_length=10)
    severities: list[Literal["medium", "high", "critical"]] = Field(
        default_factory=list, max_length=3
    )
    interval: str = Field(default="1m", pattern=r"^[1-9]\d{0,3}[mhdwM]$")
    previous: bool = False
    include_project: bool = False
    include_research: bool = False
    additional_tools: list[
        Literal[
            "get_scores",
            "get_candles",
            "get_features",
            "get_overview",
            "get_market_analytics",
            "get_alerts",
            "get_incidents",
        ]
    ] = Field(default_factory=list, max_length=3)
    query: str | None = Field(default=None, max_length=1200)

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not normalized.isalnum():
            raise ValueError("symbol must contain only letters and numbers.")
        return normalized

    @field_validator("incident_ids", "alert_ids")
    @classmethod
    def unique_incident_ids(cls, value: list[int]) -> list[int]:
        if len(value) != len(set(value)) or any(not 0 < item < 2**63 for item in value):
            raise ValueError("incident_ids must be unique positive integers.")
        return value

    @model_validator(mode="after")
    def validate_market_tool_contract(self):
        if self.route == "market" and self.market_tool is None:
            raise ValueError("A market route requires one approved market tool.")
        if self.route != "market" and self.market_tool is not None:
            raise ValueError("Market tools can only be selected for market routes.")
        if self.market_tool == "get_incident_detail" and self.incident_id is None:
            raise ValueError("get_incident_detail requires incident_id.")
        if (
            self.market_tool == "compare_incidents"
            and not 2 <= len(self.incident_ids) <= 10
        ):
            raise ValueError("compare_incidents requires two to ten incident IDs.")
        if self.start_time and self.end_time and self.start_time >= self.end_time:
            raise ValueError("start_time must be earlier than end_time.")
        return self

    @field_validator("since", "start_time", "end_time")
    @classmethod
    def require_aware_timestamps(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("timestamps must include a timezone.")
        return value


class CreateConversationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, max_length=120)


class AssistantChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: str = Field(min_length=36, max_length=36)
    message: str = Field(min_length=1, max_length=1200)

    @field_validator("message")
    @classmethod
    def strip_message(cls, value: str) -> str:
        result = value.strip()
        if not result:
            raise ValueError("message must not be empty.")
        return result
