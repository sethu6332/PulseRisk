import asyncio
import logging

from pulserisk.detection.incident_service import refresh_market_incident_outcomes
from pulserisk.detection.processor import MarketAnomalyProcessor
from pulserisk.storage.database import SessionFactory, close_database

SYMBOLS = ("BTCUSDT",)
POLL_INTERVAL = 5


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )
    logger = logging.getLogger("pulserisk.detection")

    processor = MarketAnomalyProcessor()
    last_reported = {}

    logger.info("Starting PulseRisk detection and alert engine")

    try:
        while True:
            for symbol in SYMBOLS:
                try:
                    result = await processor.process_latest(symbol)

                    async with SessionFactory() as session:
                        async with session.begin():
                            await refresh_market_incident_outcomes(session, symbol)

                    if result is None:
                        continue

                    feature_time = result.features.feature_time

                    if last_reported.get(symbol) == feature_time:
                        continue

                    last_reported[symbol] = feature_time

                    if result.anomaly.is_warmup:
                        logger.info(
                            "%s | WARMUP | samples=%d",
                            symbol,
                            result.anomaly.samples_seen,
                        )
                        continue

                    calibration = result.calibration

                    if calibration is None or not calibration.is_ready:
                        logger.info(
                            "%s | raw=%.4f | calibration warming up",
                            symbol,
                            result.anomaly.score,
                        )
                        continue

                    log_method = (
                        logger.warning if calibration.is_anomaly else logger.info
                    )

                    log_method(
                        "%s | raw=%.4f | calibrated=%.3f | "
                        "alert_candidate=%s | severity=%s | "
                        "alert_created=%s | alert_id=%s | saved=%s",
                        symbol,
                        calibration.raw_score,
                        calibration.calibrated_score,
                        calibration.is_anomaly,
                        result.severity,
                        result.alert_created,
                        result.alert_id,
                        result.score_saved,
                    )

                except Exception:
                    logger.exception("Detection failed for %s", symbol)

            await asyncio.sleep(POLL_INTERVAL)

    finally:
        await close_database()
        logger.info("Detection stopped")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nDetection stopped.")
