/**
 * tof_thread.c —— TOF400F 激光测距 + 改良裂缝检测（v2，50ms 周期）
 *
 * ============= 算法说明 =============
 *
 * 一、为什么用"修剪均值"而不是中位数：
 *     旧版用滑动窗口中位数作墙面基准。问题：扫到裂缝时半数样本进了裂缝，
 *     中位数本身就被拉偏，反而判不出裂缝。
 *     新版改用"修剪均值"——把窗口里最大/最小 20% 的样本扔掉再求均值，
 *     这样无论窗口里有多少裂缝点（只要少于 20%），基准都稳定在墙面值。
 *
 * 二、状态机三态：
 *     LEARNING  —— 启动后前 N 个样本，只填窗口不报警，避免冷启动误报
 *     IDLE      —— 正常墙面，监测异常凹陷
 *     ACTIVE    —— 已进入裂缝，监测离开时机 + 累积深度
 *
 * 三、滞回阈值（关键防抖技巧）：
 *     IDLE  → ACTIVE：dist - baseline ≥ 5mm
 *     ACTIVE → IDLE ：dist - baseline ≤ 3mm
 *     用不同阈值，避免噪声在边界附近反复触发
 *
 * 四、异常值拒绝：
 *     若单次跳变 |Δdist| > 100mm，视为脱靶/反射异常，本次不更新基准
 *
 * 五、裂缝宽度估算：
 *     裂缝宽度 ≈ 处于 ACTIVE 状态的时长 × 用户提供的扫描速度
 *     若用户不指定，默认 30mm/s，按"手持平稳扫描"经验值
 *     使用时：用户匀速横移探头扫过裂缝，宽度自动计算
 */
#include "sensor_data.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <termios.h>
#include <errno.h>
#include <sys/time.h>

#define TOF_DEV             "/dev/ttyS5"
#define TOF_BAUD            B115200
#define TOF_MODBUS_ADDR     0x01
#define TOF_REG_DIST        0x0010
#define TOF_RX_TIMEOUT_MS   30        /* 缩短超时，配合 50ms 周期 */
#define TOF_PERIOD_MS       50

#define BASELINE_WIN        40         /* 2 秒窗口（40 × 50ms） */
#define TRIM_RATIO          0.20f      /* 修剪 20% 极端值 */
#define LEARNING_SAMPLES    20         /* 学习期样本数 */
#define ENTER_THRESH_MM     5          /* 进入裂缝阈值 */
#define EXIT_THRESH_MM      3          /* 离开裂缝阈值 */
#define OUTLIER_JUMP_MM     100        /* 单次跳变上限，超过视为异常 */

float g_scan_speed_mm_per_s = 30.0f;   /* 用户可调，默认 30mm/s */

static int s_uart_fd = -1;

static uint16_t crc16_modbus(const uint8_t *data, uint16_t len)
{
    uint16_t crc = 0xFFFF;
    while (len--) {
        crc ^= *data++;
        for (uint8_t i = 0; i < 8; i++)
            crc = (crc & 0x0001) ? ((crc >> 1) ^ 0xA001) : (crc >> 1);
    }
    return crc;
}

static int tof_uart_open(void)
{
    s_uart_fd = open(TOF_DEV, O_RDWR | O_NOCTTY);
    if (s_uart_fd < 0) {
        fprintf(stderr, "[TOF] open %s: %s\n", TOF_DEV, strerror(errno));
        return -1;
    }
    struct termios tty;
    tcgetattr(s_uart_fd, &tty);
    cfmakeraw(&tty);
    cfsetspeed(&tty, TOF_BAUD);
    tty.c_cflag |= (CS8 | CLOCAL | CREAD);
    tty.c_cflag &= ~CSTOPB;
    tty.c_cflag &= ~PARENB;
    tty.c_cc[VMIN]  = 0;
    tty.c_cc[VTIME] = 1;     /* 100ms 单字符等待，但靠下面循环超时跳出 */
    tcsetattr(s_uart_fd, TCSANOW, &tty);
    tcflush(s_uart_fd, TCIOFLUSH);
    return 0;
}

