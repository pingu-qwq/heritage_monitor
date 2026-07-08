#!/usr/bin/env python3
"""
vision_worker.py —— 视觉推理 worker（板端运行）
==============================================

双通道设计：
  通道 A：作为 TCP 客户端，连接 heritage_monitor (本机 127.0.0.1:9527)
           把检测结果以 JSON 推回 C 主程序
  通道 B：作为 TCP 服务端 (0.0.0.0:9528)
           把带框的 JPEG 帧推送给电脑端 pc_monitor.py

为什么这样设计？
  - 9527 是 C 主程序的 hub，只走轻量 JSON，PC 通过它看所有传感器+检测计数
  - 9528 是视频专用通道，带宽较大（JPEG ~30KB/帧）单独走避免阻塞主数据流
  - PC 端如果不需要看视频可以只连 9527

用法（在板子上，激活 elf-env 后）：
    cd vision_py
    python3 vision_worker.py                            # 默认参数
    python3 vision_worker.py --camera /dev/video0
    python3 vision_worker.py --no-show                  # 板子上不弹窗（无显示器时必须）
    python3 vision_worker.py --no-c-tcp                 # 调试用：不连C主程序
"""
import argparse
import json
import os
import socket
import struct
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

from rknnpool import RknnPoolExecutor
from func import myFunc, LABELS


def parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--camera", default="/dev/video52",
                    help="摄像头节点。先 ls /dev/video* 看可用项；常见 /dev/video0；飞凌官方 demo 是 /dev/video25")
    ap.add_argument("--model",  default="./rknnModel/best.rknn")
    ap.add_argument("--c-host", default="127.0.0.1", help="C 主程序所在地址")
    ap.add_argument("--c-port", type=int, default=9527, help="C 主程序 TCP 端口")
    ap.add_argument("--video-port", type=int, default=9528, help="视频流监听端口")
    ap.add_argument("--tpes",   type=int, default=2)
    ap.add_argument("--no-show", action="store_true", help="板子上不弹本地窗口")
    ap.add_argument("--no-c-tcp", action="store_true", help="调试用：不连 C 主程序")
    ap.add_argument("--save", default="/tmp/vision_last.jpg",
                    help="保存最新一帧，调试用")
    ap.add_argument("--jpeg-quality", type=int, default=75)
    ap.add_argument("--max-fps-video", type=float, default=10,
                    help="视频推流最大 FPS（推理可以更快但视频降帧节带宽）")
    return ap.parse_args()


# ----------------------------------------------------------------------
# 通道 A：TCP 客户端，把检测结果发回 C 主程序
# ----------------------------------------------------------------------

class CMainClient:
    """连接 C 主程序的 9527，发送 vision 检测结果"""
    def __init__(self, host, port, enabled=True):
        self.host = host
        self.port = port
        self.enabled = enabled
        self.sock = None
        self.lock = threading.Lock()
        if self.enabled:
            self._connect()

    def _connect(self):
        for attempt in range(60):    # 最多重试 60×2s = 2 分钟
            try:
                self.sock = socket.create_connection((self.host, self.port), timeout=3)
                self.sock.settimeout(None)
                print(f"[C-TCP] connected to {self.host}:{self.port}")
                return
            except (ConnectionRefusedError, OSError) as e:
                print(f"[C-TCP] connect attempt {attempt+1} failed: {e}, retry in 2s")
                time.sleep(2)
        print("[C-TCP] WARNING: gave up connecting; vision data won't reach C main")
        self.sock = None

    def send_json(self, obj):
        if not self.enabled or self.sock is None:
            return
        line = (json.dumps(obj) + "\n").encode("utf-8")
        with self.lock:
            try:
                self.sock.sendall(line)
            except (BrokenPipeError, OSError) as e:
                print(f"[C-TCP] send failed: {e}, reconnecting...")
                try: self.sock.close()
                except: pass
                self.sock = None
                threading.Thread(target=self._connect, daemon=True).start()


# ----------------------------------------------------------------------
# 通道 B：TCP 视频流服务端
# 协议：每帧 [4字节长度(big-endian uint32)] + [JPEG数据]
# ----------------------------------------------------------------------

