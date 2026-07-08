"""
func_yolov8_optimize.py —— YOLOv8 推理回调（自动适配多种模型输出格式）

支持三种 RKNN 模型导出格式：
  [A] 原始 ultralytics:     1 个输出  shape=(1, nc+4, 8400)
  [B] airockchip 6-branch:  6 个输出  3×(1,nc,H,W) + 3×(1,64,H,W)
  [C] airockchip 9-branch:  9 个输出  上面 6 个 + 3×score_sum

启动时第一帧推理后会自动探测格式并打印。
"""
import os
import cv2
import numpy as np

# ==== 可调参数 ====
INPUT_SIZE   = 640
CONF_THRESH  = 0.05
NMS_THRESH   = 0.45
MAX_DET      = 32

LABELS = ["moss"]

_label_paths = [
    "./rknnModel/labels.txt",
    "./labels.txt",
    "/userdata/models/labels.txt",
]
for _p in _label_paths:
    if os.path.exists(_p):
        with open(_p) as f:
            _names = [ln.strip() for ln in f if ln.strip()]
        if _names:
            LABELS = _names
            print(f"[YOLOv8] loaded {len(LABELS)} labels from {_p}: {LABELS}")
            break

# 探测后的格式
_OUT_FORMAT = None       # "single" / "6branch" / "9branch"
_OUT_INFO   = None       # 记录 shape 便于打印


def sigmoid(x):
    # 防溢出
    x = np.clip(x, -50, 50)
    return 1.0 / (1.0 + np.exp(-x))


def letterbox(img, target=INPUT_SIZE):
    h, w = img.shape[:2]
    scale = min(target / w, target / h)
    new_w, new_h = int(w * scale), int(h * scale)
    dx, dy = (target - new_w) // 2, (target - new_h) // 2
    resized = cv2.resize(img, (new_w, new_h))
    canvas = np.full((target, target, 3), 114, dtype=np.uint8)
    canvas[dy:dy + new_h, dx:dx + new_w] = resized
    return canvas, scale, dx, dy


# -----------------------------------------------------------
# 自动探测模型输出格式
# -----------------------------------------------------------
def detect_format(outputs):
    """根据 outputs 数量和 shape 自动判定格式"""
    global _OUT_FORMAT, _OUT_INFO
    if _OUT_FORMAT is not None:
        return
    n = len(outputs)
    shapes = [tuple(o.shape) for o in outputs]
    _OUT_INFO = shapes

    if n == 1:
        # 单输出：(1, nc+4, 8400) 或 (1, 8400, nc+4)
        _OUT_FORMAT = "single"
    elif n in (6, 9):
        # 6 个：3 个 score (1,nc,H,W) + 3 个 box (1,64,H,W)
        # 9 个：再加 3 个 score_sum (1,1,H,W)
        _OUT_FORMAT = "6branch" if n == 6 else "9branch"
    elif n == 3:
        # 罕见：未拆开但分三尺度 [(1, nc+4, H, W)] × 3
        _OUT_FORMAT = "3scale"
    else:
        # 兜底：当作 6branch 试试
        _OUT_FORMAT = "6branch"
    print(f"[YOLOv8] detected output format: {_OUT_FORMAT}, shapes={shapes}")


