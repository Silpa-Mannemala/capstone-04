import asyncio
import json
import logging
import re

import pytest
import structlog
from starlette.requests import Request
from starlette.responses import Response

from app.db import database
from app.logging_config import configure_logging
from app.main import app, request_id_middleware
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository


@pytest.mark.parametrize(
	"header, accepted",
	[
		("trace_123-ABC", True),
		("a" * 64, True),
		("", False),
		("a" * 65, False),
		("unsafe.value", False),
		("bad value", False),
	],
)
def test_request_id_validation_and_context_cleanup(header, accepted) -> None:
	async def run_request():
		request = Request({
			"type": "http",
			"method": "GET",
			"path": "/health",
			"headers": [(b"x-request-id", header.encode())],
		})
		structlog.contextvars.bind_contextvars(stale="old")
		seen = {}

		async def call_next(request):
			seen.update(structlog.contextvars.get_contextvars())
			return Response(status_code=204)

		response = await request_id_middleware(request, call_next)
		assert structlog.contextvars.get_contextvars() == {}
		return response, seen

	response, seen = asyncio.run(run_request())
	request_id = response.headers["X-Request-ID"]
	assert seen == {"request_id": request_id}
	if accepted:
		assert request_id == header
	else:
		assert re.fullmatch(r"[0-9a-f]{32}", request_id)


def test_request_id_context_is_cleared_on_exception() -> None:
	async def run_request():
		request = Request({"type": "http", "method": "GET", "path": "/health", "headers": []})

		async def call_next(request):
			assert "request_id" in structlog.contextvars.get_contextvars()
			raise RuntimeError("request failed")

		with pytest.raises(RuntimeError, match="request failed"):
			await request_id_middleware(request, call_next)
		assert structlog.contextvars.get_contextvars() == {}

	asyncio.run(run_request())


def test_unexpected_error_logs_sanitized_trace_and_one_completion(caplog, monkeypatch) -> None:
	app_logger = logging.getLogger("app")
	monkeypatch.setattr(app_logger, "handlers", [caplog.handler])
	monkeypatch.setattr(app_logger, "level", logging.INFO)
	monkeypatch.setattr(app_logger, "propagate", False)
	configure_logging()

	async def run_request():
		request = Request({
			"type": "http",
			"method": "GET",
			"path": "/failure",
			"query_string": b"token=query-secret",
			"headers": [(b"x-request-id", b"trace-error")],
		})

		async def call_next(request):
			raise RuntimeError("password=exception-secret")

		with pytest.raises(RuntimeError, match="exception-secret"):
			await request_id_middleware(request, call_next)
		assert structlog.contextvars.get_contextvars() == {}

	asyncio.run(run_request())
	events = [json.loads(record.getMessage()) for record in caplog.records]
	assert [event["event"] for event in events] == ["request_failed", "request_completed"]
	assert events[0]["level"] == "error"
	assert events[0]["error_type"] == "RuntimeError"
	assert events[0]["stack_trace"]
	assert all(set(frame) == {"file", "line", "function"} for frame in events[0]["stack_trace"])
	assert events[1]["status_code"] == 500
	assert events[1]["path"] == "/failure"
	assert all(event["request_id"] == "trace-error" for event in events)
	assert "exception-secret" not in caplog.text
	assert "query-secret" not in caplog.text


