import logging
import os
import time
import uuid
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy import and_, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.analytics.market_analytics import (
    get_market_analytics_peaks,
    get_market_analytics_summary,
    get_market_incident_outcome_analytics,
    validate_analytics_window,
)
from pulserisk.analytics.schemas import (
    MarketAnalyticsPeaks,
    MarketAnalyticsSummary,
    MarketIncidentOutcomeAnalytics,
)
from pulserisk.assistant.routes import router as assistant_router
from pulserisk.config import get_database_url_for_psycopg
from pulserisk.detection.incident_service import (
    refresh_market_incident_outcomes,
    sync_market_incidents,
)
from pulserisk.evaluation.security import (
    authenticate_trusted_proxy,
    is_admin_path,
    validate_production_auth_config,
)
from pulserisk.features.thresholds import (
    FEATURE_THRESHOLDS,
    FEATURE_THRESHOLDS_BY_KEY,
)
from pulserisk.ingestion.ticker import LivePriceCache
from pulserisk.investigation.evidence import (
    IncidentNotFoundError,
    load_incident_evidence,
)
from pulserisk.investigation.graph import (
    InvalidEvidenceReferenceError,
    run_investigation,
)
from pulserisk.investigation.llm import (
    GroqChatClient,
    GroqConfigurationError,
    GroqProviderError,
)
from pulserisk.investigation.schemas import (
    InvestigationRequest,
    InvestigationResponse,
)
from pulserisk.monitoring import (
    MonitoringAlreadyRunning,
    MonitoringLifecycleController,
)
from pulserisk.retrieval.embeddings import (
    EmbeddingProvider,
    EmbeddingProviderError,
    OllamaEmbeddingProvider,
)
from pulserisk.retrieval.hybrid import hybrid_historical_search
from pulserisk.retrieval.schemas import HybridRetrievalResponse
from pulserisk.runtime.logging import configure_error_reporting, configure_logging
from pulserisk.runtime.rate_limit import SlidingWindowRateLimiter
from pulserisk.storage.alert_repository import (
    acknowledge_alert,
    get_alert,
    resolve_alert,
)
from pulserisk.storage.database import close_database, get_session
from pulserisk.storage.incident_repository import (
    get_market_incident,
    list_incident_alerts,
    list_market_incidents,
)
from pulserisk.storage.models import (
    Candle,
    MarketAlertRecord,
    MarketFeatureRecord,
    ModelScoreRecord,
    RawTrade,
)
from pulserisk.trends.routes import router as trend_router

configure_logging()
configure_error_reporting()
LIVE_PRICE_CACHE = LivePriceCache()
logger = logging.getLogger(__name__)
rate_limiter = SlidingWindowRateLimiter(
    max_requests=int(os.getenv("PULSERISK_RATE_LIMIT_REQUESTS", "240")),
    window_seconds=float(os.getenv("PULSERISK_RATE_LIMIT_WINDOW_SECONDS", "60")),
)


@asynccontextmanager
async def lifespan(application: FastAPI):
    validate_production_auth_config(os.environ)
    logger.info("application_starting", extra={"event": "application_starting"})
    # Strict checkpoint deserialization and durable PostgreSQL conversation memory.
    os.environ.setdefault("LANGGRAPH_STRICT_MSGPACK", "true")
    async with AsyncExitStack() as stack:
        postgres_uri = get_database_url_for_psycopg().render_as_string(
            hide_password=False
        )
        checkpointer = await stack.enter_async_context(
            AsyncPostgresSaver.from_conn_string(postgres_uri)
        )
        await checkpointer.setup()
        application.state.assistant_checkpointer = checkpointer

        # Monitoring remains manually controlled and never auto-starts.
        controller = MonitoringLifecycleController(price_cache=LIVE_PRICE_CACHE)
        application.state.monitoring_controller = controller
        try:
            yield
        finally:
            logger.info(
                "application_shutdown_started",
                extra={"event": "shutdown_started"},
            )
            try:
                await controller.stop()
            finally:
                await close_database()
                logger.info(
                    "application_shutdown_complete",
                    extra={"event": "shutdown_complete"},
                )


app = FastAPI(
    title="PulseRisk API",
    description="Real-time cryptocurrency market intelligence API.",
    version="2.1.0",
    lifespan=lifespan,
)

cors_origins = [
    origin.strip().rstrip("/")
    for origin in os.getenv("PULSERISK_CORS_ORIGINS", "").split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)



