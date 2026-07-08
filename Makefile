# =====================================================================
# Makefile —— Heritage Monitor (RV1126B 板端原生编译)
#
# 设计：在板子上用 PuTTY SSH 进去直接 make。
#       视觉部分由独立的 Python 脚本 vision_worker.py 处理（用 RKNNLite）。
#       C 主程序只负责传感器采集和 TCP hub。
#
# 不需要：交叉编译器、RKNN 头文件、OpenCV、SDK
# 需要的：板子上自带的 gcc/g++（aarch64 rootfs 标配），pthread，标准 C++11
#
# 用法（在板子上）：
#   make           # 编译
#   make clean
# =====================================================================

CC    ?= gcc
CXX   ?= g++

TARGET := heritage_monitor

SRC_DIR   := src
INC_DIR   := include
MLX_DIR   := mlx90640_driver
BUILD_DIR := build

CFLAGS   := -Wall -Wextra -O2 -g -I$(INC_DIR) -I$(MLX_DIR)
CXXFLAGS := -Wall -Wextra -O2 -g -std=c++11 -I$(INC_DIR) -I$(MLX_DIR)
LDFLAGS  := -lpthread -lm

C_SRCS   := $(SRC_DIR)/sht30_thread.c \
            $(SRC_DIR)/mq135_thread.c \
            $(SRC_DIR)/tof_thread.c \
            $(SRC_DIR)/health_eval.c \
            $(SRC_DIR)/tcp_server.c

CXX_SRCS := $(SRC_DIR)/main.cpp \
            $(SRC_DIR)/mlx90640_thread.cpp \
            $(MLX_DIR)/MLX90640_API.cpp \
            $(MLX_DIR)/MLX90640_LINUX_I2C_Driver.cpp

C_OBJS   := $(patsubst %.c,$(BUILD_DIR)/%.o,$(notdir $(C_SRCS)))
CXX_OBJS := $(patsubst %.cpp,$(BUILD_DIR)/%.o,$(notdir $(CXX_SRCS)))
OBJS     := $(C_OBJS) $(CXX_OBJS)
VPATH    := $(SRC_DIR):$(MLX_DIR)

.PHONY: all clean

all: $(BUILD_DIR) $(TARGET)

$(BUILD_DIR):
	mkdir -p $(BUILD_DIR)

$(BUILD_DIR)/%.o: %.c
	$(CC) $(CFLAGS) -c $< -o $@

$(BUILD_DIR)/%.o: %.cpp
	$(CXX) $(CXXFLAGS) -c $< -o $@

$(TARGET): $(OBJS)
	$(CXX) $(OBJS) $(LDFLAGS) -o $@
	@echo ""
	@echo "==== build OK: $(TARGET) ($$(du -h $(TARGET) | cut -f1)) ===="
	@echo ""
	@echo "运行方式："
	@echo "  ./$(TARGET)                    # 默认参数"
	@echo "  ./$(TARGET) /tmp/log.csv 30    # CSV日志 + 扫描速度 mm/s"
	@echo ""
	@echo "下一步：在另一个 SSH 终端启动视觉脚本"
	@echo "  cd vision_py && python3 vision_worker.py"

clean:
	rm -rf $(BUILD_DIR) $(TARGET)
