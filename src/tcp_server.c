/**
 * tcp_server.c —— TCP 数据 hub（双向）
 *
 * 设计：
 *   - 板子作为 server 监听 9527 端口
 *   - 任何客户端连上来都可以双向通信：
 *       板子 -> 客户端：广播 env/thermal/health/vision 帧（每条 \n 结尾的 JSON）
 *       客户端 -> 板子：可以发送 type="vision" 的 JSON，会被解析并填入共享池
 *
 *   这样 Python 视觉推理脚本（vision_worker.py）作为客户端，
 *   既能向板子推送检测结果，又能（如果需要）订阅其他传感器数据。
 *
 *   电脑端 pc_monitor.py 也是客户端，但通常只接收。
 *
 * 协议：JSON Lines。
 *   外发：{"type":"env",...}/{"type":"thermal",...}/{"type":"health",...}/{"type":"vision",...}
 *   接收：{"type":"vision","valid":true,"w":1280,"h":720,"infer_ms":40,
 *          "dets":[{"cls":0,"label":"moss","conf":0.85,"x1":100,"y1":50,"x2":300,"y2":250}]}
 */
#include "sensor_data.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <pthread.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <arpa/inet.h>
#include <time.h>

#define MAX_CLIENTS         TCP_BACKLOG
#define ENV_JSON_SIZE       2048
#define THERMAL_JSON_SIZE   16384
#define HEALTH_JSON_SIZE    1024
#define RX_BUF_SIZE         16384

typedef struct {
    int      fd;
    char     addr[32];
    bool     active;
    char     rx_buf[RX_BUF_SIZE];     /* 按行缓冲，处理 \n 分割 */
    int      rx_len;
} client_t;

static client_t s_clients[MAX_CLIENTS];
static pthread_mutex_t s_clients_lock = PTHREAD_MUTEX_INITIALIZER;

extern void evaluate_health(health_report_t *out);

/* ============= 极简 JSON 字段提取（不用外部库） ============= */
/* 仅用于 vision 帧解析，足够 robust 即可，不追求完整 JSON 实现 */

/* 在 src 中找 key 对应的字符串值（双引号包围），结果写入 out（最多 outlen-1 字符）
 * 找到返回 1，否则 0 */
static int json_get_string(const char *src, const char *key, char *out, int outlen)
{
    char pat[64];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char *p = strstr(src, pat);
    if (!p) return 0;
    p = strchr(p + strlen(pat), ':');
    if (!p) return 0;
    p++;
    while (*p == ' ' || *p == '\t') p++;
    if (*p != '"') return 0;
    p++;
    int i = 0;
    while (*p && *p != '"' && i < outlen - 1) {
        if (*p == '\\' && *(p + 1)) p++;  /* 跳过转义 */
        out[i++] = *p++;
    }
    out[i] = '\0';
    return 1;
}

/* 提取整型或浮点数值 */
static int json_get_number(const char *src, const char *key, double *out)
{
    char pat[64];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char *p = strstr(src, pat);
    if (!p) return 0;
    p = strchr(p + strlen(pat), ':');
    if (!p) return 0;
    p++;
    while (*p == ' ' || *p == '\t') p++;
    char *end;
    *out = strtod(p, &end);
    return (end != p);
}

/* 提取 bool */
static int json_get_bool(const char *src, const char *key, int *out)
{
    char pat[64];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char *p = strstr(src, pat);
    if (!p) return 0;
    p = strchr(p + strlen(pat), ':');
    if (!p) return 0;
    p++;
    while (*p == ' ' || *p == '\t') p++;
    if (strncmp(p, "true", 4) == 0)  { *out = 1; return 1; }
    if (strncmp(p, "false", 5) == 0) { *out = 0; return 1; }
    return 0;
}

