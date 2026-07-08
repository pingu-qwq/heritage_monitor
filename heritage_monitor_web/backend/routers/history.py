import json

from fastapi import APIRouter, Query

from database import get_db

router = APIRouter()


@router.get("/api/readings/{sid}")
async def get_readings(sid: int, type: str = "", limit: int = Query(default=500, le=2000)):
    db = await get_db()
    if type:
        cursor = await db.execute(
            """SELECT timestamp, type, data_json FROM sensor_readings
               WHERE session_id=? AND type=?
               ORDER BY timestamp ASC LIMIT ?""",
            (sid, type, limit),
        )
    else:
        cursor = await db.execute(
            """SELECT timestamp, type, data_json FROM sensor_readings
               WHERE session_id=?
               ORDER BY timestamp ASC LIMIT ?""",
            (sid, limit),
        )
    rows = await cursor.fetchall()
    return [
        {"timestamp": r["timestamp"], "type": r["type"], "data": json.loads(r["data_json"])}
        for r in rows
    ]


@router.get("/api/readings/{sid}/timeseries")
async def get_timeseries(sid: int):
    db = await get_db()
    cursor = await db.execute(
        """SELECT timestamp, type, data_json FROM sensor_readings
           WHERE session_id=? AND type IN ('env', 'thermal', 'health')
           ORDER BY timestamp ASC""",
        (sid,),
    )
    rows = await cursor.fetchall()

    timestamps = []
    temps = []
    nh3_vals = []
    humidity = []
    t_anomaly = []
    health_level = []
    air_quality = []

    for r in rows:
        d = json.loads(r["data_json"])
        ts = r["timestamp"]
        if r["type"] == "env":
            sht = d.get("sht30", {})
            mq = d.get("mq135", {})
            if sht.get("valid"):
                timestamps.append(ts)
                temps.append(sht.get("t"))
                humidity.append(sht.get("rh"))
            if mq.get("valid"):
                nh3 = mq.get("nh3", 0)
                nh3_vals.append({"t": ts, "v": nh3})
                ratio = mq.get("ratio", 1.0)
                if nh3 < 30: aqi = max(10, nh3 * 1.7)
                elif nh3 < 60: aqi = 50 + (nh3 - 30) * 1.2
                elif nh3 < 100: aqi = 86 + (nh3 - 60) * 0.35
                else: aqi = 100
                aqi = min(100, aqi * (0.5 + 0.5 * ratio))
                air_quality.append({"t": ts, "v": round(aqi, 1)})
        elif r["type"] == "thermal":
            t_anomaly.append({"t": ts, "v": d.get("anomaly")})
        elif r["type"] == "health":
            health_level.append({"t": ts, "v": d.get("level")})

    return {
        "timestamps": timestamps,
        "temps": temps,
        "humidity": humidity,
        "nh3": nh3_vals,
        "air_quality": air_quality,
        "thermal_anomaly": t_anomaly,
        "health": health_level,
    }
