#!/usr/bin/env python3
"""
pc_monitor.py —— 电脑端监控（三窗口）
======================================

连接到板子的两个端口：
  9527 (TCP, JSON Lines)：环境数据 / 热成像 / 健康评估 / 检测计数
  9528 (TCP, [4字节长度][JPEG])：摄像头视频流（带 YOLOv8 检测框）

显示三个 OpenCV 窗口：
  - "Camera"   : 实时摄像头画面 + 检测框
  - "Thermal"  : 32×24 红外伪彩色
  - "Sensors"  : 所有传感器数据 + 健康评估文字面板

用法：
    python3 pc_monitor.py 192.168.1.100
    python3 pc_monitor.py 192.168.1.100 --no-video       # 只看数据
    python3 pc_monitor.py 192.168.1.100 --csv pc.csv
"""
import argparse
import csv
import json
import socket
import struct
import sys
import threading
import time
from datetime import datetime

import numpy as np

try:
    import cv2
except ImportError:
    print("FATAL: opencv-python not installed")
    print("  pip3 install opencv-python numpy")
    sys.exit(1)


# ----------------------------------------------------------------------
# 网络层
# ----------------------------------------------------------------------

def connect_retry(host, port, name, retry_s=3):
    while True:
        try:
            s = socket.create_connection((host, port), timeout=5)
            s.settimeout(None)
            print(f"[{name}] connected to {host}:{port}")
            return s
        except (ConnectionRefusedError, OSError, socket.timeout) as e:
            print(f"[{name}] connect failed: {e}, retry in {retry_s}s")
            time.sleep(retry_s)


def json_reader(host, port, state, stop_evt):
    """连接 9527 解 JSON Lines，填进 state[]"""
    while not stop_evt.is_set():
        sock = connect_retry(host, port, "DATA")
        buf = b""
        try:
            while not stop_evt.is_set():
                chunk = sock.recv(65536)
                if not chunk:
                    print("[DATA] server closed")
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        msg = json.loads(line.decode("utf-8"))
                        t = msg.get("type")
                        if t in ("env", "thermal", "health", "vision"):
                            state[t] = msg
                    except json.JSONDecodeError as e:
                        print(f"[DATA] bad json: {e}")
        except OSError as e:
            print(f"[DATA] error: {e}")
        finally:
            try: sock.close()
            except: pass
        if stop_evt.is_set(): break
        print("[DATA] reconnecting in 2s ...")
        time.sleep(2)


def video_reader(host, port, video_state, stop_evt):
    """连接 9528 拉 JPEG 流，每帧解出后存 video_state['frame']"""
    while not stop_evt.is_set():
        sock = connect_retry(host, port, "VIDEO")
        try:
            while not stop_evt.is_set():
                # 读 4 字节长度
                hdr = b""
                while len(hdr) < 4:
                    chunk = sock.recv(4 - len(hdr))
                    if not chunk:
                        raise OSError("eof")
                    hdr += chunk
                (length,) = struct.unpack(">I", hdr)
                if length <= 0 or length > 10_000_000:
                    raise OSError(f"bad length: {length}")
                # 读 JPEG body
                data = b""
                while len(data) < length:
                    chunk = sock.recv(length - len(data))
                    if not chunk:
                        raise OSError("eof on body")
                    data += chunk
                arr = np.frombuffer(data, dtype=np.uint8)
                img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                if img is not None:
                    video_state["frame"] = img
                    video_state["ts"] = time.time()
        except OSError as e:
            print(f"[VIDEO] error: {e}, reconnect")
        finally:
            try: sock.close()
            except: pass
        if stop_evt.is_set(): break
        time.sleep(2)


# ----------------------------------------------------------------------
# 渲染：热成像
# ----------------------------------------------------------------------

