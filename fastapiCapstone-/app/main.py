import re
import time
import traceback
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from uuid import uuid4

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.db import models as _models
from app.db.database import Base, engine
from app.logging_config import configure_logging, safe_device_id
from app.routes.alerts import router as alerts_router
from app.routes.devices import router as devices_router
from app.routes.health import router as health_router
from app.services.device_service import DeviceAlreadyExistsError, DeviceNotFoundError


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
	configure_logging()
	Base.metadata.create_all(bind=engine)
	yield


app = FastAPI(title="Device API", lifespan=lifespan)
logger = structlog.get_logger(__name__)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
	structlog.contextvars.clear_contextvars()
	start = time.perf_counter()
	request_id = request.headers.get("X-Request-ID", "")
	if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request_id):
		request_id = uuid4().hex
	structlog.contextvars.bind_contextvars(request_id=request_id)
	status_code = 500
	try:
		response = await call_next(request)
		status_code = response.status_code
		response.headers["X-Request-ID"] = request_id
		return response
	except Exception as error:
		logger.exception(
			"request_failed",
			error_type=type(error).__name__,
			stack_trace=[
				{"file": frame.filename, "line": frame.lineno, "function": frame.name}
				for frame in traceback.extract_tb(error.__traceback__)
			],
			exc_info=False,
		)
		raise
	finally:
		try:
			route = request.scope.get("route")
			logger.info(
				"request_completed",
				method=request.scope.get("method", ""),
				path=getattr(route, "path", None) or request.scope.get("path", ""),
				status_code=status_code,
				duration_ms=round((time.perf_counter() - start) * 1000, 3),
			)
		finally:
			structlog.contextvars.clear_contextvars()


@app.exception_handler(DeviceAlreadyExistsError)
async def device_already_exists_handler(
	request: Request, error: DeviceAlreadyExistsError
) -> JSONResponse:
	logger.warning(
		"device_request_failed",
		error_type=type(error).__name__,
		device_id=safe_device_id(error.device_id),
	)
	return JSONResponse(status_code=409, content={"detail": str(error)})


@app.exception_handler(DeviceNotFoundError)
async def device_not_found_handler(
	request: Request, error: DeviceNotFoundError
) -> JSONResponse:
	logger.warning(
		"device_request_failed",
		error_type=type(error).__name__,
		device_id=safe_device_id(error.device_id),
	)
	return JSONResponse(status_code=404, content={"detail": str(error)})


app.include_router(devices_router)
app.include_router(alerts_router)
app.include_router(health_router)