/* ============= 处理客户端发来的 vision 帧 ============= */
static void parse_vision_frame(const char *line)
{
    char type_buf[32] = {0};
    if (!json_get_string(line, "type", type_buf, sizeof(type_buf))) return;
    if (strcmp(type_buf, "vision") != 0) return;

    int valid_flag = 0;
    json_get_bool(line, "valid", &valid_flag);

    pthread_mutex_lock(&g_pool.lock);
    g_pool.vision.valid = (valid_flag != 0);

    if (valid_flag) {
        double v;
        if (json_get_number(line, "w", &v))         g_pool.vision.img_w    = (int)v;
        if (json_get_number(line, "h", &v))         g_pool.vision.img_h    = (int)v;
        if (json_get_number(line, "infer_ms", &v))  g_pool.vision.infer_ms = (int)v;
        if (json_get_number(line, "total_ms", &v))  g_pool.vision.total_ms = (int)v;
        if (json_get_number(line, "fcnt", &v))      g_pool.vision.frame_count = (uint32_t)v;

        /* 解析 dets 数组：找 "dets":[ ... ]，按 } 拆分每个对象 */
        const char *p = strstr(line, "\"dets\"");
        int n = 0;
        if (p) {
            p = strchr(p, '[');
            if (p) {
                p++;
                while (*p && *p != ']' && n < VISION_MAX_DETECTIONS) {
                    const char *obj_start = strchr(p, '{');
                    if (!obj_start || obj_start > strchr(p, ']')) break;
                    const char *obj_end = strchr(obj_start, '}');
                    if (!obj_end) break;
                    int obj_len = obj_end - obj_start + 1;
                    char obj_buf[256];
                    if (obj_len < (int)sizeof(obj_buf)) {
                        memcpy(obj_buf, obj_start, obj_len);
                        obj_buf[obj_len] = '\0';
                        detection_t *d = &g_pool.vision.dets[n];
                        memset(d, 0, sizeof(*d));
                        double t;
                        if (json_get_number(obj_buf, "cls",  &t)) d->cls  = (int)t;
                        if (json_get_number(obj_buf, "conf", &t)) d->conf = (float)t;
                        if (json_get_number(obj_buf, "x1",   &t)) d->x1   = (int)t;
                        if (json_get_number(obj_buf, "y1",   &t)) d->y1   = (int)t;
                        if (json_get_number(obj_buf, "x2",   &t)) d->x2   = (int)t;
                        if (json_get_number(obj_buf, "y2",   &t)) d->y2   = (int)t;
                        json_get_string(obj_buf, "label", d->label, VISION_LABEL_LEN);
                        n++;
                    }
                    p = obj_end + 1;
                }
            }
        }
        g_pool.vision.n_detections = n;
        g_pool.vision.timestamp    = time(NULL);
    }
    pthread_mutex_unlock(&g_pool.lock);
}

/* ============= 客户端管理 ============= */

static void add_client(int fd, const struct sockaddr_in *sa)
{
    pthread_mutex_lock(&s_clients_lock);
    for (int i = 0; i < MAX_CLIENTS; i++) {
        if (!s_clients[i].active) {
            s_clients[i].fd = fd;
            s_clients[i].active = true;
            s_clients[i].rx_len = 0;
            snprintf(s_clients[i].addr, sizeof(s_clients[i].addr),
                     "%s:%d", inet_ntoa(sa->sin_addr), ntohs(sa->sin_port));
            printf("[TCP] client connected: %s (slot %d)\n", s_clients[i].addr, i);
            pthread_mutex_unlock(&s_clients_lock);
            return;
        }
    }
    pthread_mutex_unlock(&s_clients_lock);
    const char *msg = "{\"type\":\"error\",\"msg\":\"server full\"}\n";
    ssize_t w = write(fd, msg, strlen(msg));
    (void)w;
    close(fd);
    printf("[TCP] client rejected: server full\n");
}

/* 从所有客户端尝试读数据（非阻塞），按行解析 vision 帧 */
static void poll_client_input(void)
{
    pthread_mutex_lock(&s_clients_lock);
    for (int i = 0; i < MAX_CLIENTS; i++) {
        if (!s_clients[i].active) continue;
        int fd = s_clients[i].fd;
        /* 设置非阻塞 */
        int flags = fcntl(fd, F_GETFL, 0);
        fcntl(fd, F_SETFL, flags | O_NONBLOCK);

        int space = RX_BUF_SIZE - s_clients[i].rx_len - 1;
        if (space <= 0) {
            /* 缓冲溢出，丢弃半行 */
            s_clients[i].rx_len = 0;
            space = RX_BUF_SIZE - 1;
        }
        ssize_t r = recv(fd, s_clients[i].rx_buf + s_clients[i].rx_len, space, 0);
        if (r > 0) {
            s_clients[i].rx_len += r;
            s_clients[i].rx_buf[s_clients[i].rx_len] = '\0';
            /* 按行处理 */
            char *start = s_clients[i].rx_buf;
            char *nl;
            while ((nl = strchr(start, '\n')) != NULL) {
                *nl = '\0';
                if (*start) parse_vision_frame(start);
                start = nl + 1;
            }
            /* 把剩余的部分前移 */
            int remaining = s_clients[i].rx_len - (start - s_clients[i].rx_buf);
            if (remaining > 0 && start != s_clients[i].rx_buf) {
                memmove(s_clients[i].rx_buf, start, remaining);
            }
            s_clients[i].rx_len = remaining;
        } else if (r == 0) {
            /* 对端关闭 */
            printf("[TCP] client %s disconnected (closed)\n", s_clients[i].addr);
            close(fd);
            s_clients[i].active = false;
        }
        /* r < 0 且 errno = EAGAIN/EWOULDBLOCK 是正常的，跳过 */
    }
    pthread_mutex_unlock(&s_clients_lock);
}