class VideoServer:
    def __init__(self, port):
        self.port = port
        self.clients = []
        self.lock = threading.Lock()
        self.running = True
        t = threading.Thread(target=self._accept_loop, daemon=True)
        t.start()

    def _accept_loop(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            srv.bind(("0.0.0.0", self.port))
            srv.listen(4)
        except Exception as e:
            print(f"[VIDEO] bind/listen on :{self.port} failed: {e}")
            return
        print(f"[VIDEO] streaming server listening on 0.0.0.0:{self.port}")
        while self.running:
            try:
                cli, addr = srv.accept()
                print(f"[VIDEO] client connected: {addr[0]}:{addr[1]}")
                with self.lock:
                    self.clients.append(cli)
            except Exception as e:
                print(f"[VIDEO] accept error: {e}")
                time.sleep(1)

    def broadcast_jpeg(self, jpeg_bytes):
        """对所有连接的客户端推一帧 [len][data]"""
        if not self.clients:
            return
        header = struct.pack(">I", len(jpeg_bytes))
        payload = header + jpeg_bytes
        with self.lock:
            dead = []
            for cli in self.clients:
                try:
                    cli.sendall(payload)
                except (BrokenPipeError, OSError) as e:
                    dead.append(cli)
            for cli in dead:
                try: cli.close()
                except: pass
                self.clients.remove(cli)
                print(f"[VIDEO] client disconnected (now {len(self.clients)} left)")


# ----------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------

def build_det_payload(orig_w, orig_h, dets, fcnt, total_ms):
    return {
        "type":     "vision",
        "valid":    True,
        "ts":       int(time.time()),
        "fcnt":     fcnt,
        "w":        orig_w,
        "h":        orig_h,
        "infer_ms": int(total_ms),
        "total_ms": int(total_ms),
        "dets": [
            {
                "cls":   int(c),
                "label": LABELS[int(c)] if int(c) < len(LABELS) else f"cls{int(c)}",
                "conf":  float(conf),
                "x1":    int(x1), "y1": int(y1),
                "x2":    int(x2), "y2": int(y2),
            }
            for (x1, y1, x2, y2, conf, c) in dets
        ],
    }


def main():
    args = parse_args()

    if not Path(args.model).exists():
        print(f"FATAL: model not found: {args.model}")
        sys.exit(1)

    # ==================== 修改开始：摄像头打开部分 ====================
    cap = cv2.VideoCapture(args.camera, cv2.CAP_V4L2)
    if not cap.isOpened():
        print(f"FATAL: cannot open {args.camera}")
        sys.exit(1)

    # 关键：UVC 摄像头显式设 MJPG，1280x720 才能跑 30fps
    fourcc = cv2.VideoWriter_fourcc(*'MJPG')
    cap.set(cv2.CAP_PROP_FOURCC, fourcc)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH,  1280)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    cap.set(cv2.CAP_PROP_FPS,          30)
    cap.set(cv2.CAP_PROP_BUFFERSIZE,   1)

    # 第一帧 warmup（UVC 启流有延迟，第一帧可能失败）
    for _ in range(5):
        ok, _ = cap.read()
        if ok:
            break
        time.sleep(0.1)
    if not ok:
        print(f"FATAL: {args.camera} opened but no frames")
        cap.release()
        sys.exit(1)

    print(f"[CAM] opened {args.camera} MJPG 1280x720")
    # ==================== 修改结束：摄像头打开部分 ====================

    print(f"[RKNN] loading {args.model} with {args.tpes} workers ...")
    pool = RknnPoolExecutor(args.model, args.tpes, myFunc)

    c_client    = CMainClient(args.c_host, args.c_port, enabled=not args.no_c_tcp)
    video_srv   = VideoServer(args.video_port)

    # 预填充流水线
    for _ in range(args.tpes + 1):
        ok, frame = cap.read()
        if not ok:
            print("FATAL: camera read failed")
            cap.release(); pool.release()
            sys.exit(1)
        pool.put(frame)

    print(f"[MAIN] running. Press 'q' in window to quit (or Ctrl+C)")
    fcnt = 0
    fps_t0 = time.time(); fps_frames = 0
    last_video_send = 0
    video_interval = 1.0 / max(args.max_fps_video, 1.0)

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                time.sleep(0.02)
                continue
            t_in = time.time()
            pool.put(frame)
            res, ok2 = pool.get()
            if not ok2:
                continue
            annotated, dets = res
            t_out = time.time()
            fcnt += 1
            fps_frames += 1

            # ============ 通道 A：发检测 JSON 给 C 主程序 ============
            payload = build_det_payload(
                orig_w=annotated.shape[1],
                orig_h=annotated.shape[0],
                dets=dets, fcnt=fcnt,
                total_ms=(t_out - t_in) * 1000,
            )
            c_client.send_json(payload)

            # 调试输出
            if dets:
                print(f"[DET] frame={fcnt} found {len(dets)}: " +
                      ", ".join(f"{LABELS[int(c)]}({conf:.2f})"
                                for x1,y1,x2,y2,conf,c in dets))
            else:
                if fcnt % 30 == 0:
                    print(f"[DET] frame={fcnt} no detections")

            # ============ 通道 B：推 JPEG 帧给 PC ============
            now = time.time()
            if now - last_video_send >= video_interval:
                last_video_send = now
                # 缩小一点节省带宽（PC 端会自己 resize 显示）
                disp = cv2.resize(annotated, (640, 360))
                ok_enc, jpeg = cv2.imencode(".jpg", disp,
                    [cv2.IMWRITE_JPEG_QUALITY, args.jpeg_quality])
                if ok_enc:
                    video_srv.broadcast_jpeg(jpeg.tobytes())

            # 保存最新一帧到本地（调试用）
            if args.save and fcnt % 5 == 0:
                cv2.imwrite(args.save, annotated,
                            [cv2.IMWRITE_JPEG_QUALITY, 80])

            # 板子本地显示（如果有 X-display）
            if not args.no_show:
                cv2.imshow("vision_worker (q to quit)", annotated)
                if (cv2.waitKey(1) & 0xFF) == ord("q"):
                    break

            # 每 30 帧打印一次帧率
            if fps_frames >= 30:
                dt = time.time() - fps_t0
                print(f"[FPS] {fps_frames / dt:.1f} | clients_video={len(video_srv.clients)}")
                fps_t0 = time.time(); fps_frames = 0
    except KeyboardInterrupt:
        print("\n[MAIN] Ctrl+C")
    finally:
        video_srv.running = False
        cap.release()
        pool.release()
        if not args.no_show:
            cv2.destroyAllWindows()
        print("[MAIN] bye")


if __name__ == "__main__":
    main()