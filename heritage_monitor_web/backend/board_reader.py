import asyncio
import json
import struct
import time


class BoardReader:
    def __init__(self, app, session_id, building_id, board_host,
                 data_port=9527, video_port=9528):
        self.app = app
        self.session_id = session_id
        self.building_id = building_id
        self.board_host = board_host
        self.data_port = data_port
        self.video_port = video_port
        self.running = False
        self.started_at = time.time()
        self._latest_dets = []
        self._tasks = []

    async def _get_building_name(self):
        from database import get_db
        db = await get_db()
        cursor = await db.execute("SELECT name FROM buildings WHERE id=?", (self.building_id,))
        row = await cursor.fetchone()
        return row["name"] if row else "Unknown"

    async def _connect(self, host, port, name):
        while self.running:
            try:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(host, port), timeout=5
                )
                print(f"[BoardReader] {name} connected to {host}:{port}")
                return reader, writer
            except (ConnectionRefusedError, OSError, asyncio.TimeoutError) as e:
                print(f"[BoardReader] {name} connect failed: {e}, retry in 3s")
                await asyncio.sleep(3)

    async def _data_loop(self):
        while self.running:
            reader, writer = await self._connect(
                self.board_host, self.data_port, "DATA"
            )
            buf = b""
            try:
                while self.running:
                    chunk = await reader.read(65536)
                    if not chunk:
                        print("[BoardReader] DATA server closed")
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            msg = json.loads(line.decode("utf-8"))
                            await self._handle_json(msg)
                        except json.JSONDecodeError as e:
                            print(f"[BoardReader] bad json: {e}")
            except OSError as e:
                print(f"[BoardReader] DATA error: {e}")
            finally:
                try:
                    writer.close()
                except Exception:
                    pass
            if not self.running:
                break
            await asyncio.sleep(2)

    async def _video_loop(self):
        while self.running:
            reader, writer = await self._connect(
                self.board_host, self.video_port, "VIDEO"
            )
            try:
                while self.running:
                    hdr = await reader.readexactly(4)
                    (length,) = struct.unpack(">I", hdr)
                    if length <= 0 or length > 10_000_000:
                        raise OSError(f"bad length: {length}")
                    data = await reader.readexactly(length)
                    await self._handle_jpeg(data)
            except asyncio.IncompleteReadError:
                print("[BoardReader] VIDEO connection lost")
            except OSError as e:
                print(f"[BoardReader] VIDEO error: {e}")
            finally:
                try:
                    writer.close()
                except Exception:
                    pass
            if not self.running:
                break
            await asyncio.sleep(3)

    async def _handle_json(self, msg):
        t = msg.get("type")
        ts = time.time()

        if t == "thermal":
            payload = {
                "pixels": msg.get("pixels", []),
                "min": msg.get("min", 0),
                "max": msg.get("max", 0),
                "avg": msg.get("avg", 0),
                "anomaly": msg.get("anomaly", 0),
                "timestamp": ts,
            }
            await self._broadcast("thermal_update", payload)

        elif t == "env":
            payload = {**msg, "timestamp": ts}
            await self._broadcast("env_update", payload)

        elif t == "health":
            payload = {
                "level": msg.get("level", 0),
                "label": ["GOOD", "WARNING", "DANGER"][min(msg.get("level", 0), 2)],
                "reason": msg.get("reason", ""),
                "timestamp": ts,
            }
            await self._broadcast("health_update", payload)

        elif t == "vision":
            dets = msg.get("dets", [])
            self._latest_dets = dets if isinstance(dets, list) else []
            payload = {
                "image": "",
                "detections": self._latest_dets,
                "infer_ms": msg.get("infer_ms", 0),
                "timestamp": ts,
            }
            await self._broadcast("vision_update", payload)
        else:
            return

        await self._save_reading(t, ts, msg)

    async def _handle_jpeg(self, jpeg_bytes):
        ts = time.time()
        meta = json.dumps({
            "detections": self._latest_dets,
            "timestamp": ts,
        }).encode("utf-8")
        # Binary frame: 4-byte meta length (big-endian) + meta JSON + JPEG
        payload = struct.pack(">I", len(meta)) + meta + jpeg_bytes

        disconnected = set()
        # Parallel fan-out to all clients
        results = await asyncio.gather(
            *[self._send_binary(ws, payload) for ws in self.app.state.ws_clients],
            return_exceptions=True,
        )
        for ws, r in zip(list(self.app.state.ws_clients), results):
            if isinstance(r, Exception):
                disconnected.add(ws)
        self.app.state.ws_clients -= disconnected

        # Save without image blob (too large for DB)
        await self._save_reading("vision", ts, {
            "image": "",
            "detections": self._latest_dets,
            "timestamp": ts,
        })

    async def _broadcast(self, msg_type, data):
        msg = json.dumps({"type": msg_type, "data": data})
        disconnected = set()
        results = await asyncio.gather(
            *[self._send_text(ws, msg) for ws in self.app.state.ws_clients],
            return_exceptions=True,
        )
        for ws, r in zip(list(self.app.state.ws_clients), results):
            if isinstance(r, Exception):
                disconnected.add(ws)
        self.app.state.ws_clients -= disconnected

    async def _send_text(self, ws, msg):
        await ws.send_text(msg)

    async def _send_binary(self, ws, data):
        await ws.send_bytes(data)

    async def _save_reading(self, rtype, ts, data):
        from database import get_db
        try:
            db = await get_db()
            await db.execute(
                "INSERT INTO sensor_readings (session_id, timestamp, type, data_json) "
                "VALUES (?, ?, ?, ?)",
                (self.session_id, ts, rtype, json.dumps(data)),
            )
            await db.commit()
        except Exception as e:
            print(f"[BoardReader] DB write error: {e}")

    async def start(self):
        self.running = True
        self.started_at = time.time()
        building_name = await self._get_building_name()
        print(f"[BoardReader] Starting data + video tasks for {self.board_host}")

        self._tasks = [
            asyncio.create_task(self._data_loop()),
            asyncio.create_task(self._video_loop()),
        ]

        await self._broadcast("inspection_status", {
            "active": True,
            "session_id": self.session_id,
            "building_name": building_name,
            "elapsed_seconds": 0,
        })

    async def stop(self):
        self.running = False
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        print("[BoardReader] Stopped")