static int tof_recv_frame(uint8_t *frame, int timeout_ms)
{
    uint8_t buf[64] = {0};
    int recv_len = 0;
    struct timeval tv0, tv;
    gettimeofday(&tv0, NULL);
    while (1) {
        gettimeofday(&tv, NULL);
        uint32_t elapsed = (tv.tv_sec - tv0.tv_sec) * 1000U +
                           (tv.tv_usec - tv0.tv_usec) / 1000U;
        if (elapsed >= (uint32_t)timeout_ms) break;

        int n = read(s_uart_fd, buf + recv_len, sizeof(buf) - recv_len);
        if (n > 0) recv_len += n;
        for (int i = 0; i <= recv_len - 7; i++) {
            if (buf[i] == TOF_MODBUS_ADDR && buf[i+1] == 0x03 && buf[i+2] == 0x02) {
                memcpy(frame, buf + i, 7);
                tcflush(s_uart_fd, TCIFLUSH);
                return 7;
            }
        }
    }
    return -1;
}

static int tof_query(uint16_t *dist_mm)
{
    uint8_t cmd[8] = {TOF_MODBUS_ADDR, 0x03,
                      (uint8_t)(TOF_REG_DIST >> 8),
                      (uint8_t)(TOF_REG_DIST & 0xFF),
                      0x00, 0x01, 0, 0};
    uint16_t crc = crc16_modbus(cmd, 6);
    cmd[6] = crc & 0xFF;
    cmd[7] = (crc >> 8) & 0xFF;
    if (write(s_uart_fd, cmd, 8) != 8) return -1;

    uint8_t frame[7] = {0};
    if (tof_recv_frame(frame, TOF_RX_TIMEOUT_MS) != 7) return -2;
    uint16_t crc_calc = crc16_modbus(frame, 5);
    if (frame[5] != (crc_calc & 0xFF) || frame[6] != ((crc_calc >> 8) & 0xFF)) return -3;
    *dist_mm = ((uint16_t)frame[3] << 8) | frame[4];
    return 0;
}

/* 修剪均值：去掉头尾各 20% 后求均值
 * 用插入排序处理小窗口，CPU 占用可忽略 */
static uint16_t trimmed_mean(const uint16_t *src, int n)
{
    if (n <= 0) return 0;
    uint16_t tmp[BASELINE_WIN];
    memcpy(tmp, src, n * sizeof(uint16_t));
    /* 选择排序 */
    for (int i = 0; i < n - 1; i++) {
        int min_i = i;
        for (int j = i + 1; j < n; j++)
            if (tmp[j] < tmp[min_i]) min_i = j;
        if (min_i != i) { uint16_t t = tmp[i]; tmp[i] = tmp[min_i]; tmp[min_i] = t; }
    }
    int trim = (int)(n * TRIM_RATIO);
    int start = trim, end = n - trim;
    if (end <= start) { start = 0; end = n; }
    uint32_t sum = 0;
    for (int i = start; i < end; i++) sum += tmp[i];
    return (uint16_t)(sum / (end - start));
}

