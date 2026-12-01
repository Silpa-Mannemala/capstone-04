from fastapi import APIRouter, Depends

from app.dependencies import get_device_repository
from app.models import AlertResponse
from app.repositories.contracts import DeviceRepository


router = APIRouter(prefix="/alerts", tags=["alerts"])


@router.get("", response_model=list[AlertResponse])
def list_alerts(
	repository: DeviceRepository = Depends(
		get_device_repository, scope="function"
	),
) -> list[AlertResponse]:
	return repository.list_alerts()