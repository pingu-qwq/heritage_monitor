from fastapi import APIRouter, HTTPException, Request

from database import get_db
from llm_service import generate_report as llm_generate
from models import ReportGenerateRequest

router = APIRouter()


@router.get("/api/reports")
async def list_reports():
    db = await get_db()
    cursor = await db.execute(
        """SELECT r.*, b.name as building_name
           FROM reports r
           LEFT JOIN inspection_sessions s ON r.session_id = s.id
           LEFT JOIN buildings b ON s.building_id = b.id
           ORDER BY r.generated_at DESC LIMIT 100"""
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


@router.get("/api/reports/{rid}")
async def get_report(rid: int):
    db = await get_db()
    cursor = await db.execute("SELECT * FROM reports WHERE id=?", (rid,))
    row = await cursor.fetchone()
    if not row:
        raise HTTPException(404, "not found")
    return dict(row)


@router.delete("/api/reports/{rid}")
async def delete_report(rid: int):
    db = await get_db()
    cursor = await db.execute("SELECT * FROM reports WHERE id=?", (rid,))
    row = await cursor.fetchone()
    if not row:
        raise HTTPException(404, "not found")
    await db.execute("DELETE FROM reports WHERE id=?", (rid,))
    await db.commit()
    return {"deleted": dict(row)}


@router.post("/api/reports/generate")
async def generate_report_endpoint(data: ReportGenerateRequest, request: Request):
    try:
        report = await llm_generate(
            request.app,
            data.report_type,
            data.session_id,
            data.compare_session_id,
            data.building_id,
        )
        return report
    except Exception as e:
        raise HTTPException(500, str(e))
