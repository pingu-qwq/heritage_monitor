import asyncio
import json
import random
import time

import numpy as np

from config import SIMULATOR_INTERVAL
from database import get_db


class Simulator:
    def __init__(self, app, session_id: int, building_id: int):
        self.app = app
        self.session_id = session_id
        self.building_id = building_id
        self._running = False
        self._task = None

    async def start(self):
        self._running = True
        self._task = asyncio.create_task(self._run())
        print(f"[Simulator] Started for session #{self.session_id}")

    async def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def cancel(self):
        self._running = False
        if self._task:
            self._task.cancel()

    async def _run(self):
        db = await get_db()
        cursor = await db.execute("SELECT name FROM buildings WHERE id = ?", (self.building_id,))
        row = await cursor.fetchone()
        building_name = row["name"] if row else "未知"

        ambient = 22.0 + random.uniform(-3, 3)
        sht_temp = 24.0 + random.uniform(-2, 2)
        sht_rh = 55.0 + random.uniform(-10, 10)
        mq_ratio = 1.0 + random.uniform(-0.3, 1.5)
        tof_dist = 2000 + random.randint(-300, 300)
        start_time = time.time()

        while self._running:
            await asyncio.sleep(SIMULATOR_INTERVAL)
            ts = time.time()
            elapsed = ts - start_time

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
            base += 6.0 * np.exp(-((x - 16)**2 + (y - 12)**2) / (2 * 8**2))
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
                level = max(level, 2); reasons.append(f"NH3严重超标: {nh3:.0f}ppm")
            elif nh3 > 100:
                level = max(level, 1); reasons.append(f"NH3浓度偏高: {nh3:.0f}ppm")
            if anomaly > 8:
                level = max(level, 2); reasons.append(f"热异常严重: +{anomaly:.1f}C")
            elif anomaly > 5:
                level = max(level, 1); reasons.append(f"检测到热异常: +{anomaly:.1f}C")
            crack_depth = abs(tof_dist - 2000)
            if crack_depth > 50:
                level = max(level, 2); reasons.append(f"裂缝深度危险: {crack_depth}mm")
            elif crack_depth > 30:
                level = max(level, 1); reasons.append(f"裂缝深度需关注: {crack_depth}mm")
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
                if building_name in ["鼓楼", "祠堂"]:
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

            # Save to DB
            records = [
                (self.session_id, ts, "env", json.dumps(env_data)),
                (self.session_id, ts, "thermal", json.dumps(thermal_data)),
                (self.session_id, ts, "health", json.dumps(health_data)),
                (self.session_id, ts, "vision", json.dumps(vision_data)),
            ]
            await db.executemany(
                "INSERT INTO sensor_readings (session_id, timestamp, type, data_json) "
                "VALUES (?, ?, ?, ?)",
                records,
            )
            await db.commit()

            # Broadcast via WebSocket
            clients = getattr(self.app.state, "ws_clients", set())
            if clients:
                # print first broadcast for debugging
                msg_env = json.dumps({
                    "type": "env_update",
                    "elapsed": round(elapsed, 1),
                    "building_name": building_name,
                    "data": env_data,
                })
                msg_th = json.dumps({
                    "type": "thermal_update",
                    "elapsed": round(elapsed, 1),
                    "data": thermal_data,
                })
                msg_hl = json.dumps({
                    "type": "health_update",
                    "elapsed": round(elapsed, 1),
                    "data": health_data,
                })
                msg_vs = json.dumps({
                    "type": "vision_update",
                    "elapsed": round(elapsed, 1),
                    "data": vision_data,
                })
                disconnected = set()
                for ws in clients:
                    try:
                        await ws.send_text(msg_env)
                        await ws.send_text(msg_th)
                        await ws.send_text(msg_hl)
                        await ws.send_text(msg_vs)
                    except Exception:
                        disconnected.add(ws)
                self.app.state.ws_clients -= disconnected