/* 广播一行到所有客户端，断开的自动清理 */
static void broadcast(const char *buf, int len)
{
    pthread_mutex_lock(&s_clients_lock);
    for (int i = 0; i < MAX_CLIENTS; i++) {
        if (!s_clients[i].active) continue;
        ssize_t w = send(s_clients[i].fd, buf, len, MSG_NOSIGNAL);
        if (w < 0) {
            printf("[TCP] client %s send failed (errno=%d)\n", s_clients[i].addr, errno);
            close(s_clients[i].fd);
            s_clients[i].active = false;
        }
    }
    pthread_mutex_unlock(&s_clients_lock);
}

/* ============= JSON 序列化 ============= */

static int build_env_json(char *out, int max_len)
{
    sht30_data_t sh; mq135_data_t mq; tof_data_t to;
    pthread_mutex_lock(&g_pool.lock);
    sh = g_pool.sht30; mq = g_pool.mq135; to = g_pool.tof;
    pthread_mutex_unlock(&g_pool.lock);

    return snprintf(out, max_len,
        "{\"type\":\"env\",\"ts\":%ld,"
        "\"sht30\":{\"valid\":%s,\"t\":%.2f,\"rh\":%.2f},"
        "\"mq135\":{\"valid\":%s,\"raw\":%d,\"v\":%.3f,\"ratio\":%.3f,"
            "\"nh3\":%.1f,\"level\":%d,\"label\":\"%s\"},"
        "\"tof\":{\"valid\":%s,\"dist\":%u,\"baseline\":%u,\"depth\":%d,"
            "\"state\":%d,\"cur_max_depth\":%u,\"cur_dur_ms\":%u,"
            "\"cur_width\":%u,\"crack_count\":%u}}\n",
        (long)time(NULL),
        sh.valid ? "true" : "false", sh.temperature, sh.humidity,
        mq.valid ? "true" : "false", mq.raw, mq.voltage, mq.rs_over_r0,
            mq.ppm_nh3, mq.air_quality, mq.quality_label,
        to.valid ? "true" : "false", to.distance_mm, to.baseline_mm, to.crack_depth_mm,
            (int)to.state, to.cur_crack_max_depth, to.cur_crack_duration_ms,
            to.cur_crack_width_mm, to.crack_count);
}

static int build_thermal_json(char *out, int max_len)
{
    mlx90640_data_t mx;
    pthread_mutex_lock(&g_pool.lock);
    mx = g_pool.mlx;
    pthread_mutex_unlock(&g_pool.lock);
    if (!mx.valid)
        return snprintf(out, max_len, "{\"type\":\"thermal\",\"valid\":false}\n");

    int n = snprintf(out, max_len,
        "{\"type\":\"thermal\",\"valid\":true,\"ts\":%ld,\"fcnt\":%u,"
        "\"min\":%.2f,\"max\":%.2f,\"avg\":%.2f,\"anomaly\":%.2f,\"pixels\":[",
        (long)mx.timestamp, mx.frame_count,
        mx.min_temp, mx.max_temp, mx.avg_temp, mx.thermal_anomaly);
    for (int i = 0; i < MLX_PIXELS && n < max_len - 16; i++) {
        n += snprintf(out + n, max_len - n, "%.2f%s",
                      mx.pixels[i], (i == MLX_PIXELS - 1) ? "]}\n" : ",");
    }
    return n;
}

static int build_health_json(char *out, int max_len)
{
    health_report_t hr;
    evaluate_health(&hr);
    return snprintf(out, max_len,
        "{\"type\":\"health\",\"ts\":%ld,\"level\":%d,\"reason\":\"%s\"}\n",
        (long)time(NULL), (int)hr.level, hr.reason);
}

/* C 端也再广播一遍 vision 给电脑客户端（不然其它客户端收不到）
 * 这就是 hub 模式：Python 推送上来的数据被转发出去 */
