from fastapi import APIRouter, HTTPException
from database import get_db
from models import BuildingCreate

router = APIRouter()


@router.get("/api/buildings")
async def list_buildings():
    db = await get_db()
    cursor = await db.execute("SELECT * FROM buildings ORDER BY id")
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


@router.post("/api/buildings", status_code=201)
async def create_building(data: BuildingCreate):
    name = data.name.strip()
    if not name:
        raise HTTPException(400, "建筑名称不能为空")

    db = await get_db()
    cursor = await db.execute("SELECT id FROM buildings WHERE name = ?", (name,))
    if await cursor.fetchone():
        raise HTTPException(409, f"建筑「{name}」已存在")

    cursor = await db.execute(
        "INSERT INTO buildings (name, description, location) VALUES (?, ?, ?)",
        (name, data.description.strip(), data.location.strip()),
    )
    await db.commit()
    cursor = await db.execute("SELECT * FROM buildings WHERE id = ?", (cursor.lastrowid,))
    return dict(await cursor.fetchone())


@router.delete("/api/buildings/{building_id}")
async def delete_building(building_id: int):
    db = await get_db()
    cursor = await db.execute("SELECT * FROM buildings WHERE id = ?", (building_id,))
    building = await cursor.fetchone()
    if not building:
        raise HTTPException(404, "建筑不存在")

    cursor = await db.execute(
        "SELECT id FROM inspection_sessions WHERE building_id = ?", (building_id,)
    )
    session_ids = [r[0] for r in await cursor.fetchall()]

    for sid in session_ids:
        await db.execute("DELETE FROM sensor_readings WHERE session_id = ?", (sid,))
        await db.execute(
            "DELETE FROM reports WHERE session_id = ? OR compare_session_id = ?", (sid, sid)
        )
    await db.execute("DELETE FROM reports WHERE building_id = ?", (building_id,))
    await db.execute("DELETE FROM inspection_sessions WHERE building_id = ?", (building_id,))
    await db.execute("DELETE FROM buildings WHERE id = ?", (building_id,))
    await db.commit()

    return {"deleted": dict(building), "cascaded_sessions": len(session_ids)}