@app.middleware("http")
async def enforce_rate_limit(request: Request, call_next):
    """Apply a bounded per-principal sliding-window API limit."""
    if request.method == "OPTIONS" or request.url.path == "/api/health/live":
        return await call_next(request)
    principal = getattr(request.state, "principal", None)
    client_host = request.client.host if request.client else "unknown"
    allowed, retry_after = rate_limiter.allow(str(principal or client_host))
    if not allowed:
        return JSONResponse(
            status_code=429,
            content={"detail": "Rate limit exceeded. Retry shortly."},
            headers={"Retry-After": str(retry_after)},
        )
    return await call_next(request)


@app.middleware("http")
async def enforce_production_auth(request: Request, call_next):
    """Require a trusted reverse-proxy identity in production.

    The proxy must strip caller-supplied X-PulseRisk-* headers and inject its
    own identity and shared-secret headers on every request.
    """
    if (
        os.getenv("PULSERISK_ENV", "development").strip().lower() == "production"
        and request.method != "OPTIONS"
        and request.url.path not in {"/api/health/live", "/api/health/ready"}
    ):
        principal, role = authenticate_trusted_proxy(request.headers, os.environ)
        if principal is None:
            from fastapi.responses import JSONResponse

            return JSONResponse(
                status_code=401,
                content={"detail": "Authenticated reverse-proxy identity required."},
            )
        if is_admin_path(request.url.path) and role != "admin":
            from fastapi.responses import JSONResponse

            return JSONResponse(
                status_code=403,
                content={"detail": "Administrative role required."},
            )
        request.state.principal = principal
    return await call_next(request)


@app.middleware("http")
async def structured_request_logging(request: Request, call_next):
    """Log safe request metadata without query strings, cookies or auth headers."""
    request_id = uuid.uuid4().hex
    started = time.monotonic()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    except Exception as exc:
        logger.error(
            "http_request_failed",
            extra={
                "event": "http_request_failed",
                "request_id": request_id,
                "http_method": request.method,
                "path": request.url.path,
                "status_code": status_code,
                "duration_ms": round((time.monotonic() - started) * 1000, 3),
                "error_type": type(exc).__name__,
            },
        )
        raise
    finally:
        logger.info(
            "http_request_completed",
            extra={
                "event": "http_request_completed",
                "request_id": request_id,
                "http_method": request.method,
                "path": request.url.path,
                "status_code": status_code,
                "duration_ms": round((time.monotonic() - started) * 1000, 3),
            },
        )


def _monitoring_controller(request: Request) -> MonitoringLifecycleController:
    controller = getattr(request.app.state, "monitoring_controller", None)
    if controller is None:
        raise HTTPException(
            status_code=503,
            detail="Monitoring controller is not initialized.",
        )
    return controller


@app.get("/api/system/status")
async def monitoring_system_status(request: Request):
    """Return the monitoring session and its individual worker states."""
    return _monitoring_controller(request).status()


MonitoringWorker = Literal[
    "kline_ingestion", "feature_processing", "anomaly_detection", "live_price_ticker"
]


@app.post("/api/system/start")
async def start_monitoring_system(
    request: Request, worker: MonitoringWorker | None = None
):
    """Start a new session without replaying downtime between sessions."""
    controller = _monitoring_controller(request)
    try:
        return await controller.start(worker)
    except MonitoringAlreadyRunning as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Could not start PulseRisk monitoring.")
        raise HTTPException(
            status_code=503,
            detail="Monitoring could not be started. Check the API logs.",
        ) from exc


@app.post("/api/system/stop")
async def stop_monitoring_system(
    request: Request, worker: MonitoringWorker | None = None
):
    """Stop one selected worker or all monitoring workers."""
    return await _monitoring_controller(request).stop(worker)


@app.get("/api/health/live")
async def health_live():
    """Process liveness; deliberately does not depend on PostgreSQL."""
    return {"status": "alive"}


@app.get("/api/health/ready")
async def health_ready(
    session: Annotated[AsyncSession, Depends(get_session)],
):
    """Readiness check with a minimal database probe and no internal diagnostics."""
    try:
        await session.execute(text("SELECT 1"))
    except Exception as exc:
        logger.warning(
            "readiness_database_check_failed",
            extra={
                "event": "readiness_database_check_failed",
                "error_type": type(exc).__name__,
            },
        )
        raise HTTPException(status_code=503, detail="Service is not ready.") from exc
    return {"status": "ready", "components": {"database": "ok"}}


@app.get("/api/health")
async def health(
    session: Annotated[AsyncSession, Depends(get_session)],
):
    await session.execute(text("SELECT 1"))
    return {"status": "ok", "database": "connected"}


