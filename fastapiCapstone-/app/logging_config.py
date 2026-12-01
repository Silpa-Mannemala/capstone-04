import logging
import re

import structlog


def redact_sensitive_fields(logger, method_name, event):
	sensitive_fields = {"password", "token", "api_key", "authorization", "secret"}
	for key in event:
		if isinstance(key, str) and key.lower() in sensitive_fields:
			event[key] = "***"
	return event


def _forward_rendered_event(logger, method_name, event):
	if method_name == "exception":
		return (event,), {"exc_info": False}
	return event


def configure_logging() -> None:
	logger = logging.getLogger("app")
	if logger.level == logging.NOTSET:
		logger.setLevel(logging.INFO)
	if not logger.handlers:
		handler = logging.StreamHandler()
		handler.setFormatter(logging.Formatter("%(message)s"))
		logger.addHandler(handler)
	logger.propagate = False
	structlog.configure(
		processors=[
			structlog.contextvars.merge_contextvars,
			structlog.stdlib.filter_by_level,
			structlog.stdlib.add_log_level,
			structlog.processors.TimeStamper(fmt="iso", utc=True),
			structlog.processors.format_exc_info,
			redact_sensitive_fields,
			structlog.processors.JSONRenderer(),
			_forward_rendered_event,
		],
		wrapper_class=structlog.stdlib.BoundLogger,
		logger_factory=structlog.stdlib.LoggerFactory(),
		cache_logger_on_first_use=False,
	)


def safe_device_id(device_id: str) -> str:
	if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", device_id):
		return device_id
	return "<redacted>"