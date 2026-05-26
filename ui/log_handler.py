import logging
import time

LEVEL_TO_STATUS_MAP = {
    logging.INFO:     "progress",
    logging.WARNING:  "error",
    logging.ERROR:    "error",
    logging.CRITICAL: "error",
}


class UILogHandler(logging.Handler):
    """Forwards Python log records to the pipeline's on_event callback."""

    LEVEL_TO_STATUS = {
        logging.DEBUG:    "progress",
        logging.INFO:     "progress",
        logging.WARNING:  "error",
        logging.ERROR:    "error",
        logging.CRITICAL: "error",
    }

    # Map logger names to pipeline step labels shown in the UI
    LOGGER_TO_STEP = {
        "NBAApiGamesScraper":    "games",
        "OddsApiPropsScraper":   "props",
        "ESPNInjuriesScraper":   "injuries",
        "NBAApiHistoricalLoader":"historical_logs",
        "schedule_utils":        "b2b",
        "models.prop_model":     "model",
        "models.value_detector": "model",
        "analysis.claude_analyst":"claude",
        "pipeline":              "pipeline",
    }

    def __init__(self, on_event):
        super().__init__()
        self._on_event = on_event
        self.setFormatter(logging.Formatter("%(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            # Skip pymongo serverSelection noise
            if "serverSelection" in record.name or "pymongo" in record.name:
                return
            if record.levelno < logging.INFO:
                return

            msg = self.format(record)
            step = self._resolve_step(record.name)
            status = self.LEVEL_TO_STATUS.get(record.levelno, "progress")

            self._on_event({
                "step": step,
                "status": status,
                "msg": msg,
                "data": {},
                "ts": time.time(),
            })
        except Exception:
            pass  # log handler must never crash

    def _resolve_step(self, logger_name: str) -> str:
        for key, step in self.LOGGER_TO_STEP.items():
            if key in logger_name:
                return step
        return "pipeline"