@app.get("/api/markets/{symbol}/overview")
async def market_overview(
    symbol: str,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    symbol = symbol.upper()

    latest_candle = await session.scalar(
        select(Candle)
        .where(
            Candle.symbol == symbol,
            Candle.interval == "1m",
            Candle.is_finalized.is_(True),
        )
        .order_by(Candle.open_time.desc())
        .limit(1)
    )

    latest_price_candle = await session.scalar(
        select(Candle)
        .where(
            Candle.exchange == "binance",
            Candle.market_type == "spot",
            Candle.symbol == symbol,
            Candle.interval == "1m",
        )
        .order_by(Candle.open_time.desc())
        .limit(1)
    )

    latest_feature = await session.scalar(
        select(MarketFeatureRecord)
        .where(MarketFeatureRecord.symbol == symbol)
        .order_by(MarketFeatureRecord.feature_time.desc())
        .limit(1)
    )

    latest_score = await session.scalar(
        select(ModelScoreRecord)
        .where(
            ModelScoreRecord.symbol == symbol,
            ModelScoreRecord.model_name == "online_iforest",
            ModelScoreRecord.model_version == "1.0",
        )
        .order_by(ModelScoreRecord.feature_time.desc())
        .limit(1)
    )

    live_price = LIVE_PRICE_CACHE.get_fresh(symbol)
    latest_trade = None

    # Only query the legacy raw_trades table if neither live ticker nor
    # persisted Kline data is available.
    if live_price is None and latest_price_candle is None:
        latest_trade = await session.scalar(
            select(RawTrade)
            .where(RawTrade.symbol == symbol)
            .order_by(RawTrade.trade_time.desc(), RawTrade.id.desc())
            .limit(1)
        )

    open_alerts = await session.scalar(
        select(func.count())
        .select_from(MarketAlertRecord)
        .where(
            MarketAlertRecord.symbol == symbol,
            MarketAlertRecord.status == "open",
        )
    )

    # Prefer the 1-second Binance ticker, then persisted Klines and
    # finally the original raw-trade fallback.
    if live_price is not None:
        latest_price = float(live_price.price)
        latest_price_time = live_price.event_time
        latest_price_source = "binance_ticker"
        latest_price_quantity = None
        latest_price_side = None
    elif latest_price_candle is not None:
        latest_price = float(latest_price_candle.close)
        latest_price_time = (
            latest_price_candle.close_time
            if latest_price_candle.is_finalized
            else latest_price_candle.open_time
        )
        latest_price_source = "kline"
        latest_price_quantity = None
        latest_price_side = None
    elif latest_trade is not None:
        latest_price = float(latest_trade.price)
        latest_price_time = latest_trade.trade_time
        latest_price_source = "raw_trade"
        latest_price_quantity = float(latest_trade.quantity)
        latest_price_side = latest_trade.aggressor_side
    else:
        latest_price = None
        latest_price_time = None
        latest_price_source = None
        latest_price_quantity = None
        latest_price_side = None

    return {
        "symbol": symbol,
        "latest_trade_time": latest_price_time,
        "latest_trade_price": latest_price,
        "latest_trade_quantity": latest_price_quantity,
        "latest_trade_side": latest_price_side,
        "latest_price_source": latest_price_source,
        "latest_candle": (
            {
                "open_time": latest_candle.open_time,
                "open": float(latest_candle.open),
                "high": float(latest_candle.high),
                "low": float(latest_candle.low),
                "close": float(latest_candle.close),
                "volume": float(latest_candle.volume),
            }
            if latest_candle
            else None
        ),
        "features": (
            {
                "feature_time": latest_feature.feature_time,
                "return_1h": latest_feature.return_1h,
                "volatility_5m": latest_feature.volatility_5m,
                "relative_volume_1m": latest_feature.relative_volume_1m,
                "volume_imbalance_1m": (latest_feature.volume_imbalance_1m),
                "trade_count_ratio": latest_feature.trade_count_ratio,
            }
            if latest_feature
            else None
        ),
        "latest_score": (
            {
                "feature_time": latest_score.feature_time,
                "score": latest_score.score,
                "samples_seen": latest_score.samples_seen,
            }
            if latest_score
            else None
        ),
        "open_alert_count": open_alerts or 0,
    }


@app.get("/api/markets/{symbol}/candles")
async def market_candles(
    symbol: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    interval: Annotated[Literal["1m", "5m", "15m", "1h"], Query()] = "1m",
    limit: Annotated[int, Query(ge=1, le=20000)] = 180,
):
    symbol = symbol.upper()

    statement = (
        select(Candle)
        .where(
            Candle.symbol == symbol,
            Candle.interval == interval,
            Candle.is_finalized.is_(True),
        )
        .order_by(Candle.open_time.desc())
        .limit(limit)
    )

    rows = list((await session.scalars(statement)).all())
    rows.reverse()

    return {
        "symbol": symbol,
        "interval": interval,
        "candles": [
            {
                "open_time": row.open_time,
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
                "volume": float(row.volume),
                "trade_count": row.trade_count,
            }
            for row in rows
        ],
    }


@app.get("/api/markets/{symbol}/features")
async def market_features(
    symbol: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    window: Annotated[Literal["6h", "24h", "3d", "7d"], Query()] = "24h",
    feature: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
):
    """Return feature threshold summaries and price-linked trigger history."""
    symbol = symbol.upper()

    if feature is not None and feature not in FEATURE_THRESHOLDS_BY_KEY:
        raise HTTPException(status_code=400, detail="Unknown market feature.")

    window_durations = {
        "6h": timedelta(hours=6),
        "24h": timedelta(hours=24),
        "3d": timedelta(days=3),
        "7d": timedelta(days=7),
    }

    now = datetime.now(UTC)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    window_start = now - window_durations[window]
    data_start = min(today_start, window_start)

    # Feature timestamps are candle open_time + one minute. Join against
    # that exact minute so each trigger carries its source candle prices.
    statement = (
        select(MarketFeatureRecord, Candle)
        .join(
            Candle,
            and_(
                Candle.exchange == MarketFeatureRecord.exchange,
                Candle.market_type == MarketFeatureRecord.market_type,
                Candle.symbol == MarketFeatureRecord.symbol,
                Candle.interval == "1m",
                Candle.is_finalized.is_(True),
                Candle.open_time
                == MarketFeatureRecord.feature_time - timedelta(minutes=1),
            ),
        )
        .where(
            MarketFeatureRecord.exchange == "binance",
            MarketFeatureRecord.market_type == "spot",
            MarketFeatureRecord.symbol == symbol,
            MarketFeatureRecord.feature_version == "v1",
            MarketFeatureRecord.feature_time >= data_start,
            MarketFeatureRecord.feature_time <= now,
        )
        .order_by(MarketFeatureRecord.feature_time.desc())
        .limit(20000)
    )

    joined_rows = list((await session.execute(statement)).all())
    latest_pair = joined_rows[0] if joined_rows else None

    summaries = []
    for rule in FEATURE_THRESHOLDS:
        latest_value = (
            float(getattr(latest_pair[0], rule.key))
            if latest_pair is not None
            else None
        )
        triggered_today = 0
        triggered_in_window = 0

        for feature_row, _candle_row in joined_rows:
            value = getattr(feature_row, rule.key)
            if not rule.is_triggered(value):
                continue

            if feature_row.feature_time >= today_start:
                triggered_today += 1
            if feature_row.feature_time >= window_start:
                triggered_in_window += 1

        summaries.append(
            {
                "key": rule.key,
                "label": rule.label,
                "description": rule.description,
                "threshold": rule.threshold,
                "comparison": rule.comparison,
                "threshold_label": rule.threshold_label,
                "unit": rule.unit,
                "latest_value": latest_value,
                "latest_feature_time": (
                    latest_pair[0].feature_time
                    if latest_pair is not None
                    else None
                ),
                "latest_price": (
                    float(latest_pair[1].close)
                    if latest_pair is not None
                    else None
                ),
                "latest_triggered": rule.is_triggered(latest_value),
                "triggered_today": triggered_today,
                "triggered_in_window": triggered_in_window,
            }
        )

    history = []
    history_count = 0
    if feature is not None:
        selected_rule = FEATURE_THRESHOLDS_BY_KEY[feature]
        triggered_rows = [
            (feature_row, candle_row)
            for feature_row, candle_row in joined_rows
            if (
                feature_row.feature_time >= window_start
                and selected_rule.is_triggered(
                    getattr(feature_row, selected_rule.key)
                )
            )
        ]
        history_count = len(triggered_rows)

        history = [
            {
                "feature_time": feature_row.feature_time,
                "candle_open_time": candle_row.open_time,
                "feature_value": float(
                    getattr(feature_row, selected_rule.key)
                ),
                "price": float(candle_row.close),
                "high": float(candle_row.high),
                "low": float(candle_row.low),
            }
            for feature_row, candle_row in triggered_rows[:limit]
        ]

    return {
        "symbol": symbol,
        "window": window,
        "timezone": "UTC",
        "as_of": now,
        "today_start": today_start,
        "window_start": window_start,
        "selected_feature": feature,
        "features": summaries,
        "history_count": history_count,
        "history_truncated": history_count > limit,
        "history": history,
        "records_truncated": len(joined_rows) == 20000,
    }


@app.get("/api/markets/{symbol}/scores")
async def market_scores(
    symbol: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=20000)] = 120,
):
    statement = (
        select(ModelScoreRecord)
        .where(
            ModelScoreRecord.symbol == symbol.upper(),
            ModelScoreRecord.model_name == "online_iforest",
            ModelScoreRecord.model_version == "1.0",
        )
        .order_by(ModelScoreRecord.feature_time.desc())
        .limit(limit)
    )

    rows = list((await session.scalars(statement)).all())
    rows.reverse()

    return {
        "symbol": symbol.upper(),
        "scores": [
            {
                "feature_time": row.feature_time,
                "score": row.score,
                "samples_seen": row.samples_seen,
            }
            for row in rows
        ],
    }


