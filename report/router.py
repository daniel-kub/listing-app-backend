from fastapi import APIRouter, Depends, status  # type: ignore

from auth.session import get_current_user
from report.create import CreateReportData, create_report

router = APIRouter(prefix="/api/report", tags=["report"])


@router.post("", status_code=status.HTTP_201_CREATED)
def report_endpoint(data: CreateReportData, user=Depends(get_current_user)):
    return create_report(user["user_id"], data)