def test_request_ids_reach_responses_and_business_logs(
	database_engine, caplog, monkeypatch
) -> None:
	app_logger = logging.getLogger("app")
	monkeypatch.setattr(app_logger, "handlers", [caplog.handler])
	monkeypatch.setattr(app_logger, "level", logging.INFO)
	monkeypatch.setattr(app_logger, "propagate", False)
	configure_logging()

	async def request(method, path, headers, body=b"", query_string=b""):
		scope = {
			"type": "http",
			"asgi": {"version": "3.0", "spec_version": "2.3"},
			"http_version": "1.1",
			"method": method,
			"scheme": "http",
			"path": path,
			"raw_path": path.encode(),
			"query_string": query_string,
			"root_path": "",
			"headers": headers,
			"client": ("127.0.0.1", 1234),
			"server": ("testserver", 80),
		}
		messages = []
		received = False

		async def receive():
			nonlocal received
			if not received:
				received = True
				return {"type": "http.request", "body": body, "more_body": False}
			await asyncio.Event().wait()

		async def send(message):
			messages.append(message)

		await app(scope, receive, send)
		response = next(message for message in messages if message["type"] == "http.response.start")
		response["body"] = b"".join(
			message.get("body", b"") for message in messages if message["type"] == "http.response.body"
		)
		return response

	async def run_requests():
		device_body = json.dumps({
			"device_id": "router-01",
			"name": "Router",
			"device_type": "router",
			"ip_address": "192.168.1.10",
		}).encode()
		created = await request(
			"POST", "/devices",
			[(b"content-type", b"application/json"), (b"x-request-id", b"trace_01")],
			device_body,
		)
		duplicate = await request(
			"POST", "/devices",
			[(b"content-type", b"application/json"), (b"x-request-id", b"trace_duplicate")],
			device_body,
		)
		offline = await request(
			"PATCH", "/devices/router-01/status",
			[(b"content-type", b"application/json"), (b"x-request-id", b"trace_02")],
			b'{"status":"offline"}',
		)
		repeated = await request(
			"PATCH", "/devices/router-01/status",
			[(b"content-type", b"application/json"), (b"x-request-id", b"trace_03")],
			b'{"status":"offline"}',
		)
		missing = await request(
			"GET", "/devices/missing", [(b"x-request-id", b"bad.id")],
			query_string=b"token=query-secret",
		)
		unsafe = await request(
			"GET", "/devices/password=secret", [(b"x-request-id", b"trace_unsafe")],
		)
		assert structlog.contextvars.get_contextvars() == {}
		return created, duplicate, offline, repeated, missing, unsafe

	created, duplicate, offline, repeated, missing, unsafe = asyncio.run(run_requests())
	assert created["status"] == 201
	assert duplicate["status"] == 409
	assert offline["status"] == 200
	assert repeated["status"] == 200
	assert missing["status"] == 404
	assert unsafe["status"] == 404
	assert json.loads(duplicate["body"]) == {"detail": "Device 'router-01' already exists"}
	assert json.loads(missing["body"]) == {"detail": "Device 'missing' was not found"}
	created_id = dict(created["headers"])[b"x-request-id"].decode()
	missing_id = dict(missing["headers"])[b"x-request-id"].decode()
	assert created_id == "trace_01"
	assert re.fullmatch(r"[0-9a-f]{32}", missing_id)
	events = [json.loads(record.getMessage()) for record in caplog.records]
	assert [(event["event"], event["request_id"]) for event in events] == [
		("device_registration_requested", created_id),
		("device_registered", created_id),
		("request_completed", created_id),
		("device_registration_requested", "trace_duplicate"),
		("device_request_failed", "trace_duplicate"),
		("request_completed", "trace_duplicate"),
		("device_status_changed", "trace_02"),
		("offline_alert_created", "trace_02"),
		("request_completed", "trace_02"),
		("request_completed", "trace_03"),
		("device_request_failed", missing_id),
		("request_completed", missing_id),
		("device_request_failed", "trace_unsafe"),
		("request_completed", "trace_unsafe"),
	]
	warnings = [event for event in events if event["level"] == "warning"]
	assert [(event["error_type"], event["device_id"]) for event in warnings] == [
		("DeviceAlreadyExistsError", "router-01"),
		("DeviceNotFoundError", "missing"),
		("DeviceNotFoundError", "<redacted>"),
	]
	completed = [event for event in events if event["event"] == "request_completed"]
	assert [(event["method"], event["path"], event["status_code"]) for event in completed] == [
		("POST", "/devices", 201),
		("POST", "/devices", 409),
		("PATCH", "/devices/{device_id}/status", 200),
		("PATCH", "/devices/{device_id}/status", 200),
		("GET", "/devices/{device_id}", 404),
		("GET", "/devices/{device_id}", 404),
	]
	assert all(isinstance(event["duration_ms"], (int, float)) and event["duration_ms"] >= 0 for event in completed)
	assert "query-secret" not in caplog.text
	assert "password=secret" not in caplog.text
	with database.SessionLocal() as session:
		repository = SQLAlchemyDeviceRepository(session)
		assert repository.get_device("router-01").status == "offline"
		assert len(repository.list_alerts()) == 1