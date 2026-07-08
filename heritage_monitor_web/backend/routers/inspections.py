import json
import random
import time

import numpy as np
from fastapi import APIRouter, HTTPException, Request

from database import get_db
from models import InspectionStart

router = APIRouter()


@router.get("/api/inspections")
async def list_inspections(
    building_id: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    health: str | None = None,
):
    db = await get_db()
    q = """
        SELECT s.*, b.name as building_name
        FROM inspection_sessions s
        JOIN buildings b ON s.building_id = b.id
        WHERE 1=1
    """
    params = []
    if building_id:
        q += " AND s.building_id = ?"
        params.append(building_id)
    if date_from:
        q += " AND date(s.start_time) >= ?"
        params.append(date_from)
    if date_to:
        q += " AND date(s.start_time) <= ?"
        params.append(date_to)
    if health:
        q += " AND s.health_level = ?"
        params.append(health)
    q += " ORDER BY s.start_time DESC LIMIT 200"
    cursor = await db.execute(q, params)
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


@router.get("/api/inspections/{sid}")
async def get_inspection(sid: int):
    db = await get_db()
    cursor = await db.execute(
        """SELECT s.*, b.name as building_name, b.description as building_desc,
                  b.location as building_location
           FROM inspection_sessions s
           JOIN buildings b ON s.building_id = b.id
           WHERE s.id = ?""",
        (sid,),
    )
    row = await cursor.fetchone()
    if not row:
        raise HTTPException(404, "not found")
    return dict(row)


@router.delete("/api/inspections/{sid}")
async def delete_inspection(sid: int):
    db = await get_db()
    cursor = await db.execute("SELECT * FROM inspection_sessions WHERE id = ?", (sid,))
    row = await cursor.fetchone()
    if not row:
        raise HTTPException(404, "not found")

    await db.execute("DELETE FROM sensor_readings WHERE session_id = ?", (sid,))
    await db.execute(
        "DELETE FROM reports WHERE session_id = ? OR compare_session_id = ?", (sid, sid)
    )
    await db.execute("DELETE FROM inspection_sessions WHERE id = ?", (sid,))
    await db.commit()
    return {"deleted": dict(row)}


@router.post("/api/inspections/start")
async def start_inspection(data: InspectionStart, request: Request):
    db = await get_db()
    start_epoch = time.time()
    cursor = await db.execute(
        "INSERT INTO inspection_sessions (building_id, start_epoch) VALUES (?, ?)",
        (data.building_id, start_epoch),
    )
    await db.commit()
    session_id = cursor.lastrowid

    cursor = await db.execute(
        """SELECT s.*, b.name as building_name
           FROM inspection_sessions s
           JOIN buildings b ON s.building_id = b.id
           WHERE s.id = ?""",
        (session_id,),
    )
    session = dict(await cursor.fetchone())

    # Stop existing reader if any
    app = request.app
    if app.state.active_reader:
        await app.state.active_reader.stop()
        app.state.active_reader = None

    # Start reader (simulator or real board based on --board flag)
    import sys
    main_mod = sys.modules.get('__main__')
    if main_mod and hasattr(main_mod, 'start_reader'):
        reader = main_mod.start_reader(app, session_id, data.building_id)
    else:
        from main import start_reader
        reader = start_reader(app, session_id, data.building_id)
    app.state.active_reader = reader
    app.state.active_session_id = session_id
    await reader.start()

    return session


