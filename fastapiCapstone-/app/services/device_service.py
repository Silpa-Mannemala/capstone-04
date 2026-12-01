import structlog

from app.events import create_offline_alert
from app.logging_config import safe_device_id
from app.models import (
	DeviceCreate,
	DeviceResponse,
	DeviceStatus,
	DeviceSummary,
	DeviceType,
	StatusUpdate,
)
from app.repositories.contracts import DeviceRepository


logger = structlog.get_logger(__name__)


class DeviceError(Exception):
	def __init__(self, message: str, *, device_id: str = "") -> None:
		super().__init__(message)
		self.device_id = device_id


class DeviceAlreadyExistsError(DeviceError):
	pass


class DeviceNotFoundError(DeviceError):
	pass


class DeviceService:
	def __init__(self, repository: DeviceRepository) -> None:
		self._repository = repository

	def register(self, device: DeviceCreate) -> DeviceResponse:
		if self._repository.get_device(device.device_id) is not None:
			raise DeviceAlreadyExistsError(
				f"Device '{device.device_id}' already exists", device_id=device.device_id
			)

		response = DeviceResponse(
			device_id=device.device_id,
			name=device.name,
			device_type=device.device_type,
			ip_address=device.ip_address,
			status=device.status,
		)
		registered_device = self._repository.add_device(response)
		logger.info("device_registered", device_id=safe_device_id(device.device_id))
		return registered_device

	def list(self) -> list[DeviceResponse]:
		return self._repository.list_devices()

	def get_device_summary(self) -> DeviceSummary:
		devices = self._repository.list_devices()
		status_counts: dict[DeviceStatus, int] = {"online": 0, "offline": 0}
		device_types: set[DeviceType] = set()

		for device in devices:
			status_counts[device.status] += 1
			device_types.add(device.device_type)

		return DeviceSummary(
			total_devices=len(devices),
			online_count=status_counts["online"],
			offline_count=status_counts["offline"],
			device_types=sorted(device_types),
		)

	def get_device(self, device_id: str) -> DeviceResponse:
		device = self._repository.get_device(device_id)
		if device is None:
			raise DeviceNotFoundError(
				f"Device '{device_id}' was not found", device_id=device_id
			)
		return device

	def get(self, device_id: str) -> DeviceResponse:
		return self.get_device(device_id)

	def update_status(
		self, device_id: str, status_update: StatusUpdate | DeviceStatus
	) -> DeviceResponse:
		device = self.get_device(device_id)
		status = (
			status_update.status
			if isinstance(status_update, StatusUpdate)
			else StatusUpdate(status=status_update).status
		)
		updated_device = self._repository.update_status(device_id, status)
		if updated_device is None:
			raise DeviceNotFoundError(
				f"Device '{device_id}' was not found", device_id=device_id
			)

		offline_transition = device.status == "online" and status == "offline"
		if offline_transition:
			create_offline_alert(self._repository, device_id)

		if device.status != status:
			logger.info("device_status_changed", device_id=safe_device_id(device_id))
		if offline_transition:
			logger.info("offline_alert_created", device_id=safe_device_id(device_id))

		return updated_device