def render_thermal(pixels, t_min, t_max, t_avg, anomaly):
    mat = np.reshape(pixels, (24, 32))
    if t_max == t_min:
        norm = np.zeros((24, 32), dtype=np.uint8)
    else:
        norm = np.uint8(np.clip((mat - t_min) / (t_max - t_min) * 255, 0, 255))
    big = cv2.resize(norm, (480, 360), interpolation=cv2.INTER_CUBIC)
    color = cv2.applyColorMap(big, cv2.COLORMAP_JET)
    cv2.putText(color, f"Max: {t_max:.1f}C", (10, 28),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
    cv2.putText(color, f"Min: {t_min:.1f}C", (10, 56),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 0, 0), 2)
    cv2.putText(color, f"Avg: {t_avg:.1f}C", (10, 84),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    color_anom = (0, 255, 255) if anomaly > 8 else (255, 255, 255)
    cv2.putText(color, f"Anom: +{anomaly:.1f}C", (10, 112),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, color_anom, 2)
    return color


# ----------------------------------------------------------------------
# 渲染：传感器数据面板（纯 ASCII，无中文，避免 OpenCV 乱码）
# ----------------------------------------------------------------------

def render_panel(state):
    panel = np.zeros((460, 580, 3), dtype=np.uint8)
    panel[:] = (32, 32, 32)
    font = cv2.FONT_HERSHEY_SIMPLEX
    y = [26]
    line_h = 22

    def put(text, color=(220, 220, 220), size=0.55):
        cv2.putText(panel, text, (12, y[0]), font, size, color, 1, cv2.LINE_AA)
        y[0] += line_h

    # Health
    health = state.get("health", {})
    lvl = health.get("level", 0)
    colors = [(80, 255, 80), (0, 200, 255), (0, 60, 255)]
    labels = ["GOOD", "WARNING", "DANGER"]
    lvl_color = colors[min(lvl, 2)]
    put(f"Health: {labels[min(lvl, 2)]}", lvl_color, 0.7)
    reason = health.get("reason", "")
    if reason:
        for chunk in [reason[i:i+72] for i in range(0, len(reason), 72)]:
            put(f"  {chunk}", lvl_color, 0.42)
    cv2.line(panel, (10, y[0] - 14), (570, y[0] - 14), (90, 90, 90), 1)
    y[0] += 4

    env = state.get("env", {})
    sh = env.get("sht30", {})
    mq = env.get("mq135", {})
    to = env.get("tof", {})

    if sh.get("valid"):
        put(f"SHT30:  T={sh.get('t', 0):6.2f}C   RH={sh.get('rh', 0):5.1f}%")
    else:
        put("SHT30:  [N/A]", (120, 120, 120))

    if mq.get("valid"):
        ratio = mq.get('ratio', 0)
        nh3   = mq.get('nh3', 0)
        lbl   = mq.get('label', '?')
        # 颜色按空气质量等级
        lvl_air = mq.get('level', 0)
        if   lvl_air <= 1: ac = (80, 255, 80)
        elif lvl_air <= 3: ac = (0, 200, 255)
        else:              ac = (0, 60, 255)
        put(f"MQ135:  Rs/R0={ratio:.2f}  Air=[{lbl}]", ac)
        put(f"        NH3={nh3:5.1f} ppm   V={mq.get('v', 0):.3f}V")
    else:
        put("MQ135:  [N/A]", (120, 120, 120))

    if to.get("valid"):
        state_id = to.get("state", 0)
        sname = ["learn", "idle", "ACTIVE"][min(state_id, 2)]
        sc = (180, 180, 180) if state_id <= 1 else (0, 160, 255)
        put(f"TOF:    dist={to.get('dist', 0):4d}mm   base={to.get('baseline', 0):4d}mm")
        put(f"        depth={to.get('depth', 0):+4d}mm   state={sname}", sc)
        if state_id == 2:
            put(f"        SCANNING crack: max_depth={to.get('cur_max_depth', 0)}mm "
                f"dur={to.get('cur_dur_ms', 0)}ms", (0, 160, 255))
        put(f"        total_cracks={to.get('crack_count', 0)}  "
            f"last_width={to.get('cur_width', 0)}mm")
    else:
        put("TOF:    [N/A]", (120, 120, 120))

    th = state.get("thermal", {})
    if th.get("valid"):
        put(f"MLX:    min={th.get('min', 0):5.1f}  max={th.get('max', 0):5.1f}  "
            f"avg={th.get('avg', 0):5.1f}  d={th.get('anomaly', 0):4.1f}C")
    else:
        put("MLX:    [N/A]", (120, 120, 120))

    vs = state.get("vision", {})
    if vs.get("valid"):
        dets = vs.get("dets", [])
        ic = (80, 255, 255) if dets else (180, 180, 180)
        put(f"VIS:    {len(dets)} det / infer={vs.get('infer_ms', 0)}ms", ic)
        for d in dets[:3]:
            put(f"        {d['label']:10s} {d['conf']:.2f} "
                f"@ ({d['x1']:4d},{d['y1']:4d}) ({d['x2']:4d},{d['y2']:4d})", ic)
    else:
        put("VIS:    [N/A]", (120, 120, 120))

    # 底部时间戳
    cv2.putText(panel, time.strftime("%Y-%m-%d %H:%M:%S"),
                (12, 445), font, 0.5, (140, 140, 140), 1, cv2.LINE_AA)
    return panel


# ----------------------------------------------------------------------
# CSV
# ----------------------------------------------------------------------

CSV_FIELDS = ["ts_pc", "ts_dev", "level", "reason",
              "t", "rh",
              "mq_v", "mq_ratio", "nh3", "air_level", "air_label",
              "dist", "baseline", "depth", "state", "cur_max_depth",
              "cur_dur_ms", "cur_width", "crack_count",
              "tmin", "tmax", "tavg", "tanom",
              "vis_n", "vis_top_label", "vis_top_conf"]


def open_csv(path):
    import os
    exists = os.path.exists(path) and os.path.getsize(path) > 0
    f = open(path, "a", newline="")
    w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
    if not exists:
        w.writeheader()
    return f, w


def write_csv(writer, state):
    env = state.get("env", {})
    sh = env.get("sht30", {})
    mq = env.get("mq135", {})
    to = env.get("tof", {})
    th = state.get("thermal", {})
    hl = state.get("health", {})
    vs = state.get("vision", {})
    dets = vs.get("dets", []) if vs.get("valid") else []
    top = max(dets, key=lambda d: d["conf"]) if dets else None
    row = {
        "ts_pc": int(time.time()),
        "ts_dev": env.get("ts", ""),
        "level": hl.get("level", ""),
        "reason": hl.get("reason", ""),
    }
    if sh.get("valid"):
        row["t"]  = sh.get("t", "")
        row["rh"] = sh.get("rh", "")
    if mq.get("valid"):
        row["mq_v"]      = mq.get("v", "")
        row["mq_ratio"]  = mq.get("ratio", "")
        row["nh3"]       = mq.get("nh3", "")
        row["air_level"] = mq.get("level", "")
        row["air_label"] = mq.get("label", "")
    if to.get("valid"):
        for k in ("dist", "baseline", "depth", "state",
                  "cur_max_depth", "cur_dur_ms", "cur_width", "crack_count"):
            row[k if k in ("state", "cur_max_depth", "cur_dur_ms",
                           "cur_width", "crack_count") else k] = to.get(k, "")
    if th.get("valid"):
        row["tmin"] = th.get("min", "")
        row["tmax"] = th.get("max", "")
        row["tavg"] = th.get("avg", "")
        row["tanom"] = th.get("anomaly", "")
    row["vis_n"] = len(dets)
    if top:
        row["vis_top_label"] = top["label"]
        row["vis_top_conf"]  = top["conf"]
    writer.writerow(row)


# ----------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("host", help="板子 IP")
    ap.add_argument("--data-port",  type=int, default=9527)
    ap.add_argument("--video-port", type=int, default=9528)
    ap.add_argument("--csv", default="pc_log.csv")
    ap.add_argument("--no-video", action="store_true",
                    help="不打开视频窗口（节省带宽 / 无 GUI 环境）")
    args = ap.parse_args()

    state = {"env": {}, "thermal": {}, "health": {}, "vision": {}}
    video_state = {"frame": None, "ts": 0}
    stop_evt = threading.Event()

    # 数据线程
    t_data = threading.Thread(
        target=json_reader,
        args=(args.host, args.data_port, state, stop_evt),
        daemon=True)
    t_data.start()

    # 视频线程
    if not args.no_video:
        t_video = threading.Thread(
            target=video_reader,
            args=(args.host, args.video_port, video_state, stop_evt),
            daemon=True)
        t_video.start()

    csv_fp, csv_wr = open_csv(args.csv)
    print(f"[CSV] -> {args.csv}")
    print(f"[GUI] press 'q' in any window to quit")

    last_csv_t = 0
    last_console_t = 0
    thermal_img = None
    panel_img = None

    try:
        while True:
            now = time.time()
            # 渲染面板和热成像
            panel_img = render_panel(state)
            th = state.get("thermal", {})
            if th.get("valid") and th.get("pixels"):
                thermal_img = render_thermal(
                    th["pixels"], th["min"], th["max"],
                    th["avg"], th["anomaly"])

            # 显示
            cv2.imshow("Sensors", panel_img)
            if thermal_img is not None:
                cv2.imshow("Thermal", thermal_img)
            if not args.no_video and video_state["frame"] is not None:
                if now - video_state["ts"] < 5:    # 5秒没新帧就不显示了
                    cv2.imshow("Camera", video_state["frame"])

            # 控制台一秒打印一次摘要
            if now - last_console_t >= 1.0:
                last_console_t = now
                env = state.get("env", {})
                sh, mq, to = env.get("sht30", {}), env.get("mq135", {}), env.get("tof", {})
                vs = state.get("vision", {})
                hl = state.get("health", {})
                line = f"[{datetime.now().strftime('%H:%M:%S')}] "
                if sh.get("valid"):
                    line += f"T={sh.get('t',0):.1f}C RH={sh.get('rh',0):.0f}% "
                if mq.get("valid"):
                    line += f"Air=[{mq.get('label','?')}] NH3={mq.get('nh3',0):.0f}ppm "
                if to.get("valid"):
                    line += f"d={to.get('dist',0)}mm "
                if vs.get("valid"):
                    line += f"det={len(vs.get('dets',[]))} "
                line += f"H=[{['GOOD','WARN','DANG'][min(hl.get('level',0),2)]}]"
                print(line)

            # CSV 每秒一行
            if now - last_csv_t >= 1.0:
                last_csv_t = now
                write_csv(csv_wr, state)
                csv_fp.flush()

            # 按键
            key = cv2.waitKey(50) & 0xFF
            if key == ord('q'):
                print("[GUI] quit by user")
                break
    except KeyboardInterrupt:
        print("\n[MAIN] interrupted")
    finally:
        stop_evt.set()
        csv_fp.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