void *tof_thread_func(void *arg)
{
    (void)arg;
    if (tof_uart_open() != 0) return NULL;
    printf("[TOF] up dev=%s period=%dms (state-machine crack detection)\n",
           TOF_DEV, TOF_PERIOD_MS);

    /* 状态变量 */
    uint16_t window[BASELINE_WIN] = {0};
    int      win_count = 0, win_idx = 0;
    uint16_t last_dist = 0;
    crack_state_t state = CRACK_STATE_LEARNING;
    uint16_t cur_max_depth = 0;
    struct timeval crack_t0;
    uint32_t crack_count = 0;
    int fail_streak = 0;

    while (g_running) {
        uint16_t dist = 0;
        struct timeval tv_now;
        gettimeofday(&tv_now, NULL);

        int ret = tof_query(&dist);
        pthread_mutex_lock(&g_pool.lock);

        if (ret != 0) {
            fail_streak++;
            g_pool.tof.valid = false;
            if (fail_streak <= 3 || fail_streak % 100 == 0)
                fprintf(stderr, "[TOF] query fail ret=%d streak=%d\n", ret, fail_streak);
            pthread_mutex_unlock(&g_pool.lock);
            usleep(TOF_PERIOD_MS * 1000);
            continue;
        }
        fail_streak = 0;

        /* 异常拒绝：单次跳变过大 */
        bool is_outlier = (last_dist != 0 &&
                           abs((int)dist - (int)last_dist) > OUTLIER_JUMP_MM);
        last_dist = dist;

        /* 更新窗口（异常点不入窗，避免污染基准） */
        if (!is_outlier) {
            window[win_idx] = dist;
            win_idx = (win_idx + 1) % BASELINE_WIN;
            if (win_count < BASELINE_WIN) win_count++;
        }

        uint16_t baseline = (win_count > 0) ? trimmed_mean(window, win_count) : dist;
        int16_t  depth    = (int16_t)dist - (int16_t)baseline;

        /* 状态机迁移 */
        switch (state) {
            case CRACK_STATE_LEARNING:
                if (win_count >= LEARNING_SAMPLES) {
                    state = CRACK_STATE_IDLE;
                    printf("[TOF] learning done, baseline=%umm\n", baseline);
                }
                break;
            case CRACK_STATE_IDLE:
                if (depth >= ENTER_THRESH_MM && !is_outlier) {
                    state = CRACK_STATE_ACTIVE;
                    crack_t0 = tv_now;
                    cur_max_depth = depth;
                    printf("[TOF] crack ENTER, depth=%dmm baseline=%umm\n", depth, baseline);
                }
                break;
            case CRACK_STATE_ACTIVE:
                if (depth > cur_max_depth) cur_max_depth = depth;
                if (depth <= EXIT_THRESH_MM) {
                    /* 退出裂缝，统计宽度 */
                    uint32_t dur_ms = (tv_now.tv_sec - crack_t0.tv_sec) * 1000U +
                                      (tv_now.tv_usec - crack_t0.tv_usec) / 1000U;
                    uint16_t width = (uint16_t)(g_scan_speed_mm_per_s * dur_ms / 1000.0f);
                    crack_count++;
                    printf("[TOF] crack EXIT #%u: max_depth=%umm duration=%ums width≈%umm\n",
                           crack_count, cur_max_depth, dur_ms, width);
                    state = CRACK_STATE_IDLE;
                    /* 把最后一次的统计留在共享池里给上层读取 */
                    g_pool.tof.cur_crack_width_mm = width;
                    cur_max_depth = 0;
                }
                break;
        }

        /* 共享池更新 */
        g_pool.tof.distance_mm    = dist;
        g_pool.tof.baseline_mm    = baseline;
        g_pool.tof.crack_depth_mm = depth;
        g_pool.tof.state          = state;
        g_pool.tof.cur_crack_max_depth = (state == CRACK_STATE_ACTIVE) ? cur_max_depth : 0;
        if (state == CRACK_STATE_ACTIVE) {
            uint32_t dur_ms = (tv_now.tv_sec - crack_t0.tv_sec) * 1000U +
                              (tv_now.tv_usec - crack_t0.tv_usec) / 1000U;
            g_pool.tof.cur_crack_duration_ms = dur_ms;
        } else {
            g_pool.tof.cur_crack_duration_ms = 0;
        }
        g_pool.tof.crack_count    = crack_count;
        g_pool.tof.valid          = true;
        g_pool.tof.timestamp      = time(NULL);
        pthread_mutex_unlock(&g_pool.lock);

        usleep(TOF_PERIOD_MS * 1000);
    }
    if (s_uart_fd >= 0) close(s_uart_fd);
    printf("[TOF] stopped\n");
    return NULL;
}
