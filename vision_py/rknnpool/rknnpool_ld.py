"""
rknnpool_ld.py —— RKNN-Toolkit-Lite2 多线程推理池

参考飞凌官方 demo（main_camera_fps_v8.py），但针对 RV1126B 调整：
- RV1126B 只有 1 个 NPU 核心，不支持 NPU_CORE_0_1 双核模式
- 所以 init_runtime() 不指定 core_mask，让 SDK 默认调度
- 多线程仍然有意义：CPU 端预处理/后处理 与 NPU 推理可重叠
"""
import time
from queue import Queue
from concurrent.futures import ThreadPoolExecutor, as_completed

try:
    from rknnlite.api import RKNNLite
except ImportError as e:
    raise RuntimeError(
        "未安装 rknn-toolkit-lite2。请运行：\n"
        "  pip install rknn-toolkit-lite2==2.3.2 -i https://pypi.tuna.tsinghua.edu.cn/simple"
    ) from e


def init_rknn(model_path):
    """加载 RKNN 模型并初始化运行时（RV1126B 单核 NPU）"""
    rknn_lite = RKNNLite()
    ret = rknn_lite.load_rknn(model_path)
    if ret != 0:
        raise RuntimeError(f"Load RKNN model failed: {ret}")
    # RV1126B 只有单核 NPU，不传 core_mask
    ret = rknn_lite.init_runtime()
    if ret != 0:
        raise RuntimeError(f"Init runtime failed: {ret}")
    return rknn_lite


def init_rknns(model_path, tpes):
    """初始化 TPE 个模型实例（每个线程独占一个）"""
    return [init_rknn(model_path) for _ in range(tpes)]


class RknnPoolExecutor:
    """
    多线程 RKNN 推理池
    - 每帧 put 进队列，自动派到空闲 worker
    - 主线程 get 拿到处理完的帧（有序，因为按 submit 顺序排队）
    - func(rknn_lite, frame) 由调用方实现：预处理 + 推理 + 后处理 + 绘制
    """
    def __init__(self, model_path, tpes, func):
        self.tpes = tpes
        self.queue = Queue()
        self.rknns = init_rknns(model_path, tpes)
        self.pool  = ThreadPoolExecutor(max_workers=tpes)
        self.func  = func
        self.num   = 0

    def put(self, frame):
        idx = self.num % self.tpes
        self.queue.put(self.pool.submit(self.func, self.rknns[idx], frame))
        self.num += 1

    def get(self):
        if self.queue.empty():
            return None, False
        fut = self.queue.get()
        return fut.result(), True

    def release(self):
        self.pool.shutdown()
        for r in self.rknns:
            r.release()
