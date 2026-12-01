from fastapi import Depends

from app.db.database import Session, get_session
from app.repositories.contracts import DeviceRepository
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository
from app.services.device_service import DeviceService


def get_device_repository(
	session: Session = Depends(get_session, scope="function"),
) -> DeviceRepository:
	return SQLAlchemyDeviceRepository(session)


def get_device_service(
	repository: DeviceRepository = Depends(get_device_repository, scope="function"),
) -> DeviceService:
	return DeviceService(repository)