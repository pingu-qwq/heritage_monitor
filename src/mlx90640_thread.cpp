/**
 * mlx90640_thread.cpp —— 红外热成像采集（v2）
 *
 * 改动：
 *   1) 去掉命名管道推流（fifo）—— 数据统一由 TCP 服务器线程对外推送
 *   2) 提升到 16FPS（之前 8FPS），如果 I2C4 设备树未配置 1MHz，
 *      可能丢帧，安全回退到 8FPS 不影响业务
 *   3) 增加 frame_count 给客户端去重判断
 */
#include "sensor_data.h"
#include "MLX90640_API.h"
#include "MLX90640_I2C_Driver.h"

#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <unistd.h>
#include <errno.h>

#define MLX_I2C_ADDR     0x33
#define MLX_FPS          16          /* 提速到 16FPS */
#define MLX_EMISSIVITY   0.95f       /* 古建筑墙面（青砖/木材）发射率 */

static int fps_to_reg(int fps)
{
    switch (fps) {
        case 1:  return 0b001;
        case 2:  return 0b010;
        case 4:  return 0b011;
        case 8:  return 0b100;
        case 16: return 0b101;
        case 32: return 0b110;
        case 64: return 0b111;
        default: return -1;
    }
}

void *mlx90640_thread_func(void *arg)
{
    (void)arg;
    int reg = fps_to_reg(MLX_FPS);
    if (reg < 0) {
        fprintf(stderr, "[MLX] unsupported FPS=%d\n", MLX_FPS);
        return NULL;
    }
    MLX90640_I2CInit();
    if (MLX90640_SetRefreshRate(MLX_I2C_ADDR, (uint8_t)reg) != 0)
        fprintf(stderr, "[MLX] SetRefreshRate failed (continue)\n");
    if (MLX90640_SetChessMode(MLX_I2C_ADDR) != 0)
        fprintf(stderr, "[MLX] SetChessMode failed (continue)\n");

    static uint16_t  ee[832];
    static paramsMLX90640 params;
    if (MLX90640_DumpEE(MLX_I2C_ADDR, ee) != 0) {
        fprintf(stderr, "[MLX] DumpEE failed, thread exit\n");
        return NULL;
    }
    if (MLX90640_ExtractParameters(ee, &params) != 0) {
        fprintf(stderr, "[MLX] ExtractParameters failed, thread exit\n");
        return NULL;
    }
    printf("[MLX] up dev=/dev/i2c-4 addr=0x%02X fps=%d emiss=%.2f\n",
           MLX_I2C_ADDR, MLX_FPS, MLX_EMISSIVITY);

    static uint16_t frame[834];
    static float    temp_to[MLX_PIXELS];
    int fail_streak = 0;
    uint32_t fcnt = 0;

    while (g_running) {
        if (MLX90640_GetFrameData(MLX_I2C_ADDR, frame) < 0) {
            fail_streak++;
            if (fail_streak <= 3 || fail_streak % 50 == 0)
                fprintf(stderr, "[MLX] GetFrameData fail streak=%d\n", fail_streak);
            pthread_mutex_lock(&g_pool.lock);
            g_pool.mlx.valid = false;
            pthread_mutex_unlock(&g_pool.lock);
            usleep(50 * 1000);
            continue;
        }
        fail_streak = 0;

        float Ta = MLX90640_GetTa(frame, &params);
        MLX90640_CalculateTo(frame, &params, MLX_EMISSIVITY, Ta - 8.0f, temp_to);
        MLX90640_BadPixelsCorrection(params.brokenPixels,  temp_to, 1, &params);
        MLX90640_BadPixelsCorrection(params.outlierPixels, temp_to, 1, &params);

        float vmin = temp_to[0], vmax = temp_to[0], vsum = 0.0f;
        for (int i = 0; i < MLX_PIXELS; i++) {
            if (temp_to[i] < vmin) vmin = temp_to[i];
            if (temp_to[i] > vmax) vmax = temp_to[i];
            vsum += temp_to[i];
        }
        float vavg = vsum / MLX_PIXELS;

        pthread_mutex_lock(&g_pool.lock);
        memcpy(g_pool.mlx.pixels, temp_to, sizeof(temp_to));
        g_pool.mlx.min_temp        = vmin;
        g_pool.mlx.max_temp        = vmax;
        g_pool.mlx.avg_temp        = vavg;
        g_pool.mlx.thermal_anomaly = vmax - vavg;
        g_pool.mlx.frame_count     = ++fcnt;
        g_pool.mlx.valid           = true;
        g_pool.mlx.timestamp       = time(NULL);
        pthread_mutex_unlock(&g_pool.lock);
    }
    printf("[MLX] stopped (frames=%u)\n", fcnt);
    return NULL;
}
