import json
import logging

CONTEXT_FIELDS = (
    "request_id",
    "workspace_id",
    "workflow_id",
    "run_id",
    "node_id",
    "node_status",
    "queue_delay_ms",
    "provider",
    "operation",
    "error_code",
    "kind",
)


class OperationalFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        content = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        content.update(
            {key: getattr(record, key) for key in CONTEXT_FIELDS if hasattr(record, key)}
        )
        return json.dumps(content, ensure_ascii=False)


def configure_logging(level: str) -> None:
    logger = logging.getLogger("flowcraft")
    handler = logging.StreamHandler()
    handler.setFormatter(OperationalFormatter())
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.getLevelNamesMapping().get(level.upper(), logging.INFO))