@router.post("/api/inspections/{sid}/stop")
async def stop_inspection(sid: int, request: Request):
    app = request.app
    if app.state.active_reader:
        await app.state.active_reader.stop()
        app.state.active_reader = None
        app.state.active_session_id = None

    db = await get_db()
    cursor = await db.execute("SELECT start_epoch FROM inspection_sessions WHERE id = ?", (sid,))
    row = await cursor.fetchone()
    if not row:
        raise HTTPException(404, "not found")

    start_epoch = row["start_epoch"] or 0
    duration = int(time.time() - start_epoch)

    cursor = await db.execute(
        """SELECT data_json FROM sensor_readings
           WHERE session_id=? AND type='health'
           ORDER BY timestamp DESC LIMIT 50""",
        (sid,),
    )
    stats = await cursor.fetchall()

    level_counts = {"GOOD": 0, "WARNING": 0, "DANGER": 0}
    all_reasons = []
    for s in stats:
        d = json.loads(s["data_json"])
        lbl = d.get("label", "GOOD")
        level_counts[lbl] = level_counts.get(lbl, 0) + 1
        if d.get("reason"):
            all_reasons.append(d["reason"])

    final_level = "GOOD"
    if level_counts["DANGER"] > len(stats) * 0.3:
        final_level = "DANGER"
    elif level_counts["WARNING"] + level_counts["DANGER"] > len(stats) * 0.3:
        final_level = "WARNING"

    await db.execute(
        """UPDATE inspection_sessions
           SET end_time=datetime('now'), duration=?, health_level=?, health_summary=?
           WHERE id=?""",
        (duration, final_level, "; ".join(all_reasons[-3:]) if all_reasons else "", sid),
    )
    await db.commit()

    cursor = await db.execute(
        """SELECT s.*, b.name as building_name
           FROM inspection_sessions s
           JOIN buildings b ON s.building_id = b.id
           WHERE s.id = ?""",
        (sid,),
    )
    return dict(await cursor.fetchone())


