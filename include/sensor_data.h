/**
 * sensor_data.h —— 共享数据结构（v2）
 * 改动：
 *   - mq135_data_t  增加多种气体浓度估算
 *   - tof_data_t    增加裂缝状态机字段（宽度、持续时间、置信度）
 *   - 新增网络配置常量
 */
#ifndef SENSOR_DATA_H
#define SENSOR_DATA_H

#include <stdint.h>
#include <stdbool.h>
#include <pthread.h>
#include <time.h>

#ifdef __cplusplus
extern "C" {
#endif

#define MLX_W       32
#define MLX_H       24
#define MLX_PIXELS  (MLX_W * MLX_H)

/* TCP server config */
#define TCP_LISTEN_PORT   9527
#define TCP_BACKLOG       4
#define TCP_PUSH_HZ       20      /* 推送频率 20Hz（50ms 一帧） */

typedef enum {
    HEALTH_GOOD    = 0,
    HEALTH_WARNING = 1,
    HEALTH_DANGER  = 2
} health_level_t;

/* SHT30 温湿度 */
typedef struct {
    float    temperature;
    float    humidity;
    bool     valid;
    time_t   timestamp;
} sht30_data_t;

/* MQ135 —— NH3 单参数模式
 *
 * MQ135 物理上是广谱 SnO2 半导体，对所有还原性气体整体响应，
 * 无法分辨气体种类。本项目选择 NH3 作为主指标，因为：
 *   1) 氨气是古建筑最大化学威胁（金属锈蚀 + 碳酸盐石材腐蚀）
 *   2) MQ135 出厂 R0 即按"100ppm NH3 洁净空气"标定，对 NH3 最敏感
 *   3) 检测范围 10-300ppm 与古建筑实际场景匹配
 *
 * Rs/R0 同时作为"综合空气质量"指标：
 *   - ratio > 0.9   洁净
 *   - 0.6~0.9       轻度污染（CO2/人活动）
 *   - 0.3~0.6       明显污染（VOC/苯类挥发）
 *   - <0.3          严重污染（烟雾/化学品泄漏）
 */
typedef struct {
    int      raw;             /* ADC 原始值 */
    float    voltage;         /* 还原分压前真实电压 V */
    float    rs_over_r0;      /* Rs/R0 比值，核心物理量 */
    float    ppm_nh3;         /* NH3 等效浓度 (10~300 ppm) */
    int      air_quality;     /* 0=优 1=良 2=轻度污染 3=中度 4=重度 5=严重 */
    char     quality_label[16]; /* "GOOD"/"FAIR"/"POOR"/"BAD"/"DANGER" */
    bool     valid;
    time_t   timestamp;
} mq135_data_t;

/* TOF400F 激光测距 + 改进版裂缝检测 */
typedef enum {
    CRACK_STATE_LEARNING = 0,    /* 学习基准期 */
    CRACK_STATE_IDLE     = 1,    /* 正常墙面 */
    CRACK_STATE_ACTIVE   = 2     /* 处于裂缝内 */
} crack_state_t;

typedef struct {
    uint16_t      distance_mm;          /* 即时测距 */
    uint16_t      baseline_mm;          /* 修剪均值基准 */
    int16_t       crack_depth_mm;       /* 当前点凹陷深度 */
    crack_state_t state;                /* 状态机 */
    uint16_t      cur_crack_max_depth;  /* 当前裂缝累计最大深度 */
    uint32_t      cur_crack_duration_ms;/* 当前裂缝持续时间 */
    uint16_t      cur_crack_width_mm;   /* 基于扫描速度的估算宽度 */
    uint32_t      crack_count;          /* 累计检测到的裂缝个数 */
    bool          valid;
    time_t        timestamp;
} tof_data_t;

/* MLX90640 热成像 */
typedef struct {
    float    pixels[MLX_PIXELS];
    float    min_temp;
    float    max_temp;
    float    avg_temp;
    float    thermal_anomaly;     /* max - avg */
    uint32_t frame_count;         /* 累计帧数，给 TCP 端判定新旧 */
    bool     valid;
    time_t   timestamp;
} mlx90640_data_t;

/* ============ 视觉检测 ============ */
#define VISION_MAX_DETECTIONS  32
#define VISION_LABEL_LEN       32

typedef struct {
    int    cls;                          /* 类别 id */
    char   label[VISION_LABEL_LEN];      /* 类别名 */
    float  conf;                         /* 置信度 0~1 */
    int    x1, y1, x2, y2;               /* 像素坐标（在原始帧上） */
} detection_t;

typedef struct {
    int           img_w, img_h;
    int           n_detections;
    detection_t   dets[VISION_MAX_DETECTIONS];
    uint32_t      frame_count;
    int           infer_ms;              /* 单次推理耗时 */
    int           total_ms;              /* 含预处理后处理 */
    bool          valid;
    time_t        timestamp;
} vision_data_t;

/* 共享池 */
typedef struct {
    sht30_data_t    sht30;
    mq135_data_t    mq135;
    tof_data_t      tof;
    mlx90640_data_t mlx;
    vision_data_t   vision;
    pthread_mutex_t lock;
} sensor_pool_t;

extern sensor_pool_t g_pool;
extern volatile bool g_running;

/* 用户可调参数（命令行或配置） */
extern float g_scan_speed_mm_per_s;  /* 估算裂缝宽度用的扫描速度 */

/* 各线程入口 */
void *sht30_thread_func(void *arg);
void *mq135_thread_func(void *arg);
void *tof_thread_func(void *arg);
void *mlx90640_thread_func(void *arg);
void *tcp_server_thread_func(void *arg);

/* 健康评估 */
typedef struct {
    health_level_t level;
    char           reason[512];
} health_report_t;
void evaluate_health(health_report_t *out);

#ifdef __cplusplus
}
#endif
#endif
