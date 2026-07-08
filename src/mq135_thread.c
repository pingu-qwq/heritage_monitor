/**
 * mq135_thread.c —— 空气质量监测（NH3 单参数模式）
 *
 * 设计理由（见 sensor_data.h 中的详细说明）：
 *   MQ135 作为半导体广谱传感器，物理上不能区分气体种类。
 *   旧版同时输出 CO2/NH3/苯/甲苯/烟雾 是误导——洁净空气时所有值都会
 *   错误地撞到曲线上限。
 *
 *   新版只精确输出一个数：NH3 等效浓度（古建筑首要威胁）。
 *   同时用 Rs/R0 比值给出"综合空气质量等级"作为定性指标。
 *
 * 自标定：启动后 30 秒内取最大 Rs 作为 R0（假设此时空气洁净）。
 *         首次部署最好在户外/通风环境下让传感器预热 24h 老化。
 */
#include "sensor_data.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <math.h>
#include <errno.h>

#define ADC_PATH        "/sys/bus/iio/devices/iio:device0/in_voltage6_raw"
#define ADC_VREF        1.8f
#define ADC_MAX         4095.0f
#define DIVIDER_RATIO   3.136f      /* (4.7k+2.2k)/2.2k */
#define VC_VOLT         5.0f
#define RL_KOHM         10.0f
#define MQ135_PERIOD_MS 100
#define AUTO_CALIB_S    30

/* NH3 标准曲线：ppm = a * (Rs/R0)^b
 * 来源：MQ135 datasheet 拟合，NH3 检测范围 10~300ppm */
#define NH3_A    102.2f
#define NH3_B    -2.473f
#define NH3_MIN  10.0f
#define NH3_MAX  300.0f

static float s_r0_kohm = 76.0f;
static time_t s_calib_start = 0;
static float  s_calib_max_rs = 0.0f;
static bool   s_calib_done = false;

static int read_adc_raw(int *raw_out)
{
    int fd = open(ADC_PATH, O_RDONLY);
    if (fd < 0) return -1;
    char buf[32] = {0};
    int n = read(fd, buf, sizeof(buf) - 1);
    close(fd);
    if (n <= 0) return -2;
    *raw_out = atoi(buf);
    return 0;
}

static float compute_rs(float vout_real)
{
    if (vout_real <= 0.05f) return 1000000.0f;
    return ((VC_VOLT - vout_real) / vout_real) * RL_KOHM;
}

/* 把 Rs/R0 比值 → 空气质量等级
 * ratio 越大空气越好（Rs 上升说明还原性气体少）
 * 注意：仅当 ratio 显著低于 1 时才有意义；ratio ≈ 1 表示洁净 */
static int classify_air(float ratio, char *label_out, int label_len)
{
    int lvl;
    const char *label;
    if      (ratio > 0.90f) { lvl = 0; label = "GOOD";   }   /* 优 */
    else if (ratio > 0.70f) { lvl = 1; label = "FAIR";   }   /* 良 */
    else if (ratio > 0.50f) { lvl = 2; label = "POOR";   }   /* 轻度 */
    else if (ratio > 0.30f) { lvl = 3; label = "BAD";    }   /* 中度 */
    else if (ratio > 0.15f) { lvl = 4; label = "VERY-BAD";}  /* 重度 */
    else                    { lvl = 5; label = "DANGER"; }   /* 严重 */
    strncpy(label_out, label, label_len - 1);
    label_out[label_len - 1] = '\0';
    return lvl;
}

/* NH3 浓度反算
 * 仅在 ratio < ~0.9 时才有物理意义（说明确实有还原性气体）
 * ratio 接近或大于 1 时返回背景值 NH3_MIN */
static float estimate_nh3(float ratio)
{
    if (ratio >= 0.95f) return NH3_MIN;
    if (ratio <= 0.01f) return NH3_MAX;
    float ppm = NH3_A * powf(ratio, NH3_B);
    if (ppm < NH3_MIN) ppm = NH3_MIN;
    if (ppm > NH3_MAX) ppm = NH3_MAX;
    return ppm;
}

void *mq135_thread_func(void *arg)
{
    (void)arg;
    printf("[MQ135] up adc=%s period=%dms (NH3-focused, auto-calibrating %ds)\n",
           ADC_PATH, MQ135_PERIOD_MS, AUTO_CALIB_S);
    printf("[MQ135] WARN: needs >3min preheat; >24h burn-in for accurate readings\n");
    s_calib_start = time(NULL);

    int fail_streak = 0;
    while (g_running) {
        int raw = 0;
        int ret = read_adc_raw(&raw);
        pthread_mutex_lock(&g_pool.lock);
        if (ret == 0) {
            fail_streak = 0;
            float v_adc  = (float)raw / ADC_MAX * ADC_VREF;
            float v_real = v_adc * DIVIDER_RATIO;
            float rs     = compute_rs(v_real);

            /* 自标定 */
            time_t now = time(NULL);
            if (!s_calib_done && now - s_calib_start < AUTO_CALIB_S) {
                if (rs > s_calib_max_rs) s_calib_max_rs = rs;
            } else if (!s_calib_done && s_calib_max_rs > 0) {
                s_r0_kohm = s_calib_max_rs;
                s_calib_done = true;
                printf("[MQ135] auto-calibration done, R0=%.1fkOhm\n", s_r0_kohm);
            }

            float ratio = rs / s_r0_kohm;

            mq135_data_t *m = &g_pool.mq135;
            m->raw         = raw;
            m->voltage     = v_real;
            m->rs_over_r0  = ratio;
            m->ppm_nh3     = estimate_nh3(ratio);
            m->air_quality = classify_air(ratio, m->quality_label,
                                          sizeof(m->quality_label));
            m->valid       = true;
            m->timestamp   = now;
        } else {
            g_pool.mq135.valid = false;
            fail_streak++;
            if (fail_streak <= 3 || fail_streak % 100 == 0)
                fprintf(stderr, "[MQ135] adc fail ret=%d streak=%d\n", ret, fail_streak);
        }
        pthread_mutex_unlock(&g_pool.lock);
        usleep(MQ135_PERIOD_MS * 1000);
    }
    printf("[MQ135] stopped\n");
    return NULL;
}
