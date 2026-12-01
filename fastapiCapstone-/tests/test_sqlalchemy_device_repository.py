from contextlib import contextmanager
from datetime import datetime, timezone

import pytest
from sqlalchemy.orm import Session

from app.db import database
from app.models import AlertResponse, DeviceCreate, DeviceResponse, StatusUpdate
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository
from app.services.device_service import (
	DeviceAlreadyExistsError,
	DeviceNotFoundError,
	DeviceService,
)


@pytest.fixture
def repository(database_engine) -> SQLAlchemyDeviceRepository:
	with Session(database_engine) as session:
		yield SQLAlchemyDeviceRepository(session)


def make_device(device_id: str = "router-01") -> DeviceResponse:
	return DeviceResponse(
		device_id=device_id,
		name="Main router",
		device_type="router",
		ip_address="192.168.1.10",
		status="online",
	)


def test_device_methods_map_rows_to_domain_models(repository) -> None:
	device = make_device()

	assert repository.add_device(device) == device
	assert repository.get_device("router-01") == device
	assert repository.list_devices() == [device]


def test_status_update_supports_status_update_and_missing_device(repository) -> None:
	repository.add_device(make_device())

	updated_device = repository.update_status(
		"router-01", StatusUpdate(status="offline")
	)

	assert updated_device is not None
	assert updated_device.status == "offline"
	assert repository.update_status("missing-device", "offline") is None


def test_alert_methods_preserve_alert_fields_and_utc_timestamp(repository) -> None:
	alert = AlertResponse(
		device_id="router-01",
		message="Device router-01 went offline.",
		timestamp=datetime.now(timezone.utc),
	)

	assert repository.save_alert(alert) == alert
	assert repository.list_alerts() == [alert]
	assert repository.list_alerts()[0].timestamp.utcoffset().total_seconds() == 0


def test_device_service_creates_alert_through_repository(repository) -> None:
	service = DeviceService(repository)
	service.register(
		DeviceCreate(
			device_id="router-01",
			name="Main router",
			device_type="router",
			ip_address="192.168.1.10",
			status="online",
		)
	)

	service.update_status("router-01", "offline")

	assert len(repository.list_alerts()) == 1


def test_service_persists_devices_summary_and_single_alert_across_sessions(
	database_engine,
) -> None:
	unit_of_work = contextmanager(database.get_session)
	devices = [
		DeviceCreate(
			device_id="router-01",
			name="Main router",
			device_type="router",
			ip_address="192.168.1.10",
			status="online",
		),
		DeviceCreate(
			device_id="switch-01",
			name="Core switch",
			device_type="switch",
			ip_address="192.168.1.11",
			status="offline",
		),
		DeviceCreate(
			device_id="server-01",
			name="Server",
			device_type="server",
			ip_address="192.168.1.12",
			status="online",
		),
	]

	with unit_of_work() as session:
		service = DeviceService(SQLAlchemyDeviceRepository(session))
		for device in devices:
			service.register(device)

	with unit_of_work() as session:
		repository = SQLAlchemyDeviceRepository(session)
		service = DeviceService(repository)
		assert {device.device_id for device in service.list()} == {
			"router-01", "switch-01", "server-01"
		}
		assert service.get("router-01").status == "online"
		assert repository.list_alerts() == []
		assert service.update_status("router-01", "offline").status == "offline"

	with unit_of_work() as session:
		repository = SQLAlchemyDeviceRepository(session)
		service = DeviceService(repository)
		assert service.get("router-01").status == "offline"
		alerts = repository.list_alerts()
		assert len(alerts) == 1
		assert alerts[0].device_id == "router-01"
		assert service.update_status("router-01", "offline").status == "offline"

	with unit_of_work() as session:
		repository = SQLAlchemyDeviceRepository(session)
		service = DeviceService(repository)
		assert repository.list_alerts() == alerts
		summary = service.get_device_summary()
		assert summary.total_devices == 3
		assert summary.online_count == 1
		assert summary.offline_count == 2
		assert summary.device_types == ["router", "server", "switch"]


def test_service_raises_domain_errors_with_persisted_database(database_engine) -> None:
	unit_of_work = contextmanager(database.get_session)
	device = DeviceCreate(
		device_id="router-01",
		name="Main router",
		device_type="router",
		ip_address="192.168.1.10",
	)

	with unit_of_work() as session:
		DeviceService(SQLAlchemyDeviceRepository(session)).register(device)

	with pytest.raises(DeviceAlreadyExistsError):
		with unit_of_work() as session:
			DeviceService(SQLAlchemyDeviceRepository(session)).register(device)

	with pytest.raises(DeviceNotFoundError):
		with unit_of_work() as session:
			DeviceService(SQLAlchemyDeviceRepository(session)).get("missing")

	with pytest.raises(DeviceNotFoundError):
		with unit_of_work() as session:
			DeviceService(SQLAlchemyDeviceRepository(session)).update_status(
				"missing", "offline"
			)

	with unit_of_work() as session:
		repository = SQLAlchemyDeviceRepository(session)
		assert len(repository.list_devices()) == 1
		assert repository.list_alerts() == []