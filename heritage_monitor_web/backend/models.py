from pydantic import BaseModel
from typing import Optional


class BuildingCreate(BaseModel):
    name: str
    description: Optional[str] = ""
    location: Optional[str] = ""


class InspectionStart(BaseModel):
    building_id: int = 1


class ReportGenerateRequest(BaseModel):
    report_type: str = "current"
    session_id: int
    compare_session_id: Optional[int] = None
    building_id: Optional[int] = None


class WebSocketMessage(BaseModel):
    type: str
    payload: dict
