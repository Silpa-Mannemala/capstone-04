import structlog
from fastapi import APIRouter, Depends, status

from app.dependencies import get_device_service
from app.logging_config import safe_device_id
from app.models import DeviceCreate, DeviceResponse, DeviceSummary, StatusUpdate
from app.services.device_service import DeviceService
from app.services.probe import simulate_device_probe


router = APIRouter(prefix="/devices", tags=["devices"])
logger = structlog.get_logger(__name__)


@router.post(
	"",
	response_model=DeviceResponse,
	status_code=status.HTTP_201_CREATED,
	responses={409: {"description": "A device with this ID already exists"}},
)
def register_device(
	device: DeviceCreate,
	service: DeviceService = Depends(get_device_service, scope="function"),
) -> DeviceResponse:
	logger.info("device_registration_requested", device_id=safe_device_id(device.device_id))
	return service.register(device)


@router.get("", response_model=list[DeviceResponse])
def list_devices(
	service: DeviceService = Depends(get_device_service, scope="function"),
) -> list[DeviceResponse]:
	return service.list()


@router.get("/summary", response_model=DeviceSummary)
def get_device_summary(
	service: DeviceService = Depends(get_device_service, scope="function"),
) -> DeviceSummary:
	return service.get_device_summary()


@router.get(
	"/{device_id}",
	response_model=DeviceResponse,
	responses={404: {"description": "Device not found"}},
)
def get_device(
	device_id: str,
	service: DeviceService = Depends(get_device_service, scope="function"),
) -> DeviceResponse:
	return service.get_device(device_id)


@router.get(
	"/{device_id}/probe",
	responses={404: {"description": "Device not found"}},
)
async def probe_device(
	device_id: str,
	service: DeviceService = Depends(get_device_service, scope="function"),
) -> dict[str, str | bool]:
	service.get_device(device_id)
	return await simulate_device_probe(device_id)


@router.patch(
	"/{device_id}/status",
	response_model=DeviceResponse,
	responses={404: {"description": "Device not found"}},
)
def update_device_status(
	device_id: str,
	status_update: StatusUpdate,
	service: DeviceService = Depends(get_device_service, scope="function"),
) -> DeviceResponse:
	return service.update_status(device_id, status_update)
