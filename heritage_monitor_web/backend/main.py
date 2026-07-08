import argparse
import asyncio
import os
import sys
import threading
import webbrowser
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from database import init_db, close_db
from routers import api_router


@asynccontextmanager
async def lifespan(application: FastAPI):
    await init_db()
    print("[APP] Database initialized")
    yield
    if application.state.active_reader:
        await application.state.active_reader.stop()
    if application.state.ssh_tunnel:
        print("[SSH] Closing tunnel...")
        application.state.ssh_tunnel.stop()
    await close_db()


app = FastAPI(title="古建筑巡检监控系统", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)

# Serve built frontend (SPA mode — API routes take priority, rest falls back to index.html)
_DIST_DIR = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "frontend", "dist"))
if os.path.isdir(_DIST_DIR):
    assets_dir = os.path.join(_DIST_DIR, "assets")
    if os.path.isdir(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/")
    async def serve_root():
        return FileResponse(os.path.join(_DIST_DIR, "index.html"))

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        file_path = os.path.join(_DIST_DIR, full_path)
        if full_path and os.path.isfile(file_path):
            return FileResponse(file_path)
        return FileResponse(os.path.join(_DIST_DIR, "index.html"))

    print(f"[APP] Frontend served from {_DIST_DIR}")
else:
    print("[APP] No frontend dist/ — API-only mode, use Vite dev server for UI")

app.state.ws_clients = set()
app.state.active_reader = None
app.state.active_session_id = None
app.state._disconnect_timer = None
app.state.board_host = None
app.state.data_port = 9527
app.state.video_port = 9528
app.state.ssh_tunnel = None


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    # Cancel auto-stop timer if a client reconnects
    if app.state._disconnect_timer:
        app.state._disconnect_timer.cancel()
        app.state._disconnect_timer = None
        print("[WS] Auto-stop timer cancelled (client reconnected)")

    app.state.ws_clients.add(ws)
    print(f"[WS] Client connected ({len(app.state.ws_clients)} total)")
    if app.state.active_session_id:
        await ws.send_json({
            "type": "inspection_status",
            "active": True,
            "session_id": app.state.active_session_id,
        })
    try:
        while True:
            data = await ws.receive_json()
    except WebSocketDisconnect:
        pass
    finally:
        app.state.ws_clients.discard(ws)
        remaining = len(app.state.ws_clients)
        print(f"[WS] Client disconnected ({remaining} remaining)")
        # Auto-stop reader if no clients remain after 15 seconds
        if remaining == 0 and app.state.active_reader:
            async def _auto_stop():
                await asyncio.sleep(15)
                if len(app.state.ws_clients) == 0 and app.state.active_reader:
                    print("[WS] Auto-stopping reader (no clients for 15s)")
                    sid = app.state.active_session_id
                    await app.state.active_reader.stop()
                    app.state.active_reader = None
                    app.state.active_session_id = None
                    # Update DB session
                    if sid:
                        from database import get_db
                        import time
                        db = await get_db()
                        cursor = await db.execute(
                            "SELECT start_epoch FROM inspection_sessions WHERE id = ?", (sid,)
                        )
                        row = await cursor.fetchone()
                        if row and row["start_epoch"]:
                            duration = int(time.time() - row["start_epoch"])
                            await db.execute(
                                "UPDATE inspection_sessions SET end_time=datetime('now'), duration=? WHERE id=?",
                                (duration, sid),
                            )
                            await db.commit()
            app.state._disconnect_timer = asyncio.create_task(_auto_stop())


def start_reader(app, session_id, building_id):
    """Start simulator or board reader based on config."""
    if app.state.board_host:
        from board_reader import BoardReader
        reader = BoardReader(
            app, session_id, building_id,
            app.state.board_host,
            app.state.data_port,
            app.state.video_port,
        )
        print(f"[APP] BoardReader mode: {app.state.board_host}")
    else:
        from simulator import Simulator
        reader = Simulator(app, session_id, building_id)
        print("[APP] Simulator mode")
    return reader


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="古建筑巡检 Web 监控系统")
    parser.add_argument("--board", type=str, default=None, help="板卡 IP 地址，不指定则使用数据模拟器")
    parser.add_argument("--port", type=int, default=5000, help="Web 服务端口（默认 5000）")
    parser.add_argument("--data-port", type=int, default=9527, help="板卡数据端口（默认 9527）")
    parser.add_argument("--video-port", type=int, default=9528, help="板卡视频端口（默认 9528）")
    parser.add_argument("--ssh-host", type=str, default=None, help="SSH 跳板机 IP/域名")
    parser.add_argument("--ssh-port", type=int, default=22, help="SSH 端口（默认 22）")
    parser.add_argument("--ssh-user", type=str, default=None, help="SSH 用户名")
    parser.add_argument("--ssh-password", type=str, default=None, help="SSH 密码")
    parser.add_argument("--ssh-key", type=str, default=None, help="SSH 私钥路径")

    args, _ = parser.parse_known_args()

    # --- SSH tunnel mode ---
    if args.ssh_host and args.board:
        import paramiko
        from ssh_tunnel import SSHTunnel

        pkey = None
        if args.ssh_key:
            pkey = paramiko.RSAKey.from_private_key_file(args.ssh_key)
        elif not args.ssh_password:
            default_key = os.path.expanduser("~/.ssh/id_rsa")
            if os.path.exists(default_key):
                pkey = paramiko.RSAKey.from_private_key_file(default_key)

        print(f"[SSH] Connecting to {args.ssh_user}@{args.ssh_host}:{args.ssh_port} ...")
        tunnel = SSHTunnel(
            ssh_host=args.ssh_host, ssh_port=args.ssh_port,
            ssh_user=args.ssh_user, ssh_password=args.ssh_password,
            ssh_pkey=pkey,
        )
        tunnel.start()
        data_remote = args.data_port
        video_remote = args.video_port
        tunnel.forward(19527, args.board, data_remote)
        tunnel.forward(19528, args.board, video_remote)
        print(f"[SSH] Tunnel established:")
        print(f"       localhost:19527 -> {args.board}:{data_remote} (data)")
        print(f"       localhost:19528 -> {args.board}:{video_remote} (video)")

        app.state.ssh_tunnel = tunnel
        app.state.board_host = "127.0.0.1"
        app.state.data_port = 19527
        app.state.video_port = 19528

    elif args.board:
        app.state.board_host = args.board
        app.state.data_port = args.data_port
        app.state.video_port = args.video_port
        print(f"[APP] Board mode: {args.board} (direct TCP, data={args.data_port}, video={args.video_port})")
    else:
        print("[APP] Simulator mode (use --board <IP> for real hardware)")

    import uvicorn
    print(f"[APP] Starting server at http://localhost:{args.port}")
    threading.Timer(1.5, lambda: webbrowser.open(f"http://localhost:{args.port}")).start()
    uvicorn.run(app, host="0.0.0.0", port=args.port)