@router.post("/api/generate-test-data")
async def generate_test_data():
    db = await get_db()
    cursor = await db.execute("SELECT id, name FROM buildings")
    buildings = await cursor.fetchall()

    created = []
    for b in buildings:
        for _ in range(random.randint(1, 3)):
            now = time.time()
            start_ts = now - random.randint(86400, 604800)
            duration = random.randint(120, 1800)
            end_ts = start_ts + duration

            health_roll = random.random()
            if health_roll < 0.15:
                health = "DANGER"
            elif health_roll < 0.45:
                health = "WARNING"
            else:
                health = "GOOD"

            start_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(start_ts))
            end_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(end_ts))

            summaries = {
                "DANGER": "NH3严重超标; 热异常严重; 裂缝深度危险",
                "WARNING": "NH3浓度偏高; 检测到热异常",
                "GOOD": "所有参数在正常范围内",
            }

            cursor = await db.execute(
                """INSERT INTO inspection_sessions
                   (building_id, start_time, start_epoch, end_time, duration, health_level, health_summary)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (b["id"], start_str, start_ts, end_str, duration, health, summaries[health]),
            )
            await db.commit()
            session_id = cursor.lastrowid

            ambient = 22.0 + random.uniform(-3, 3)
            sht_temp = 24.0 + random.uniform(-2, 2)
            sht_rh = 55.0 + random.uniform(-10, 10)
            mq_ratio = 1.0 + random.uniform(-0.3, 1.5)
            tof_dist = 2000 + random.randint(-300, 300)

            reading_count = int(duration // 1.5)
            for ri in range(reading_count):
                ts = start_ts + ri * 1.5
                sht_temp += random.uniform(-0.2, 0.2)
                sht_rh += random.uniform(-1, 1)
                mq_ratio += random.uniform(-0.05, 0.05)
                mq_ratio = max(0.5, min(4.0, mq_ratio))
                tof_dist += random.randint(-5, 5)

                nh3 = mq_ratio * 50 + random.uniform(-10, 10)
                if nh3 < 10:
                    nh3 = random.uniform(5, 20)

                if mq_ratio < 1.0:
                    air_label, air_level = "Good", 0
                elif mq_ratio < 2.0:
                    air_label, air_level = "Moderate", 1
                elif mq_ratio < 3.0:
                    air_label, air_level = "Poor", 2
                else:
                    air_label, air_level = "Hazardous", 3

                y, x = np.ogrid[:24, :32]
                base = np.full((24, 32), ambient)
                main_spot = 6.0 * np.exp(-((x - 16)**2 + (y - 12)**2) / (2 * 8**2))
                for _ in range(random.randint(1, 3)):
                    ax, ay = random.uniform(4, 28), random.uniform(4, 20)
                    base += random.uniform(2, 8) * np.exp(
                        -((x - ax)**2 + (y - ay)**2) / (2 * 3**2)
                    )
                base += np.random.normal(0, 0.3, (24, 32))
                t_min = float(np.min(base))
                t_max = float(np.max(base))
                t_avg = float(np.mean(base))
                anomaly = t_max - ambient

                reasons = []
                level = 0
                if nh3 > 150:
                    level = max(level, 2)
                    reasons.append(f"NH3严重超标: {nh3:.0f}ppm")
                elif nh3 > 100:
                    level = max(level, 1)
                    reasons.append(f"NH3浓度偏高: {nh3:.0f}ppm")
                if anomaly > 8:
                    level = max(level, 2)
                    reasons.append(f"热异常严重: +{anomaly:.1f}C")
                elif anomaly > 5:
                    level = max(level, 1)
                    reasons.append(f"检测到热异常: +{anomaly:.1f}C")
                crack_depth = abs(tof_dist - 2000)
                if crack_depth > 50:
                    level = max(level, 2)
                    reasons.append(f"裂缝深度危险: {crack_depth}mm")
                elif crack_depth > 30:
                    level = max(level, 1)
                    reasons.append(f"裂缝深度需关注: {crack_depth}mm")
                if not reasons:
                    reasons.append("所有参数在正常范围内")

                env_data = {
                    "sht30": {"valid": True, "t": round(sht_temp, 2), "rh": round(sht_rh, 1)},
                    "mq135": {
                        "valid": True, "v": round(3.3 * mq_ratio / 4.0, 3),
                        "ratio": round(mq_ratio, 2), "nh3": round(nh3, 1),
                        "level": air_level, "label": air_label,
                    },
                    "tof": {
                        "valid": True, "dist": int(tof_dist), "baseline": 2000,
                        "depth": int(crack_depth),
                        "state": 2 if crack_depth > 20 else 1,
                        "cur_max_depth": int(crack_depth) if crack_depth > 20 else 0,
                        "cur_dur_ms": random.randint(100, 500) if crack_depth > 20 else 0,
                        "cur_width": round(random.uniform(0.5, 5.0), 1) if crack_depth > 20 else 0,
                        "crack_count": random.randint(0, 8),
                    },
                    "timestamp": ts,
                }
                thermal_data = {
                    "pixels": base.flatten().tolist(),
                    "min": round(t_min, 1), "max": round(t_max, 1),
                    "avg": round(t_avg, 1), "anomaly": round(anomaly, 1),
                    "timestamp": ts,
                }
                health_data = {
                    "level": level,
                    "label": ["GOOD", "WARNING", "DANGER"][min(level, 2)],
                    "reason": "; ".join(reasons),
                    "timestamp": ts,
                }
                dets = []
                if random.random() < 0.3:
                    det_types = [
                        {"label": "裂缝", "color": "#ef4444"},
                        {"label": "表面剥落", "color": "#f97316"},
                        {"label": "渗水痕迹", "color": "#3b82f6"},
                        {"label": "生物附着", "color": "#22c55e"},
                    ]
                    if b["name"] in ["鼓楼", "祠堂"]:
                        det_types.append({"label": "木材腐朽", "color": "#8b5cf6"})
                    for _ in range(random.randint(0, 4)):
                        dt = random.choice(det_types)
                        x1 = random.randint(40, 500)
                        y1 = random.randint(30, 380)
                        dets.append({
                            "label": dt["label"],
                            "x1": x1, "y1": y1,
                            "x2": min(x1 + random.randint(30, 120), 640),
                            "y2": min(y1 + random.randint(30, 100), 480),
                            "conf": round(random.uniform(0.55, 0.98), 2),
                            "color": dt["color"],
                        })

                vision_data = {"image": "", "detections": dets, "timestamp": ts}

                await db.executemany(
                    "INSERT INTO sensor_readings (session_id, timestamp, type, data_json) "
                    "VALUES (?, ?, ?, ?)",
                    [
                        (session_id, ts, "env", json.dumps(env_data)),
                        (session_id, ts, "thermal", json.dumps(thermal_data)),
                        (session_id, ts, "health", json.dumps(health_data)),
                        (session_id, ts, "vision", json.dumps(vision_data)),
                    ],
                )

            await db.commit()
            created.append({"session_id": session_id, "building": b["name"], "health": health})

    return {"generated": len(created), "sessions": created}