# -----------------------------------------------------------
# 格式 A: 单输出 (1, nc+4, 8400) 或 (1, 8400, nc+4)
# -----------------------------------------------------------
def postprocess_single(outputs, scale, dx, dy, orig_w, orig_h, nc):
    out = outputs[0]
    #----------------------------------------------------
    if not hasattr(postprocess_single, '_n'):
        postprocess_single._n = 0
    postprocess_single._n += 1
    if postprocess_single._n % 60 == 0:
        print(f"[DBG] raw output shape={out.shape} range=[{out.min():.3f}, {out.max():.3f}] mean={out.mean():.3f}")
        # 显示原始 9 维各通道的范围
        pred_dbg = out[0]   # (9, 8400)
        for c in range(min(9, pred_dbg.shape[0])):
            vals = pred_dbg[c]
            print(f"      ch[{c}]: min={vals.min():.3f} max={vals.max():.3f} >0.1count={(vals>0.1).sum()}")
    
    #----------------------------------------------------
    if out.ndim == 3 and out.shape[1] == nc + 4:
        # (1, nc+4, 8400) -> 转置
        pred = out[0].T   # (8400, nc+4)
    elif out.ndim == 3 and out.shape[2] == nc + 4:
        pred = out[0]     # (8400, nc+4)
    else:
        # 不规则，按最后一维当类
        pred = out.reshape(-1, out.shape[-1])

    # 前 4 维是 box（cx, cy, w, h），后 nc 维是类别 score（已 sigmoid 或未）
    boxes_xywh = pred[:, :4]
    scores = pred[:, 4:4 + nc]
    # 大部分原始 ultralytics 输出已 sigmoid 过；如果是 logit，conf 都 > 1 这里也无碍
    if scores.max() > 1.5:
        scores = sigmoid(scores)
    cls_id = scores.argmax(axis=1)
    cls_conf = scores.max(axis=1)
    mask = cls_conf >= CONF_THRESH
    if not mask.any():
        return []
    bx = boxes_xywh[mask]
    cf = cls_conf[mask]
    ci = cls_id[mask]
    # cx,cy,w,h -> x1,y1,x2,y2
    x1 = bx[:, 0] - bx[:, 2] / 2
    y1 = bx[:, 1] - bx[:, 3] / 2
    x2 = bx[:, 0] + bx[:, 2] / 2
    y2 = bx[:, 1] + bx[:, 3] / 2
    return _unletterbox_and_nms(x1, y1, x2, y2, cf, ci, scale, dx, dy, orig_w, orig_h)


# -----------------------------------------------------------
# 格式 B/C: 6 或 9 输出，DFL 编码
# -----------------------------------------------------------
def dfl_decode(box_raw):
    """box_raw: (4, 16, N)  → (4, N)"""
    x = box_raw.astype(np.float32)
    x = x - x.max(axis=1, keepdims=True)
    e = np.exp(x)
    p = e / e.sum(axis=1, keepdims=True)
    bins = np.arange(16, dtype=np.float32).reshape(1, 16, 1)
    return (p * bins).sum(axis=1)


