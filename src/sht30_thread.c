/**
 * sht30_thread.c —— 温湿度采集（v2，200ms 周期）
 * SHT30 数据手册：高精度模式单次测量 max 15ms，
 * 加上自加热效应考虑（>1Hz 会导致温度漂移），200ms 是合理上限
 */
#include "sensor_data.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <sys/ioctl.h>
#include <linux/i2c.h>
#include <linux/i2c-dev.h>

#define SHT30_I2C_DEV   "/dev/i2c-3"
#define SHT30_ADDR      0x44
#define SHT30_PERIOD_MS 200

static int s_fd = -1;

static uint8_t crc8(const uint8_t *data, int len)
{
    uint8_t crc = 0xFF;
    for (int i = 0; i < len; i++) {
        crc ^= data[i];
        for (int j = 0; j < 8; j++)
            crc = (crc & 0x80) ? ((crc << 1) ^ 0x31) : (crc << 1);
    }
    return crc;
}

static int sht30_open(void)
{
    s_fd = open(SHT30_I2C_DEV, O_RDWR);
    if (s_fd < 0) {
        fprintf(stderr, "[SHT30] open %s: %s\n", SHT30_I2C_DEV, strerror(errno));
        return -1;
    }
    if (ioctl(s_fd, I2C_SLAVE, SHT30_ADDR) < 0) {
        fprintf(stderr, "[SHT30] ioctl: %s\n", strerror(errno));
        close(s_fd); s_fd = -1;
        return -2;
    }
    return 0;
}

static int sht30_read_th(float *temp, float *humi)
{
    uint8_t cmd[2] = {0x24, 0x00};  /* 单次测量，高重复性 */
    uint8_t buf[6] = {0};
    if (write(s_fd, cmd, 2) != 2) return -1;
    usleep(15000);
    if (read(s_fd, buf, 6) != 6) return -2;
    if (crc8(&buf[0], 2) != buf[2]) return -3;
    if (crc8(&buf[3], 2) != buf[5]) return -4;
    uint16_t raw_t = ((uint16_t)buf[0] << 8) | buf[1];
    uint16_t raw_h = ((uint16_t)buf[3] << 8) | buf[4];
    *temp = -45.0f + 175.0f * raw_t / 65535.0f;
    *humi = 100.0f * raw_h / 65535.0f;
    return 0;
}

void *sht30_thread_func(void *arg)
{
    (void)arg;
    if (sht30_open() != 0) {
        pthread_mutex_lock(&g_pool.lock);
        g_pool.sht30.valid = false;
        pthread_mutex_unlock(&g_pool.lock);
        return NULL;
    }
    printf("[SHT30] up dev=%s addr=0x%02X period=%dms\n",
           SHT30_I2C_DEV, SHT30_ADDR, SHT30_PERIOD_MS);

    int fail_streak = 0;
    while (g_running) {
        float t = 0, h = 0;
        int ret = sht30_read_th(&t, &h);
        pthread_mutex_lock(&g_pool.lock);
        if (ret == 0) {
            g_pool.sht30.temperature = t;
            g_pool.sht30.humidity    = h;
            g_pool.sht30.valid       = true;
            g_pool.sht30.timestamp   = time(NULL);
            fail_streak = 0;
        } else {
            g_pool.sht30.valid = false;
            fail_streak++;
            if (fail_streak <= 3 || fail_streak % 50 == 0)
                fprintf(stderr, "[SHT30] read fail ret=%d streak=%d\n", ret, fail_streak);
        }
        pthread_mutex_unlock(&g_pool.lock);
        usleep(SHT30_PERIOD_MS * 1000);
    }
    if (s_fd >= 0) close(s_fd);
    printf("[SHT30] stopped\n");
    return NULL;
}
