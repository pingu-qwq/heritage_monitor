/**
 * main.cpp —— 古建筑健康监测主控（v2）
 *
 * 启动 5 个线程：SHT30 / MQ135 / TOF400F / MLX90640 / TCP 服务器
 * 主线程：每 2 秒控制台打印一次健康报告 + CSV 日志
 * 数据所有线程统一推到 TCP 9527 端口给电脑端
 *
 * 用法：./heritage_monitor [csv_path] [scan_speed_mm_s]
 *   csv_path        日志路径，默认 /tmp/heritage_monitor.csv
 *   scan_speed_mm_s 裂缝宽度估算用的扫描速度，默认 30mm/s
 */
#include "sensor_data.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <unistd.h>
#include <signal.h>
#include <pthread.h>
#include <time.h>

/* 全局定义 */
sensor_pool_t  g_pool;
volatile bool  g_running = true;

static void on_signal(int sig) {
    (void)sig;
    g_running = false;
    fprintf(stderr, "\n[MAIN] caught signal, shutting down...\n");
}

static const char *level_str(health_level_t lvl) {
    return (lvl == HEALTH_DANGER) ? "DANG" :
           (lvl == HEALTH_WARNING) ? "WARN" :
           (lvl == HEALTH_GOOD)    ? "GOOD" : "?";
}

static const char *state_str(crack_state_t s) {
    return (s == CRACK_STATE_LEARNING) ? "learn" :
           (s == CRACK_STATE_ACTIVE)   ? "ACTIVE" : "idle";
}

static void init_pool(void) {
    memset(&g_pool, 0, sizeof(g_pool));
    pthread_mutex_init(&g_pool.lock, NULL);
}

static void csv_header(FILE *fp) {
    fprintf(fp, "ts,t,rh,v,ratio,nh3,air_level,air_label,"
                "dist,baseline,depth,state,crack_w,crack_n,"
                "tmin,tmax,tavg,tanom,health,reason\n");
    fflush(fp);
}

static void csv_row(FILE *fp, const health_report_t *hr) {
    sht30_data_t sh; mq135_data_t mq; tof_data_t to; mlx90640_data_t mx;
    pthread_mutex_lock(&g_pool.lock);
    sh = g_pool.sht30; mq = g_pool.mq135;
    to = g_pool.tof;   mx = g_pool.mlx;
    pthread_mutex_unlock(&g_pool.lock);

    time_t now = time(NULL);
    fprintf(fp, "%ld,", (long)now);
    if (sh.valid) fprintf(fp, "%.2f,%.2f,", sh.temperature, sh.humidity);
    else          fprintf(fp, ",,");
    if (mq.valid) fprintf(fp, "%.3f,%.3f,%.0f,%d,%s,",
                          mq.voltage, mq.rs_over_r0, mq.ppm_nh3,
                          mq.air_quality, mq.quality_label);
    else          fprintf(fp, ",,,,,");
    if (to.valid) fprintf(fp, "%u,%u,%d,%d,%u,%u,",
                          to.distance_mm, to.baseline_mm, to.crack_depth_mm,
                          (int)to.state, to.cur_crack_width_mm, to.crack_count);
    else          fprintf(fp, ",,,,,,");
    if (mx.valid) fprintf(fp, "%.2f,%.2f,%.2f,%.2f,",
                          mx.min_temp, mx.max_temp, mx.avg_temp, mx.thermal_anomaly);
    else          fprintf(fp, ",,,,");
    fprintf(fp, "%s,\"%s\"\n", level_str(hr->level), hr->reason);
    fflush(fp);
}

