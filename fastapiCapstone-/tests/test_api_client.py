import json
import logging
import re
from datetime import datetime

import pytest
import structlog
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

import app.main as main
from app.db import database
from app.db.database import get_session
from app.db.models import AlertRow, DeviceRow


@pytest.fixture
def client(database_engine, monkeypatch, caplog):
	app_logger = logging.getLogger("app")
	monkeypatch.setattr(app_logger, "handlers", [caplog.handler])
	monkeypatch.setattr(app_logger, "level", logging.INFO)
	monkeypatch.setattr(app_logger, "propagate", False)
	monkeypatch.setattr(main, "engine", database_engine)

	def override_get_session():
		yield from get_session()

	main.app.dependency_overrides[get_session] = override_get_session
	try:
		with TestClient(main.app) as test_client:
			yield test_client
	finally:
		main.app.dependency_overrides.clear()


def rendered_events(caplog):
	return [json.loads(record.getMessage()) for record in caplog.records]


@pytest.mark.parametrize("header", [None, "lab-trace-101", "unsafe.id"])
def test_request_id_headers_and_rendered_logs(client, caplog, header) -> None:
	headers = {"X-Request-ID": header} if header is not None else {}
	response = client.get("/health", headers=headers)
	assert response.status_code == 200
	request_id = response.headers["X-Request-ID"]
	if header == "lab-trace-101":
		assert request_id == header
	else:
		assert re.fullmatch(r"[0-9a-f]{32}", request_id)

	events = rendered_events(caplog)
	assert len(events) == 1
	event = events[0]
	assert event["event"] == "request_completed"
	assert event["level"] == "info"
	assert event["request_id"] == request_id
	assert event["status_code"] == 200
	assert datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))


def test_rendered_logs_redact_fake_token(client, caplog) -> None:
	structlog.get_logger("app.test").info(
		"redaction_demo", token="DEMO-DO-NOT-USE", device_id="RTR-TEST"
	)
	events = rendered_events(caplog)
	assert len(events) == 1
	assert events[0]["token"] == "***"
	assert events[0]["device_id"] == "RTR-TEST"
	assert "DEMO-DO-NOT-USE" not in caplog.text


def test_device_workflow_persists_one_alert_and_domain_errors(client) -> None:
	device = {
		"device_id": "RTR-TEST",
		"name": "Test router",
		"device_type": "router",
		"ip_address": "192.168.1.10",
		"status": "online",
	}
	created = client.post("/devices", json=device)
	assert created.status_code == 201
	assert created.json() == device
	duplicate = client.post("/devices", json=device)
	assert duplicate.status_code == 409
	assert duplicate.json() == {"detail": "Device 'RTR-TEST' already exists"}
	missing = client.get("/devices/missing")
	assert missing.status_code == 404
	assert missing.json() == {"detail": "Device 'missing' was not found"}

	for _ in range(2):
		response = client.patch("/devices/RTR-TEST/status", json={"status": "offline"})
		assert response.status_code == 200
		assert response.json()["status"] == "offline"

	alerts = client.get("/alerts")
	assert alerts.status_code == 200
	assert len(alerts.json()) == 1
	assert alerts.json()[0]["device_id"] == "RTR-TEST"
	with database.SessionLocal() as session:
		assert session.get(DeviceRow, "RTR-TEST").status == "offline"
		assert len(session.scalars(select(AlertRow)).all()) == 1


def test_device_and_alert_roll_back_on_database_failure(client, database_engine) -> None:
	response = client.post("/devices", json={
		"device_id": "RTR-TEST",
		"name": "Test router",
		"device_type": "router",
		"ip_address": "192.168.1.10",
		"status": "online",
	})
	assert response.status_code == 201
	with database_engine.begin() as connection:
		connection.exec_driver_sql(
			"CREATE TRIGGER reject_alert BEFORE INSERT ON alerts "
			"BEGIN SELECT RAISE(ABORT, 'alert write failed'); END"
		)

	with pytest.raises(IntegrityError, match="alert write failed"):
		client.patch("/devices/RTR-TEST/status", json={"status": "offline"})

	with database.SessionLocal() as session:
		assert session.get(DeviceRow, "RTR-TEST").status == "online"
		assert session.scalars(select(AlertRow)).all() == []