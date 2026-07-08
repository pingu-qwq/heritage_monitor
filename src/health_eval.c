/**
 * health_eval.c —— 综合健康评估（纯 ASCII 输出，避免 PC 端 OpenCV 中文乱码）
 *
 * 评估维度：
 *   - 温湿度（霉菌风险、冰冻）
 *   - 空气质量（NH3 浓度 + Rs/R0 比值给出的综合等级）
 *   - 热成像（局部热异常、渗水嫌疑）
 *   - 裂缝（深度、宽度、累计数）
 *   - 视觉病害（苔藓/损伤检测）
 *
 * 取最高严重级，附加所有触发原因
 */
#include "sensor_data.h"
#include <stdio.h>
#include <string.h>

void evaluate_health(health_report_t *out)
{
    if (!out) return;
    out->level = HEALTH_GOOD;
    out->reason[0] = '\0';

    sht30_data_t  sh; mq135_data_t  mq; tof_data_t to; mlx90640_data_t mx;
    vision_data_t vs;
    pthread_mutex_lock(&g_pool.lock);
    sh = g_pool.sht30; mq = g_pool.mq135;
    to = g_pool.tof;   mx = g_pool.mlx;
    vs = g_pool.vision;
    pthread_mutex_unlock(&g_pool.lock);

    char buf[512] = {0};
    int  off = 0;
    health_level_t lvl = HEALTH_GOOD;

    #define BUMP(L, fmt, ...) do { \
        if ((L) > lvl) lvl = (L); \
        off += snprintf(buf + off, sizeof(buf) - off, fmt "; ", ##__VA_ARGS__); \
    } while (0)

    /* === Temperature & Humidity === */
    if (sh.valid) {
        if (sh.humidity > 85.0f) {
            BUMP(HEALTH_DANGER, "Extreme humidity=%.0f%%", sh.humidity);
        } else if (sh.humidity > 75.0f && sh.temperature > 20.0f) {
            BUMP(HEALTH_WARNING, "Mold risk: RH=%.0f%% T=%.1fC",
                 sh.humidity, sh.temperature);
        }
        if (sh.temperature < 0.0f)
            BUMP(HEALTH_WARNING, "Freeze risk T=%.1fC", sh.temperature);
    }

    /* === Air quality (NH3 + Rs/R0 grade) === */
    if (mq.valid) {
        /* NH3 specific: harmful to metal fittings + stone (古建筑核心威胁) */
        if (mq.ppm_nh3 > 100.0f) {
            BUMP(HEALTH_DANGER, "NH3=%.0fppm (corrosion+stone damage)",
                 mq.ppm_nh3);
        } else if (mq.ppm_nh3 > 50.0f) {
            BUMP(HEALTH_WARNING, "NH3 elevated=%.0fppm", mq.ppm_nh3);
        }
        /* Overall air quality level */
        if (mq.air_quality >= 4) {
            BUMP(HEALTH_DANGER, "Air=%s (Rs/R0=%.2f)",
                 mq.quality_label, mq.rs_over_r0);
        } else if (mq.air_quality >= 2) {
            BUMP(HEALTH_WARNING, "Air=%s (Rs/R0=%.2f)",
                 mq.quality_label, mq.rs_over_r0);
        }
    }

    /* === Thermal imaging === */
    if (mx.valid) {
        if (mx.thermal_anomaly > 12.0f) {
            BUMP(HEALTH_DANGER, "Strong heat anomaly +%.1fC", mx.thermal_anomaly);
        } else if (mx.thermal_anomaly > 8.0f) {
            BUMP(HEALTH_WARNING, "Local hot spot +%.1fC", mx.thermal_anomaly);
        }
        /* Cross-modal: humid + thermal = water leak suspect */
        if (sh.valid && sh.humidity > 75.0f && mx.thermal_anomaly > 6.0f) {
            BUMP(HEALTH_DANGER, "Water leak suspect (RH+heat)");
        }
    }

    /* === Cracks === */
    if (to.valid) {
        if (to.state == CRACK_STATE_ACTIVE) {
            BUMP(HEALTH_WARNING, "Scanning crack: depth=%umm dur=%ums",
                 to.cur_crack_max_depth, to.cur_crack_duration_ms);
        }
        if (to.cur_crack_width_mm >= 20 && to.cur_crack_max_depth >= 15) {
            BUMP(HEALTH_DANGER, "Structural crack (%umm wide x %umm deep)",
                 to.cur_crack_width_mm, to.cur_crack_max_depth);
        } else if (to.cur_crack_max_depth >= 10) {
            BUMP(HEALTH_WARNING, "Visible crack depth=%umm",
                 to.cur_crack_max_depth);
        }
        if (to.crack_count > 0 && to.state == CRACK_STATE_IDLE) {
            off += snprintf(buf + off, sizeof(buf) - off,
                            "Total cracks=%u; ", to.crack_count);
        }
    }

    /* === Vision (从 Python 推送上来的检测结果) === */
    if (vs.valid && vs.n_detections > 0) {
        float max_conf = 0;
        const detection_t *top = NULL;
        for (int i = 0; i < vs.n_detections; i++) {
            if (vs.dets[i].conf > max_conf) {
                max_conf = vs.dets[i].conf;
                top = &vs.dets[i];
            }
        }
        if (top) {
            if (vs.n_detections >= 5) {
                BUMP(HEALTH_DANGER, "Vision: %d defects (top:%s %.2f)",
                     vs.n_detections, top->label, top->conf);
            } else {
                BUMP(HEALTH_WARNING, "Vision: %d defects (%s %.2f)",
                     vs.n_detections, top->label, top->conf);
            }
            /* Cross-modal: vision moss + humid + thermal */
            if (sh.valid && sh.humidity > 70.0f &&
                mx.valid && mx.thermal_anomaly > 5.0f) {
                BUMP(HEALTH_DANGER, "Water+bio combo (vision+RH+heat)");
            }
        }
    }

    if (off == 0)
        snprintf(buf, sizeof(buf), "all normal");

    out->level = lvl;
    strncpy(out->reason, buf, sizeof(out->reason) - 1);
    out->reason[sizeof(out->reason) - 1] = '\0';
    #undef BUMP
}
