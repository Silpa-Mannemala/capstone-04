import json
import logging
from datetime import datetime

import pytest
import structlog

from app.logging_config import configure_logging
from app.models import DeviceCreate
from app.repositories.device_repository import InMemoryDeviceRepository
from app.services.device_service import (
    DeviceAlreadyExistsError,
    DeviceNotFoundError,
    DeviceService,
)


@pytest.fixture
def service_and_repository() -> tuple[DeviceService, InMemoryDeviceRepository]:
    repository = InMemoryDeviceRepository()
    return DeviceService(repository), repository


def make_device(device_id: str = "router-01", status: str = "online") -> DeviceCreate:
    return DeviceCreate(
        device_id=device_id,
        name="Main router",
        device_type="router",
        ip_address="192.168.1.10",
        status=status,
    )


def test_registration(service_and_repository) -> None:
    service, _ = service_and_repository

    device = service.register(make_device())

    assert device.device_id == "router-01"
    assert device.status == "online"
    assert service.get("router-01") == device
    assert service.list() == [device]


def test_empty_device_summary(service_and_repository) -> None:
    service, _ = service_and_repository

    summary = service.get_device_summary()

    assert summary.total_devices == 0
    assert summary.online_count == 0
    assert summary.offline_count == 0
    assert summary.device_types == []


def test_device_summary_counts_statuses_and_sorts_unique_device_types(service_and_repository) -> None:
    service, _ = service_and_repository
    service.register(make_device("router-01", "online"))
    service.register(
        DeviceCreate(
            device_id="switch-01",
            name="Core switch",
            device_type="switch",
            ip_address="192.168.1.11",
            status="offline",
        )
    )
    service.register(
        DeviceCreate(
            device_id="router-02",
            name="Backup router",
            device_type="router",
            ip_address="192.168.1.12",
            status="offline",
        )
    )

    summary = service.get_device_summary()

    assert summary.total_devices == 3
    assert summary.online_count == 1
    assert summary.offline_count == 2
    assert summary.device_types == ["router", "switch"]


def test_duplicate_registration_raises_device_already_exists(service_and_repository) -> None:
    service, _ = service_and_repository
    service.register(make_device())

    with pytest.raises(DeviceAlreadyExistsError):
        service.register(make_device())


def test_get_missing_device_raises_device_not_found(service_and_repository) -> None:
    service, _ = service_and_repository

    with pytest.raises(DeviceNotFoundError):
        service.get("missing-device")


def test_updating_missing_device_raises_device_not_found(service_and_repository) -> None:
    service, _ = service_and_repository

    with pytest.raises(DeviceNotFoundError):
        service.update_status("missing-device", "offline")


def test_initial_offline_registration_does_not_create_alert(service_and_repository) -> None:
    service, repository = service_and_repository

    service.register(make_device(status="offline"))

    assert repository.list_alerts() == []


def test_online_to_offline_creates_one_alert(service_and_repository) -> None:
    service, repository = service_and_repository
    service.register(make_device())

    updated_device = service.update_status("router-01", "offline")

    alerts = repository.list_alerts()
    assert updated_device.status == "offline"
    assert len(alerts) == 1
    assert alerts[0].device_id == "router-01"
    assert "went offline" in alerts[0].message
    assert alerts[0].timestamp.utcoffset().total_seconds() == 0


def test_repeated_offline_update_does_not_create_another_alert(service_and_repository) -> None:
    service, repository = service_and_repository
    service.register(make_device())
    service.update_status("router-01", "offline")

    service.update_status("router-01", "offline")

    assert len(repository.list_alerts()) == 1


def test_logging_configuration_is_idempotent(monkeypatch) -> None:
    app_logger = logging.getLogger("app")
    monkeypatch.setattr(app_logger, "handlers", [])
    monkeypatch.setattr(app_logger, "level", logging.NOTSET)
    monkeypatch.setattr(app_logger, "propagate", True)

    configure_logging()
    handler = app_logger.handlers[0]
    configure_logging()

    assert app_logger.level == logging.INFO
    assert app_logger.handlers == [handler]
    assert app_logger.propagate is False


def test_service_logs_safe_events(service_and_repository, caplog, monkeypatch) -> None:
    service, _ = service_and_repository
    app_logger = logging.getLogger("app")
    monkeypatch.setattr(app_logger, "handlers", [caplog.handler])
    monkeypatch.setattr(app_logger, "level", logging.INFO)
    monkeypatch.setattr(app_logger, "propagate", False)
    configure_logging()
    caplog.set_level(logging.INFO, logger="app.services.device_service")

    service.register(make_device())
    with pytest.raises(DeviceNotFoundError):
        service.get("missing-device")
    with pytest.raises(DeviceNotFoundError):
        service.get("bad\npassword=secret")

    events = [json.loads(record.getMessage()) for record in caplog.records]
    assert [(event["level"], event["event"], event["device_id"]) for event in events] == [
        ("info", "device_registered", "router-01"),
    ]
    for event in events:
        assert set(event) == {"event", "level", "timestamp", "device_id"}
        assert datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))


def test_service_logs_include_context_variables(service_and_repository, caplog, monkeypatch) -> None:
    service, _ = service_and_repository
    app_logger = logging.getLogger("app")
    monkeypatch.setattr(app_logger, "handlers", [caplog.handler])
    monkeypatch.setattr(app_logger, "level", logging.INFO)
    monkeypatch.setattr(app_logger, "propagate", False)
    configure_logging()

    with structlog.contextvars.bound_contextvars(request_id="trace-01"):
        service.register(make_device())

    event = json.loads(caplog.records[0].getMessage())
    assert event["request_id"] == "trace-01"
    assert event["event"] == "device_registered"


def test_logging_redacts_sensitive_fields(caplog, monkeypatch) -> None:
    app_logger = logging.getLogger("app")
    monkeypatch.setattr(app_logger, "handlers", [caplog.handler])
    monkeypatch.setattr(app_logger, "level", logging.INFO)
    monkeypatch.setattr(app_logger, "propagate", False)
    configure_logging()

    with structlog.contextvars.bound_contextvars(SECRET="fake-context-secret"):
        structlog.get_logger("app.test").info(
            "redaction_demo",
            token="DEMO-DO-NOT-USE",
            Password="fake-password",
            API_KEY="fake-key",
            Authorization="fake-authorization",
            device_id="RTR-TEST",
            token_hint="safe-value",
        )

    event = json.loads(caplog.records[0].getMessage())
    assert event["device_id"] == "RTR-TEST"
    assert event["token_hint"] == "safe-value"
    assert all(event[key] == "***" for key in (
        "token", "Password", "API_KEY", "Authorization", "SECRET"
    ))
    assert "DEMO-DO-NOT-USE" not in caplog.text