static int build_vision_json(char *out, int max_len)
{
    vision_data_t vs;
    pthread_mutex_lock(&g_pool.lock);
    vs = g_pool.vision;
    pthread_mutex_unlock(&g_pool.lock);
    if (!vs.valid)
        return snprintf(out, max_len, "{\"type\":\"vision\",\"valid\":false}\n");
    int n = snprintf(out, max_len,
        "{\"type\":\"vision\",\"valid\":true,\"ts\":%ld,\"fcnt\":%u,"
        "\"w\":%d,\"h\":%d,\"infer_ms\":%d,\"total_ms\":%d,\"dets\":[",
        (long)vs.timestamp, vs.frame_count, vs.img_w, vs.img_h,
        vs.infer_ms, vs.total_ms);
    for (int i = 0; i < vs.n_detections && n < max_len - 256; i++) {
        const detection_t *d = &vs.dets[i];
        n += snprintf(out + n, max_len - n,
            "%s{\"cls\":%d,\"label\":\"%s\",\"conf\":%.3f,"
            "\"x1\":%d,\"y1\":%d,\"x2\":%d,\"y2\":%d}",
            (i == 0) ? "" : ",", d->cls, d->label, d->conf,
            d->x1, d->y1, d->x2, d->y2);
    }
    n += snprintf(out + n, max_len - n, "]}\n");
    return n;
}

/* ============= 主循环 ============= */

void *tcp_server_thread_func(void *arg)
{
    (void)arg;
    memset(s_clients, 0, sizeof(s_clients));

    int srv = socket(AF_INET, SOCK_STREAM, 0);
    if (srv < 0) {
        fprintf(stderr, "[TCP] socket: %s\n", strerror(errno));
        return NULL;
    }
    int reuse = 1;
    setsockopt(srv, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof(reuse));

    struct sockaddr_in addr = {0};
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = INADDR_ANY;
    addr.sin_port = htons(TCP_LISTEN_PORT);

    if (bind(srv, (struct sockaddr*)&addr, sizeof(addr)) < 0) {
        fprintf(stderr, "[TCP] bind: %s\n", strerror(errno));
        close(srv);
        return NULL;
    }
    if (listen(srv, MAX_CLIENTS) < 0) {
        fprintf(stderr, "[TCP] listen: %s\n", strerror(errno));
        close(srv);
        return NULL;
    }
    int flags = fcntl(srv, F_GETFL, 0);
    fcntl(srv, F_SETFL, flags | O_NONBLOCK);
    printf("[TCP] hub listening on 0.0.0.0:%d\n", TCP_LISTEN_PORT);

    char env_buf[ENV_JSON_SIZE];
    char th_buf[THERMAL_JSON_SIZE];
    char hl_buf[HEALTH_JSON_SIZE];
    char vs_buf[ENV_JSON_SIZE];

    const int env_period_ms     = 1000 / TCP_PUSH_HZ;       /* 50ms */
    const int thermal_period_ms = 250;
    const int vision_period_ms  = 500;
    const int health_period_ms  = 1000;
    int t_thermal = 0, t_vision = 0, t_health = 0;

    while (g_running) {
        /* 1) 接受新连接 */
        struct sockaddr_in cliaddr;
        socklen_t clilen = sizeof(cliaddr);
        int cli = accept(srv, (struct sockaddr*)&cliaddr, &clilen);
        if (cli >= 0) {
            int nd = 1;
            setsockopt(cli, IPPROTO_TCP, TCP_NODELAY, &nd, sizeof(nd));
            add_client(cli, &cliaddr);
        }

        /* 2) 轮询客户端发来的数据（vision 帧由 Python 客户端推送上来） */
        poll_client_input();

        /* 3) 广播 env */
        int n = build_env_json(env_buf, sizeof(env_buf));
        if (n > 0) broadcast(env_buf, n);

        /* 4) 周期广播 thermal */
        t_thermal += env_period_ms;
        if (t_thermal >= thermal_period_ms) {
            t_thermal = 0;
            n = build_thermal_json(th_buf, sizeof(th_buf));
            if (n > 0) broadcast(th_buf, n);
        }

        /* 5) 周期广播 vision（从共享池读取，给非视觉客户端转发） */
        t_vision += env_period_ms;
        if (t_vision >= vision_period_ms) {
            t_vision = 0;
            n = build_vision_json(vs_buf, sizeof(vs_buf));
            if (n > 0) broadcast(vs_buf, n);
        }

        /* 6) 周期广播 health */
        t_health += env_period_ms;
        if (t_health >= health_period_ms) {
            t_health = 0;
            n = build_health_json(hl_buf, sizeof(hl_buf));
            if (n > 0) broadcast(hl_buf, n);
        }

        usleep(env_period_ms * 1000);
    }

    pthread_mutex_lock(&s_clients_lock);
    for (int i = 0; i < MAX_CLIENTS; i++)
        if (s_clients[i].active) close(s_clients[i].fd);
    pthread_mutex_unlock(&s_clients_lock);
    close(srv);
    printf("[TCP] hub stopped\n");
    return NULL;
}
