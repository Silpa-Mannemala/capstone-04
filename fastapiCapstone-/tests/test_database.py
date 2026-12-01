import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db import database
from app.db.models import AlertRow, DeviceRow
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository
from app.services.device_service import DeviceService


class StubSession:
	def __init__(self) -> None:
		self.commits = 0
		self.rollbacks = 0
		self.closes = 0

	def commit(self) -> None:
		self.commits += 1

	def rollback(self) -> None:
		self.rollbacks += 1

	def close(self) -> None:
		self.closes += 1


def test_get_session_commits_and_closes_on_success(monkeypatch) -> None:
	session = StubSession()
	monkeypatch.setattr(database, "SessionLocal", lambda: session)
	dependency = database.get_session()

	assert next(dependency) is session
	with pytest.raises(StopIteration):
		next(dependency)

	assert session.commits == 1
	assert session.rollbacks == 0
	assert session.closes == 1


def test_get_session_rolls_back_and_closes_on_exception(monkeypatch) -> None:
	session = StubSession()
	monkeypatch.setattr(database, "SessionLocal", lambda: session)
	dependency = database.get_session()
	next(dependency)

	with pytest.raises(RuntimeError, match="request failed"):
		dependency.throw(RuntimeError("request failed"))

	assert session.commits == 0
	assert session.rollbacks == 1
	assert session.closes == 1


@pytest.mark.parametrize("failure", [None, "request", "database"])
def test_status_and_alert_share_unit_of_work(database_engine, failure) -> None:
	session_factory = database.SessionLocal

	if failure == "database":
		with database_engine.begin() as connection:
			connection.exec_driver_sql(
				"CREATE TRIGGER reject_alert BEFORE INSERT ON alerts "
				"BEGIN SELECT RAISE(ABORT, 'alert write failed'); END"
			)

	with session_factory.begin() as session:
		session.add(DeviceRow(
			device_id="router-01",
			name="Main router",
			device_type="router",
			ip_address="192.168.1.10",
			status="online",
		))

	dependency = database.get_session()
	session = next(dependency)
	service = DeviceService(SQLAlchemyDeviceRepository(session))
	service.update_status("router-01", "offline")

	if failure == "database":
		with pytest.raises(IntegrityError, match="alert write failed"):
			next(dependency)
	elif failure == "request":
		session.flush()
		with pytest.raises(RuntimeError, match="request failed"):
			dependency.throw(RuntimeError("request failed"))
	else:
		session.flush()
		with pytest.raises(StopIteration):
			next(dependency)

	with session_factory() as session:
		device = session.get(DeviceRow, "router-01")
		alerts = session.scalars(select(AlertRow)).all()
		assert device.status == ("online" if failure else "offline")
		assert len(alerts) == (0 if failure else 1)
		if alerts:
			assert alerts[0].device_id == "router-01"

def test_orm_columns_match_existing_response_fields() -> None:
	assert list(DeviceRow.__table__.columns.keys()) == [
		"device_id",
		"name",
		"device_type",
		"ip_address",
		"status",
	]
	assert list(AlertRow.__table__.columns.keys()) == [
		"id",
		"device_id",
		"message",
		"timestamp",
	]