@app.get("/api/markets/{symbol}/alerts")
async def market_alerts(
    symbol: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    status: Annotated[
        Literal["open", "acknowledged", "resolved"] | None, Query()
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 30,
):
    statement = select(MarketAlertRecord).where(
        MarketAlertRecord.symbol == symbol.upper()
    )

    if status:
        statement = statement.where(MarketAlertRecord.status == status)

    statement = statement.order_by(MarketAlertRecord.created_at.desc()).limit(limit)

    rows = list((await session.scalars(statement)).all())

    return {
        "symbol": symbol.upper(),
        "alerts": [
            {
                "id": row.id,
                "incident_id": getattr(row, "incident_id", None),
                "feature_time": row.feature_time,
                "created_at": row.created_at,
                "calibrated_score": row.calibrated_score,
                "severity": row.severity,
                "status": row.status,
                "acknowledged_at": row.acknowledged_at,
                "resolved_at": row.resolved_at,
                "evidence": row.evidence,
            }
            for row in rows
        ],
    }


def _serialize_alert(row: MarketAlertRecord) -> dict:
    """Serialize an alert and its preserved lifecycle timestamps."""
    return {
        "id": row.id,
        "incident_id": getattr(row, "incident_id", None),
        "symbol": row.symbol,
        "feature_time": row.feature_time,
        "created_at": row.created_at,
        "calibrated_score": row.calibrated_score,
        "severity": row.severity,
        "status": row.status,
        "acknowledged_at": row.acknowledged_at,
        "resolved_at": row.resolved_at,
        "evidence": row.evidence,
    }


async def _transition_market_alert(
    symbol: str,
    alert_id: int,
    session: AsyncSession,
    transition,
    *,
    conflict_detail: str,
) -> dict:
    """Apply an atomic alert status transition and commit its timestamps."""
    async with session.begin():
        alert = await get_alert(session, alert_id)
        if alert is None or alert.symbol.upper() != symbol.upper():
            raise HTTPException(status_code=404, detail="Alert not found.")

        changed = await transition(session, alert_id)
        if not changed:
            raise HTTPException(status_code=409, detail=conflict_detail)

        # The repository helper performs a SQL UPDATE. Refresh the already
        # loaded ORM object so the response contains the committed timestamps.
        await session.refresh(alert)
        response = _serialize_alert(alert)

    return response


@app.post("/api/markets/{symbol}/alerts/{alert_id}/acknowledge")
async def acknowledge_market_alert(
    symbol: str,
    alert_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    """Acknowledge an open alert."""
    return await _transition_market_alert(
        symbol,
        alert_id,
        session,
        acknowledge_alert,
        conflict_detail="Alert can only be acknowledged while its status is 'open'.",
    )


@app.post("/api/markets/{symbol}/alerts/{alert_id}/resolve")
async def resolve_market_alert(
    symbol: str,
    alert_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    """Resolve an open or acknowledged alert."""
    return await _transition_market_alert(
        symbol,
        alert_id,
        session,
        resolve_alert,
        conflict_detail=(
            "Alert can only be resolved while its status is 'open' or "
            "'acknowledged'."
        ),
    )


def get_retrieval_embedding_provider() -> EmbeddingProvider:
    """Provide the configured local embedding model for retrieval requests."""
    return OllamaEmbeddingProvider()


def get_investigation_llm_client() -> GroqChatClient:
    """Create the configured Groq client; credentials are read from .env."""
    return GroqChatClient()


@app.get("/api/markets/{symbol}/incidents/{incident_id}/evidence")
async def incident_facts(
    symbol: str,
    incident_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    """Return database observations without calling external providers."""
    try:
        current = await load_incident_evidence(
            session, symbol=symbol, incident_id=incident_id
        )
    except IncidentNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Incident not found.") from exc
    return {
        "incident_id": incident_id,
        "observed_facts": current.observed_facts,
        "missing_evidence": current.missing_evidence,
        "source_references": current.source_references,
    }


@app.post(
    "/api/markets/{symbol}/incidents/{incident_id}/investigate",
    response_model=InvestigationResponse,
)
async def investigate_market_incident(
    symbol: str,
    incident_id: int,
    request: InvestigationRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    embedder: Annotated[
        EmbeddingProvider,
        Depends(get_retrieval_embedding_provider),
    ],
    llm_client: Annotated[
        GroqChatClient,
        Depends(get_investigation_llm_client),
    ],
):
    """Run the read-only LangGraph incident investigation workflow."""
    try:
        return await run_investigation(
            session,
            symbol=symbol,
            incident_id=incident_id,
            question=request.question,
            embedding_provider=embedder,
            llm_client=llm_client,
        )
    except IncidentNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Incident not found.") from exc
    except GroqConfigurationError as exc:
        raise HTTPException(
            status_code=503,
            detail="Investigation is unavailable: configure GROQ_API_KEY in .env.",
        ) from exc
    except EmbeddingProviderError as exc:
        raise HTTPException(
            status_code=503,
            detail="Historical search failed. Check Ollama and its embedding model.",
        ) from exc
    except GroqProviderError as exc:
        # Return only controlled messages. Provider bodies can contain evidence.
        detail = {
            401: "Groq rejected authentication. Check the configured API key.",
            403: "Groq denied access. Check model and account permissions.",
            413: "The investigation request exceeds Groq's size limit.",
            429: "Groq reported a rate or quota limit. Check usage before retrying.",
        }.get(exc.status_code)
        if detail is None and exc.status_code is not None:
            detail = f"Groq returned HTTP {exc.status_code} during report generation."
        if detail is None and isinstance(exc.__cause__, ValueError):
            detail = "Groq returned an invalid report. Retry the investigation."
        raise HTTPException(
            status_code=503,
            detail=detail or "Groq report generation failed. Please retry.",
        ) from exc
    except InvalidEvidenceReferenceError as exc:
        raise HTTPException(
            status_code=502,
            detail="The analyst report failed source-reference validation.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get(
    "/api/markets/{symbol}/retrieval/search",
    response_model=HybridRetrievalResponse,
)
async def market_historical_retrieval_search(
    symbol: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    query: Annotated[str, Query(min_length=1, max_length=1000)],
    embedder: Annotated[
        EmbeddingProvider,
        Depends(get_retrieval_embedding_provider),
    ],
    incident_id: Annotated[int | None, Query(ge=1)] = None,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    severity: Literal["medium", "high", "critical"] | None = None,
    min_calibrated_score: Annotated[float | None, Query(ge=0, le=1)] = None,
    max_calibrated_score: Annotated[float | None, Query(ge=0, le=1)] = None,
    min_relative_volume: Annotated[float | None, Query(ge=0)] = None,
    min_volatility_5m: Annotated[float | None, Query(ge=0)] = None,
    min_volatility_15m: Annotated[float | None, Query(ge=0)] = None,
    min_volatility_1h: Annotated[float | None, Query(ge=0)] = None,
    min_trade_count_ratio: Annotated[float | None, Query(ge=0)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
):
    """Search approved knowledge and SQL-qualified historical incidents."""
    try:
        return await hybrid_historical_search(
            session,
            embedder,
            symbol=symbol,
            query=query,
            incident_id=incident_id,
            start_time=start_time,
            end_time=end_time,
            severity=severity,
            min_calibrated_score=min_calibrated_score,
            max_calibrated_score=max_calibrated_score,
            min_relative_volume=min_relative_volume,
            min_volatility_5m=min_volatility_5m,
            min_volatility_15m=min_volatility_15m,
            min_volatility_1h=min_volatility_1h,
            min_trade_count_ratio=min_trade_count_ratio,
            limit=limit,
        )
    except EmbeddingProviderError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _validate_market_analytics_window(
    start_time: datetime,
    end_time: datetime,
) -> None:
    try:
        validate_analytics_window(start_time, end_time)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get(
    "/api/markets/{symbol}/analytics/summary",
    response_model=MarketAnalyticsSummary,
)
async def market_analytics_summary(
    symbol: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    start_time: Annotated[datetime, Query()],
    end_time: Annotated[datetime, Query()],
):
    """Return exact price-action and source-record counts for a time window."""
    _validate_market_analytics_window(start_time, end_time)
    return await get_market_analytics_summary(
        session,
        symbol,
        start_time,
        end_time,
    )


@app.get(
    "/api/markets/{symbol}/analytics/peaks",
    response_model=MarketAnalyticsPeaks,
)
async def market_analytics_peaks(
    symbol: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    start_time: Annotated[datetime, Query()],
    end_time: Annotated[datetime, Query()],
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
):
    """Return deterministic historical peaks and incident rankings."""
    _validate_market_analytics_window(start_time, end_time)
    return await get_market_analytics_peaks(
        session,
        symbol,
        start_time,
        end_time,
        limit=limit,
    )


@app.get(
    "/api/markets/{symbol}/analytics/incident-outcomes",
    response_model=MarketIncidentOutcomeAnalytics,
)
async def market_incident_outcome_analytics(
    symbol: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    start_time: Annotated[datetime, Query()],
    end_time: Annotated[datetime, Query()],
    severity: Annotated[
        Literal["medium", "high", "critical"] | None, Query()
    ] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
):
    """Aggregate only elapsed persisted incident outcomes."""
    _validate_market_analytics_window(start_time, end_time)
    return await get_market_incident_outcome_analytics(
        session,
        symbol,
        start_time,
        end_time,
        severity=severity,
        limit=limit,
    )


def _serialize_market_incident(
    incident,
    *,
    alert_ids: list[int] | None = None,
) -> dict:
    """Serialize an incident summary with its market context and outcomes."""
    numeric_fields = (
        "open",
        "high",
        "low",
        "close",
        "price_range",
        "base_volume",
        "quote_volume",
        "buy_volume",
        "sell_volume",
    )
    context = {
        field: (
            float(getattr(incident, field))
            if getattr(incident, field) is not None
            else None
        )
        for field in numeric_fields
    }
    context.update(
        trade_count=incident.trade_count,
        candle_count=incident.candle_count,
    )
    outcomes = {}
    for horizon in ("5m", "15m", "1h"):
        price = getattr(incident, f"outcome_{horizon}_price")
        outcomes[horizon] = {
            "return": getattr(incident, f"outcome_{horizon}_return"),
            "price": float(price) if price is not None else None,
            "time": getattr(incident, f"outcome_{horizon}_time"),
        }

    return {
        "id": incident.id,
        "symbol": incident.symbol,
        "start_time": incident.start_time,
        "end_time": incident.end_time,
        "peak_alert_id": incident.peak_alert_id,
        "peak_calibrated_score": incident.peak_calibrated_score,
        "severity": incident.severity,
        "alert_count": incident.alert_count,
        "alert_ids": alert_ids or [],
        "market_context": context,
        "peak_feature_snapshot": incident.peak_feature_snapshot,
        "detector_metadata": incident.detector_metadata,
        "outcomes": outcomes,
    }


def _serialize_incident_alert(alert) -> dict:
    return {
        "id": alert.id,
        "incident_id": alert.incident_id,
        "model_score_id": alert.model_score_id,
        "symbol": alert.symbol,
        "feature_time": alert.feature_time,
        "created_at": alert.created_at,
        "calibrated_score": alert.calibrated_score,
        "alert_threshold": alert.alert_threshold,
        "severity": alert.severity,
        "status": alert.status,
        "acknowledged_at": alert.acknowledged_at,
        "resolved_at": alert.resolved_at,
        "evidence": alert.evidence,
    }


@app.get("/api/markets/{symbol}/incidents")
async def market_incidents(
    symbol: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=10000)] = 5000,
    max_gap_minutes: Annotated[int, Query(ge=0, le=60)] = 5,
):
    """Reconcile alert episodes, then return their persisted incident records."""
    symbol = symbol.upper()

    async with session.begin():
        await sync_market_incidents(
            session,
            symbol,
            max_gap=timedelta(minutes=max_gap_minutes),
        )

    all_incidents = await list_market_incidents(session, symbol=symbol)
    incidents = all_incidents[:limit]
    linked_alerts = await list_incident_alerts(
        session,
        incident_ids=[item.id for item in incidents],
    )
    alert_ids_by_incident: dict[int, list[int]] = {
        item.id: [] for item in incidents
    }
    for alert in linked_alerts:
        alert_ids_by_incident[alert.incident_id].append(alert.id)

    return {
        "symbol": symbol,
        "alert_count": sum(item.alert_count for item in all_incidents),
        "incident_count": len(all_incidents),
        "max_gap_minutes": max_gap_minutes,
        "truncated": len(all_incidents) > limit,
        "incidents": [
            _serialize_market_incident(
                incident,
                alert_ids=alert_ids_by_incident[incident.id],
            )
            for incident in incidents
        ],
    }


@app.get("/api/markets/{symbol}/incidents/{incident_id}")
async def market_incident_detail(
    symbol: str,
    incident_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    """Return one persisted incident with all contributing alert records."""
    symbol = symbol.upper()

    async with session.begin():
        await sync_market_incidents(session, symbol)
        await refresh_market_incident_outcomes(session, symbol)

    incident = await get_market_incident(
        session,
        symbol=symbol,
        incident_id=incident_id,
    )
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found.")

    alerts = await list_incident_alerts(
        session,
        incident_ids=[incident.id],
    )
    result = _serialize_market_incident(
        incident,
        alert_ids=[alert.id for alert in alerts],
    )
    result["alerts"] = [
        _serialize_incident_alert(alert) for alert in alerts
    ]
    return result


@app.get("/api/markets/{symbol}/alerts/{alert_id}/context")
async def market_alert_context(
    symbol: str,
    alert_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    window_minutes: Annotated[int, Query(ge=1, le=120)] = 30,
):
    """Return read-only market evidence surrounding one persisted alert."""
    symbol = symbol.upper()

    alert = await session.scalar(
        select(MarketAlertRecord).where(
            MarketAlertRecord.id == alert_id,
            MarketAlertRecord.symbol == symbol,
        )
    )

    if alert is None:
        raise HTTPException(
            status_code=404,
            detail="Alert not found.",
        )

    window_start = alert.feature_time - timedelta(minutes=window_minutes)
    window_end = alert.feature_time + timedelta(minutes=window_minutes)

    linked_score = await session.scalar(
        select(ModelScoreRecord).where(
            ModelScoreRecord.id == alert.model_score_id,
            ModelScoreRecord.symbol == symbol,
        )
    )

    # Feature timestamps correspond to candle open_time + one minute.
    candle_start = window_start - timedelta(minutes=1)
    candle_end = window_end - timedelta(minutes=1)

    candle_statement = (
        select(Candle)
        .where(
            Candle.symbol == symbol,
            Candle.interval == "1m",
            Candle.is_finalized.is_(True),
            Candle.open_time >= candle_start,
            Candle.open_time <= candle_end,
        )
        .order_by(Candle.open_time.asc())
    )

    candle_rows = list((await session.scalars(candle_statement)).all())

    score_rows = []

    if linked_score is not None:
        score_statement = (
            select(ModelScoreRecord)
            .where(
                ModelScoreRecord.symbol == symbol,
                ModelScoreRecord.model_name == linked_score.model_name,
                ModelScoreRecord.model_version == linked_score.model_version,
                ModelScoreRecord.feature_time >= window_start,
                ModelScoreRecord.feature_time <= window_end,
            )
            .order_by(ModelScoreRecord.feature_time.asc())
        )

        score_rows = list((await session.scalars(score_statement)).all())

    return {
        "symbol": symbol,
        "window": {
            "start_time": window_start,
            "end_time": window_end,
            "minutes_before_after": window_minutes,
        },
        "alert": {
            "id": alert.id,
            "feature_time": alert.feature_time,
            "created_at": alert.created_at,
            "calibrated_score": alert.calibrated_score,
            "alert_threshold": alert.alert_threshold,
            "severity": alert.severity,
            "status": alert.status,
            "evidence": alert.evidence,
        },
        "linked_model_score": (
            {
                "score": linked_score.score,
                "samples_seen": linked_score.samples_seen,
                "model_name": linked_score.model_name,
                "model_version": linked_score.model_version,
                "feature_version": linked_score.feature_version,
                "feature_snapshot": linked_score.feature_snapshot,
                "model_parameters": linked_score.model_parameters,
            }
            if linked_score is not None
            else None
        ),
        "candles": [
            {
                "open_time": row.open_time,
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
                "volume": float(row.volume),
                "quote_volume": float(row.quote_volume),
                "buy_volume": float(row.buy_volume),
                "sell_volume": float(row.sell_volume),
                "trade_count": row.trade_count,
            }
            for row in candle_rows
        ],
        "scores": [
            {
                "feature_time": row.feature_time,
                "score": row.score,
                "samples_seen": row.samples_seen,
            }
            for row in score_rows
        ],
    }


app.include_router(assistant_router)
app.include_router(trend_router)