def postprocess_multi(outputs, scale, dx, dy, orig_w, orig_h, nc, has_sum):
    """6 或 9 输出格式"""
    strides = [8, 16, 32]
    all_x1, all_y1, all_x2, all_y2, all_conf, all_cls = [], [], [], [], [], []

    # 9-branch 时输出顺序可能是 [s8, b8, sum8, s16, b16, sum16, s32, b32, sum32]
    # 或 [s8, b8, s16, b16, s32, b32, sum8, sum16, sum32]
    # 我们按 score 形状是 (1,nc,H,W)、box 是 (1,64,H,W)、sum 是 (1,1,H,W) 来识别
    scores_list, boxes_list = [], []
    for o in outputs:
        if o.ndim != 4:
            continue
        c = o.shape[1]
        if c == 64:
            boxes_list.append(o)
        elif c == nc:
            scores_list.append(o)
        elif c == 1 and has_sum:
            pass  # sum 用不到
    # 按特征图大小（H）从大到小排序，对应 stride 8/16/32
    scores_list.sort(key=lambda x: -x.shape[2])
    boxes_list.sort(key=lambda x: -x.shape[2])

    if len(scores_list) != 3 or len(boxes_list) != 3:
        # 也许 nc 猜错了，回退：按 channel 不是 64 的当 score
        scores_list, boxes_list = [], []
        for o in outputs:
            if o.ndim != 4: continue
            c = o.shape[1]
            if c == 64:
                boxes_list.append(o)
            elif c > 1:
                scores_list.append(o)
        scores_list.sort(key=lambda x: -x.shape[2])
        boxes_list.sort(key=lambda x: -x.shape[2])
        if len(scores_list) != 3 or len(boxes_list) != 3:
            return []

    for branch in range(3):
        score = scores_list[branch]   # (1, nc, H, W)
        box   = boxes_list[branch]    # (1, 64, H, W)
        stride = strides[branch]
        nc_local = score.shape[1]
        grid_h, grid_w = score.shape[2], score.shape[3]
        N = grid_h * grid_w

        sc = score.reshape(nc_local, N)
        if sc.max() > 1.5:    # 还没 sigmoid
            sc = sigmoid(sc)
        cls_id = sc.argmax(axis=0)
        cls_conf = sc.max(axis=0)
        mask = cls_conf >= CONF_THRESH
        if not mask.any():
            continue

        bx = box.reshape(4, 16, N)[:, :, mask]
        ltrb = dfl_decode(bx)   # (4, K)

        idx = np.where(mask)[0]
        gy = (idx // grid_w).astype(np.float32)
        gx = (idx %  grid_w).astype(np.float32)
        cx = (gx + 0.5) * stride
        cy = (gy + 0.5) * stride

        x1 = cx - ltrb[0] * stride
        y1 = cy - ltrb[1] * stride
        x2 = cx + ltrb[2] * stride
        y2 = cy + ltrb[3] * stride

        all_x1.append(x1); all_y1.append(y1)
        all_x2.append(x2); all_y2.append(y2)
        all_conf.append(cls_conf[mask])
        all_cls.append(cls_id[mask])

    if not all_x1:
        return []
    x1 = np.concatenate(all_x1); y1 = np.concatenate(all_y1)
    x2 = np.concatenate(all_x2); y2 = np.concatenate(all_y2)
    cf = np.concatenate(all_conf); ci = np.concatenate(all_cls)
    return _unletterbox_and_nms(x1, y1, x2, y2, cf, ci, scale, dx, dy, orig_w, orig_h)


# -----------------------------------------------------------
# Letterbox 反算 + NMS
# -----------------------------------------------------------
def _unletterbox_and_nms(x1, y1, x2, y2, cf, ci, scale, dx, dy, orig_w, orig_h):
    x1 = np.clip((x1 - dx) / scale, 0, orig_w)
    y1 = np.clip((y1 - dy) / scale, 0, orig_h)
    x2 = np.clip((x2 - dx) / scale, 0, orig_w)
    y2 = np.clip((y2 - dy) / scale, 0, orig_h)

    boxes = np.stack([x1, y1, x2 - x1, y2 - y1], axis=1)  # (x, y, w, h)
    keep = cv2.dnn.NMSBoxes(boxes.tolist(), cf.tolist(),
                             CONF_THRESH, NMS_THRESH)
    if len(keep) == 0:
        return []
    keep = np.array(keep).flatten()[:MAX_DET]
    return [(float(x1[k]), float(y1[k]), float(x2[k]), float(y2[k]),
             float(cf[k]), int(ci[k])) for k in keep]


# -----------------------------------------------------------
# 统一入口
# -----------------------------------------------------------
def postprocess(outputs, scale, dx, dy, orig_w, orig_h):
    detect_format(outputs)
    nc = len(LABELS)
    if _OUT_FORMAT == "single":
        return postprocess_single(outputs, scale, dx, dy, orig_w, orig_h, nc)
    elif _OUT_FORMAT == "6branch":
        return postprocess_multi(outputs, scale, dx, dy, orig_w, orig_h, nc, has_sum=False)
    elif _OUT_FORMAT == "9branch":
        return postprocess_multi(outputs, scale, dx, dy, orig_w, orig_h, nc, has_sum=True)
    else:
        return postprocess_multi(outputs, scale, dx, dy, orig_w, orig_h, nc, has_sum=False)


def draw_dets(img, dets):
    palette = [
        (0, 165, 255),    # Alkali  - orange
        (0, 0, 255),      # Crack   - red
        (255, 255, 0),    # Miss    - cyan
        (0, 255, 0),      # Moss    - green
        (255, 0, 255),    # Water_Erosion - magenta
    ]
    for x1, y1, x2, y2, conf, cls in dets:
        cls = int(cls)
        x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
        color = palette[cls % len(palette)] if cls < 100 else (255, 255, 255)
        cv2.rectangle(img, (x1, y1), (x2, y2), color, 2)
        name = LABELS[cls] if cls < len(LABELS) else f"cls{cls}"
        label = f"{name} {conf:.2f}"
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        cv2.rectangle(img, (x1, y1 - th - 6), (x1 + tw + 4, y1), color, -1)
        cv2.putText(img, label, (x1 + 2, y1 - 4),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1)


def myFunc(rknn_lite, frame):
    orig_h, orig_w = frame.shape[:2]
    inp, scale, dx, dy = letterbox(frame, INPUT_SIZE)
    inp_nhwc = inp[np.newaxis, ...]
    outputs = rknn_lite.inference(inputs=[inp_nhwc])
    dets = postprocess(outputs, scale, dx, dy, orig_w, orig_h)
    draw_dets(frame, dets)
    return frame, dets