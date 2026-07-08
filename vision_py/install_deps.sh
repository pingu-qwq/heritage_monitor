#!/usr/bin/env bash
# =====================================================================
# install_deps.sh —— 在板子上一键安装 Python 视觉环境
# 参考飞凌官方文档（基于RK平台的AI模型训练到部署 第6.3.1节）
#
# 用法：把这个 vision_py 目录整体拷到板子的 /root/ 下，然后：
#   ssh root@<板子IP>
#   cd /root/vision_py
#   chmod +x install_deps.sh
#   ./install_deps.sh
#
# 这会装好 rknn-toolkit-lite2 + opencv-python，几分钟即可完成。
# =====================================================================
set -e

if [ "$EUID" -ne 0 ]; then
    echo "❌ 请用 root 用户运行（板子上默认就是 root）"
    exit 1
fi

echo "==================================================="
echo " RV1126B 视觉环境安装"
echo "==================================================="

# Step 1: 创建/激活 venv
VENV_DIR="/root/elf-env"
if [ ! -d "$VENV_DIR" ]; then
    echo "[1/3] 创建 Python venv：$VENV_DIR"
    python3 -m venv "$VENV_DIR"
else
    echo "[1/3] venv 已存在：$VENV_DIR"
fi

source "$VENV_DIR/bin/activate"
echo "  当前 Python：$(which python3)"

# Step 2: 装 RKNN-Toolkit-Lite2 2.3.2（RV1126B 对应版本）
echo ""
echo "[2/3] 安装 rknn-toolkit-lite2==2.3.2 ..."
pip install rknn-toolkit-lite2==2.3.2 \
    -i https://pypi.tuna.tsinghua.edu.cn/simple

# Step 3: opencv-python + numpy
echo ""
echo "[3/3] 安装 opencv-python + numpy ..."
pip install opencv-python numpy \
    -i https://pypi.tuna.tsinghua.edu.cn/simple

# 验证
echo ""
echo "==================================================="
echo " 验证安装"
echo "==================================================="
python3 -c "
import rknnlite, cv2, numpy
print('  rknnlite     :', rknnlite.__file__)
print('  opencv       :', cv2.__version__)
print('  numpy        :', numpy.__version__)
print()
print('✅ 环境就绪')
"

echo ""
echo "下一步："
echo "  把训练好的 .rknn 模型放到 ./rknnModel/best.rknn"
echo "  source $VENV_DIR/bin/activate"
echo "  python3 vision_worker.py --camera /dev/video0"
echo ""