int main(int argc, char *argv[])
{
    const char *csv_path = (argc > 1) ? argv[1] : "/tmp/heritage_monitor.csv";
    if (argc > 2) {
        float v = atof(argv[2]);
        if (v > 0) g_scan_speed_mm_per_s = v;
    }

    signal(SIGINT,  on_signal);
    signal(SIGTERM, on_signal);
    signal(SIGPIPE, SIG_IGN);

    init_pool();

    FILE *csv_fp = fopen(csv_path, "a");
    if (!csv_fp) {
        fprintf(stderr, "[MAIN] open csv %s failed, log disabled\n", csv_path);
    } else {
        fseek(csv_fp, 0, SEEK_END);
        if (ftell(csv_fp) == 0) csv_header(csv_fp);
    }

    printf("====================================================\n");
    printf(" Heritage Monitor v2 (RV1126B)  PID=%d\n", (int)getpid());
    printf(" CSV log:        %s\n", csv_fp ? csv_path : "(disabled)");
    printf(" Scan speed:     %.1f mm/s\n", g_scan_speed_mm_per_s);
    printf(" TCP listen on:  0.0.0.0:%d\n", TCP_LISTEN_PORT);
    printf("====================================================\n");

    pthread_t tid_sht, tid_mq, tid_tof, tid_mlx, tid_tcp;
    pthread_create(&tid_sht, NULL, sht30_thread_func,      NULL);
    pthread_create(&tid_mq,  NULL, mq135_thread_func,      NULL);
    pthread_create(&tid_tof, NULL, tof_thread_func,        NULL);
    pthread_create(&tid_mlx, NULL, mlx90640_thread_func,   NULL);
    pthread_create(&tid_tcp, NULL, tcp_server_thread_func, NULL);

    int tick = 0;
    while (g_running) {
        sleep(1);
        if (++tick % 2 != 0) continue;

        sht30_data_t sh; mq135_data_t mq; tof_data_t to; mlx90640_data_t mx;
        pthread_mutex_lock(&g_pool.lock);
        sh = g_pool.sht30; mq = g_pool.mq135;
        to = g_pool.tof;   mx = g_pool.mlx;
        pthread_mutex_unlock(&g_pool.lock);

        health_report_t hr; evaluate_health(&hr);

        char ts[32]; time_t n = time(NULL);
        strftime(ts, sizeof(ts), "%F %T", localtime(&n));

        printf("\n──── %s ──── health=[%s]\n", ts, level_str(hr.level));
        if (sh.valid) printf("  SHT30 T=%5.2fC RH=%4.1f%%\n", sh.temperature, sh.humidity);
        else          printf("  SHT30 [N/A]\n");
        if (mq.valid) printf("  MQ135 V=%.3fV Rs/R0=%.2f NH3=%.0fppm Air=[%s]\n",
                             mq.voltage, mq.rs_over_r0, mq.ppm_nh3, mq.quality_label);
        else          printf("  MQ135 [N/A]\n");
        if (to.valid) printf("  TOF   dist=%umm base=%umm depth=%dmm state=%s width=%umm count=%u\n",
                             to.distance_mm, to.baseline_mm, to.crack_depth_mm,
                             state_str(to.state), to.cur_crack_width_mm, to.crack_count);
        else          printf("  TOF   [N/A]\n");
        if (mx.valid) printf("  MLX   min=%.1f max=%.1f avg=%.1f Δ=%.1fC f=%u\n",
                             mx.min_temp, mx.max_temp, mx.avg_temp, mx.thermal_anomaly,
                             mx.frame_count);
        else          printf("  MLX   [N/A]\n");

        vision_data_t vs;
        pthread_mutex_lock(&g_pool.lock);
        vs = g_pool.vision;
        pthread_mutex_unlock(&g_pool.lock);
        if (vs.valid) {
            printf("  VIS   %d det / frame %u / %dms (infer %dms) %dx%d\n",
                   vs.n_detections, vs.frame_count, vs.total_ms, vs.infer_ms,
                   vs.img_w, vs.img_h);
            for (int i = 0; i < vs.n_detections && i < 5; i++) {
                detection_t &d = vs.dets[i];
                printf("     %s %.2f @ (%d,%d,%d,%d)\n",
                       d.label, d.conf, d.x1, d.y1, d.x2, d.y2);
            }
        } else {
            printf("  VIS   [N/A]\n");
        }
        printf("  REASON: %s\n", hr.reason);

        if (csv_fp) csv_row(csv_fp, &hr);
    }

    pthread_join(tid_sht, NULL);
    pthread_join(tid_mq,  NULL);
    pthread_join(tid_tof, NULL);
    pthread_join(tid_mlx, NULL);
    pthread_join(tid_tcp, NULL);
    pthread_mutex_destroy(&g_pool.lock);
    if (csv_fp) fclose(csv_fp);
    printf("[MAIN] all threads joined, bye\n");
    return 0;
}
