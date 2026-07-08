import json

from config import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DEEPSEEK_MODEL
from database import get_db


def _fetch_session_summary(rows):
    temps, humidities, nh3_vals, aqi_vals = [], [], [], []
    anomalies, levels = [], []
    crack_depths, crack_counts = [], []
    det_counts = []
    det_label_counts = {}
    total_vision_frames = 0
    vision_frames_with_dets = 0

    for r in rows:
        d = json.loads(r["data_json"])
        t = r["type"]
        if t == "env":
            sht = d.get("sht30", {})
            if sht.get("valid"):
                temps.append(sht.get("t", 0))
                humidities.append(sht.get("rh", 0))
            mq = d.get("mq135", {})
            if mq.get("valid"):
                nh3 = mq.get("nh3", 0)
                nh3_vals.append(nh3)
                ratio = mq.get("ratio", 1.0)
                if nh3 < 30: aqi = max(10, nh3 * 1.7)
                elif nh3 < 60: aqi = 50 + (nh3 - 30) * 1.2
                elif nh3 < 100: aqi = 86 + (nh3 - 60) * 0.35
                else: aqi = 100
                aqi = min(100, aqi * (0.5 + 0.5 * ratio))
                aqi_vals.append(round(aqi, 1))
            tof = d.get("tof", {})
            if tof.get("valid"):
                depth = tof.get("cur_max_depth", 0)
                if depth > 0:
                    crack_depths.append(depth)
                crack_counts.append(tof.get("crack_count", 0))
        elif t == "thermal":
            anomalies.append(d.get("anomaly", 0))
        elif t == "health":
            levels.append(d.get("level", 0))
        elif t == "vision":
            total_vision_frames += 1
            dets = d.get("detections", [])
            n = len(dets) if isinstance(dets, list) else 0
            det_counts.append(n)
            if n > 0:
                vision_frames_with_dets += 1
                for det in dets:
                    lbl = det.get("label", "未知")
                    det_label_counts[lbl] = det_label_counts.get(lbl, 0) + 1

    def safe_avg(arr):
        return round(sum(arr) / len(arr), 2) if arr else 0
    def safe_max(arr):
        return round(max(arr), 2) if arr else 0

    avg_aqi = safe_avg(aqi_vals)
    return {
        "reading_count": len(rows),
        "avg_temp": safe_avg(temps), "max_temp": safe_max(temps),
        "min_temp": round(min(temps), 2) if temps else 0,
        "avg_humidity": safe_avg(humidities),
        "avg_nh3": safe_avg(nh3_vals), "max_nh3": safe_max(nh3_vals),
        "avg_aqi": avg_aqi, "max_aqi": safe_max(aqi_vals),
        "aqi_label": "优" if avg_aqi < 30 else "良" if avg_aqi < 60
        else "轻度污染" if avg_aqi < 86 else "重度污染",
        "avg_thermal_anomaly": safe_avg(anomalies),
        "max_thermal_anomaly": safe_max(anomalies),
        "max_crack_depth": safe_max(crack_depths),
        "total_cracks": safe_max(crack_counts),
        "health_distribution": {
            "GOOD": sum(1 for l in levels if l == 0),
            "WARNING": sum(1 for l in levels if l == 1),
            "DANGER": sum(1 for l in levels if l == 2),
        },
        "avg_detections": safe_avg(det_counts),
        "vision_det_label_counts": det_label_counts,
        "vision_frames_with_dets": vision_frames_with_dets,
        "vision_total_frames": total_vision_frames,
    }


def _vision_summary_text(summary):
    counts = summary.get("vision_det_label_counts", {})
    if not counts:
        return ""
    lines = ["## 视觉巡检检测汇总"]
    for label, n in sorted(counts.items(), key=lambda x: -x[1]):
        lines.append(f"- {label}: {n} 次检测")
    frames = f"{summary.get('vision_frames_with_dets', 0)} / {summary.get('vision_total_frames', 0)}"
    lines.append(f"- 检测到目标的帧数: {frames}")
    return "\n".join(lines) + "\n"


def _build_current_prompt(building, session, summary):
    return f"""你是一位古建筑结构保护专家。请根据以下巡检数据，生成一份结构化的分析报告。

## 建筑信息
- 名称: {building['name']}
- 描述: {building.get('description', '')}
- 位置: {building.get('location', '')}

请从建筑名称和描述中推断其主体材质与结构特征（如木结构、砖砌、石质、混合等），在分析中必须结合该材质特性解读传感器数据。

## 巡检概况
- 开始时间: {session['start_time']}
- 结束时间: {session.get('end_time', '进行中')}
- 采集数据点: {summary['reading_count']} 条

## 传感器数据汇总
- 温度: 平均 {summary['avg_temp']}°C, 最高 {summary['max_temp']}°C, 最低 {summary['min_temp']}°C
- 湿度: 平均 {summary['avg_humidity']}%
- NH3浓度: 平均 {summary['avg_nh3']}ppm, 最高 {summary['max_nh3']}ppm
- 空气质量综合指数(AQI): 平均 {summary['avg_aqi']} ({summary['aqi_label']}), 最高 {summary['max_aqi']}
- 热异常: 平均 +{summary['avg_thermal_anomaly']}°C, 最大 +{summary['max_thermal_anomaly']}°C
- 裂缝最大深度: {summary['max_crack_depth']}mm

{_vision_summary_text(summary)}
## 健康评级分布
- GOOD: {summary['health_distribution']['GOOD']} 次
- WARNING: {summary['health_distribution']['WARNING']} 次
- DANGER: {summary['health_distribution']['DANGER']} 次

请按以下 Markdown 格式输出报告：

## 1. 执行摘要
（概括整体状况，明确点出建筑材质类型及其面临的主要风险）

## 2. 现状分析
### 材质与结构特征
### 温湿度评估
### 空气质量评估
### 热成像分析
### 结构位移与裂缝评估
### 视觉巡检分析

## 3. 风险评估
- 急需处理的风险
- 需持续监测的中期风险
- 综合评级: GOOD / WARNING / DANGER

## 4. 建议措施
（按优先级排列，针对该材质类型给出具体可执行建议）

## 5. 监测计划
- 建议下次巡检间隔
- 重点关注参数
"""


def _build_comparison_prompt(building, session_a, summary_a, session_b, summary_b):
    return f"""你是一位古建筑结构保护专家。请对比两次巡检数据，分析变化。

## 建筑信息
- 名称: {building['name']}
- 描述: {building.get('description', '')}

## 巡检 A — {session_a['start_time']}
- 温度: 均{summary_a['avg_temp']}°C, 最高{summary_a['max_temp']}°C
- NH3: 均{summary_a['avg_nh3']}ppm, 最高{summary_a['max_nh3']}ppm
- AQI: 均{summary_a.get('avg_aqi', '--')} ({summary_a.get('aqi_label', '')}), 最高{summary_a.get('max_aqi', '--')}
- 热异常最大: +{summary_a['max_thermal_anomaly']}°C
- 裂缝深度最大: {summary_a['max_crack_depth']}mm
{_vision_summary_text(summary_a)}
## 巡检 B — {session_b['start_time']}
- 温度: 均{summary_b['avg_temp']}°C, 最高{summary_b['max_temp']}°C
- NH3: 均{summary_b['avg_nh3']}ppm, 最高{summary_b['max_nh3']}ppm
- AQI: 均{summary_b.get('avg_aqi', '--')} ({summary_b.get('aqi_label', '')}), 最高{summary_b.get('max_aqi', '--')}
- 热异常最大: +{summary_b['max_thermal_anomaly']}°C
- 裂缝深度最大: {summary_b['max_crack_depth']}mm
{_vision_summary_text(summary_b)}
请按以下 Markdown 格式输出报告：

## 1. 变化摘要
## 2. 逐项对比
### 材质与结构特征
### 温湿度变化
### 空气质量变化
### 热成像变化
### 结构变化
### 视觉病害变化
## 3. 风险评估变化
## 4. 结论与建议
"""


def _build_historical_prompt(building, sessions_data):
    summaries_text = ""
    for s in sessions_data:
        det_summary = ""
        det_counts = s.get("vision_det_label_counts", {})
        if det_counts:
            top = sorted(det_counts.items(), key=lambda x: -x[1])[:3]
            det_summary = "  | 病害: " + ", ".join(f"{l}×{n}" for l, n in top)
        summaries_text += f"""
### 会话 #{s['session_id']} — {s['start_time'][:10]}
- 温度: 均{s['avg_temp']}°C, 最高{s['max_temp']}°C
- NH3: 均{s['avg_nh3']}ppm, 最高{s['max_nh3']}ppm
- AQI: 均{s.get('avg_aqi', '--')} ({s.get('aqi_label', '')}), 最高{s.get('max_aqi', '--')}
- 热异常最大: +{s['max_thermal_anomaly']}°C
- 裂缝深度最大: {s['max_crack_depth']}mm{det_summary}
"""
    return f"""你是一位古建筑结构保护专家。请根据以下多次巡检的历史数据，分析趋势并预测未来风险。

## 建筑信息
- 名称: {building['name']}
- 描述: {building.get('description', '')}

## 历史巡检数据
{summaries_text}

请按以下 Markdown 格式输出报告：

## 1. 趋势分析
## 2. 恶化指标
## 3. 未来预测
## 4. 预防建议
## 5. 监测计划
"""


def _infer_material(description):
    desc = description + " "
    if any(w in desc for w in ["木结构", "梁柱", "木构", "木制", "木质"]):
        return "木结构"
    if any(w in desc for w in ["砖砌", "砖木", "砖混", "砖石"]):
        return "砖砌结构"
    if any(w in desc for w in ["花岗岩", "石塔", "石质", "石材", "石雕"]):
        return "石质结构"
    if any(w in desc for w in ["砖", "城砖"]):
        return "砖砌结构"
    if any(w in desc for w in ["木", "楼", "阁", "亭"]):
        return "木结构"
    return "传统结构"


def _fallback_report(report_type, building, summary_a, summary_b=None):
    labels = ["GOOD", "WARNING", "DANGER"]
    dist = summary_a.get("health_distribution", {})
    dominant = "GOOD"
    if dist.get("DANGER", 0) > 3:
        dominant = "DANGER"
    elif dist.get("WARNING", 0) > 5:
        dominant = "WARNING"

    material = _infer_material(building.get("description", ""))

    material_risk = {
        "木结构": {
            "humidity_threat": "湿度过高会加速木材腐朽和虫蛀",
            "nh3_threat": "NH3对木质纤维有腐蚀作用",
            "thermal_threat": "热异常可能指示渗水区域",
            "crack_threat": "裂缝可能反映榫卯节点松动",
            "key_params": "湿度、NH3浓度、热异常热点",
        },
        "砖砌结构": {
            "humidity_threat": "湿度波动会加剧砖缝砂浆风化",
            "nh3_threat": "NH3对砖砌体影响相对较小",
            "thermal_threat": "热异常可能指向渗水或砖体空洞",
            "crack_threat": "裂缝反映基础沉降或结构受力变化",
            "key_params": "裂缝深度、温度梯度、热异常分布",
        },
        "石质结构": {
            "humidity_threat": "湿度结合温差会加速表面风化剥落",
            "nh3_threat": "NH3对石质结构直接影响较小",
            "thermal_threat": "热异常暗示渗水或内部裂隙",
            "crack_threat": "裂缝扩展是石质结构最主要的风险指标",
            "key_params": "裂缝深度与宽度、热异常、温度波动",
        },
        "传统结构": {
            "humidity_threat": "湿度偏高需关注",
            "nh3_threat": "NH3偏高可能对结构造成影响",
            "thermal_threat": "热异常需人工排查",
            "crack_threat": "裂缝需持续监测",
            "key_params": "温度、湿度、NH3、裂缝深度",
        },
    }
    mr = material_risk.get(material, material_risk["传统结构"])

    if report_type == "current":
        return f"""## 1. 执行摘要
{building['name']}（{material}）本次巡检共采集 {summary_a['reading_count']} 条数据，综合评估为 **{dominant}**。

## 2. 现状分析
### 材质与结构特征
{building['name']}为**{material}**建筑。

### 温湿度评估
- 平均温度 {summary_a['avg_temp']}°C，最高 {summary_a['max_temp']}°C
- 平均湿度 {summary_a['avg_humidity']}%
- {mr['humidity_threat']}

### 空气质量评估
- NH3 平均浓度 {summary_a['avg_nh3']}ppm，最高 {summary_a['max_nh3']}ppm
- 空指AQI: 均{summary_a.get('avg_aqi', '--')} ({summary_a.get('aqi_label', '')}), 最高{summary_a.get('max_aqi', '--')}

### 热成像分析
- 平均热异常 +{summary_a['avg_thermal_anomaly']}°C，最大 +{summary_a['max_thermal_anomaly']}°C
- {mr['thermal_threat'] if summary_a['max_thermal_anomaly'] > 5 else '无明显热异常'}

### 结构位移与裂缝评估
- 裂缝最大深度 {summary_a['max_crack_depth']}mm
- {mr['crack_threat']}

### 视觉巡检分析
{"检测到的病害如下，建议现场核实:" if summary_a.get('vision_frames_with_dets', 0) > 0 else "无明显表面病害，结构外观良好。"}
""" + "".join(
    f"  - {lbl}: {n} 次\n"
    for lbl, n in sorted(
        summary_a.get("vision_det_label_counts", {}).items(), key=lambda x: -x[1]
    )
) + f"""
## 3. 风险评估
- 建筑材质: **{material}**
- 综合评级: **{dominant}**
- {'存在需要关注的风险因素' if dominant != 'GOOD' else '当前未检测到显著风险'}

## 4. 建议措施
1. {'立即安排专业人员现场勘查' if dominant == 'DANGER' else '按计划进行下次巡检'}
2. 持续监测温度和湿度变化趋势
3. {'对NH3来源进行排查' if summary_a['max_nh3'] > 50 else '保持现有监测方案'}
4. {'针对' + material + '特点，建议增加结构变形定点监测' if summary_a['max_crack_depth'] > 30 else ''}

## 5. 监测计划
- 建议下次巡检间隔: {'1周' if dominant == 'DANGER' else '1个月' if dominant == 'WARNING' else '3个月'}
- 重点关注: {mr['key_params']}
"""

    elif report_type == "comparison":
        worsened = summary_b.get('max_thermal_anomaly', 0) > summary_a.get('max_thermal_anomaly', 0)
        return f"""## 1. 变化摘要
{building['name']}（{material}）对比两次巡检数据，整体状况{'有所恶化' if worsened else '基本稳定'}。

## 2. 逐项对比
### 材质与结构特征
{building['name']}为**{material}**建筑。

### 温湿度变化
- 巡检A: 均温 {summary_a['avg_temp']}°C → 巡检B: 均温 {summary_b.get('avg_temp', '--')}°C

### 空气质量变化
- 巡检A: NH3最高 {summary_a['max_nh3']}ppm → 巡检B: NH3最高 {summary_b.get('max_nh3', '--')}ppm

### 热成像变化
- 巡检A: 最大热异常 +{summary_a['max_thermal_anomaly']}°C → 巡检B: +{summary_b.get('max_thermal_anomaly', '--')}°C

### 结构变化
- 巡检A: 裂缝最大深度 {summary_a['max_crack_depth']}mm → 巡检B: {summary_b.get('max_crack_depth', '--')}mm

## 3. 结论与建议
{'裂缝深度呈增长趋势，需加密巡检频率。' if summary_b.get('max_crack_depth', 0) > summary_a.get('max_crack_depth', 0) else '参数变化在正常波动范围内。'}
"""
    else:
        return f"""## 1. 趋势分析
{building['name']}（{material}）近期巡检数据汇总。

## 2. 未来预测
基于当前数据，{building['name']}短期内风险等级为 **{dominant}**。

## 3. 建议
重点关注{ mr['key_params'] }。
"""


async def _call_deepseek(prompt):
    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key=DEEPSEEK_API_KEY, base_url=DEEPSEEK_BASE_URL)
    resp = await client.chat.completions.create(
        model=DEEPSEEK_MODEL,
        messages=[
            {
                "role": "system",
                "content": (
                    "你是一位资深的古建筑结构保护专家，拥有20年以上古建筑检测与维护经验。"
                    "请根据建筑名称和描述推断其主体材质，结合传感器数据给出专业分析。请用中文回复，输出 Markdown 格式。"
                ),
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.3,
        max_tokens=4096,
        extra_body={"thinking": {"type": "disabled"}},
    )
    return resp.choices[0].message.content


async def generate_report(app, report_type, session_id, compare_session_id=None, building_id=None):
    db = await get_db()

    if session_id:
        cursor = await db.execute(
            """SELECT * FROM reports
               WHERE report_type=? AND session_id=? AND COALESCE(compare_session_id,0)=COALESCE(?,0)
               AND generated_at > datetime('now', '-1 hour')
               ORDER BY generated_at DESC LIMIT 1""",
            (report_type, session_id, compare_session_id or 0),
        )
        cached = await cursor.fetchone()
        if cached:
            return dict(cached)

    cursor = await db.execute(
        """SELECT s.*, b.name as building_name, b.description as building_desc,
                  b.location as building_location
           FROM inspection_sessions s JOIN buildings b ON s.building_id = b.id
           WHERE s.id=?""",
        (session_id,),
    )
    session_row = await cursor.fetchone()
    if not session_row:
        return {"error": "session not found"}

    building = {
        "name": session_row["building_name"],
        "description": session_row["building_desc"],
        "location": session_row["building_location"],
    }
    session = dict(session_row)

    cursor = await db.execute(
        "SELECT type, data_json FROM sensor_readings WHERE session_id=? ORDER BY timestamp ASC",
        (session_id,),
    )
    rows = await cursor.fetchall()
    summary_a = _fetch_session_summary(rows)
    if not summary_a or summary_a["reading_count"] == 0:
        return {"error": "no readings found"}

    summary_b = None
    session_b = None
    if compare_session_id:
        cursor = await db.execute(
            "SELECT * FROM inspection_sessions WHERE id=?", (compare_session_id,)
        )
        sbr = await cursor.fetchone()
        if sbr:
            session_b = dict(sbr)
            cursor = await db.execute(
                "SELECT type, data_json FROM sensor_readings WHERE session_id=? ORDER BY timestamp ASC",
                (compare_session_id,),
            )
            sbr_rows = await cursor.fetchall()
            summary_b = _fetch_session_summary(sbr_rows)

    # Build prompt
    if report_type == "current":
        prompt = _build_current_prompt(building, session, summary_a)
    elif report_type == "historical":
        cursor = await db.execute(
            """SELECT id, start_time FROM inspection_sessions
               WHERE building_id=(SELECT building_id FROM inspection_sessions WHERE id=?)
               AND end_time IS NOT NULL ORDER BY start_time DESC LIMIT 20""",
            (session_id,),
        )
        all_sessions = await cursor.fetchall()
        sessions_data = []
        for sr in all_sessions:
            cursor = await db.execute(
                "SELECT type, data_json FROM sensor_readings WHERE session_id=? ORDER BY timestamp ASC",
                (sr["id"],),
            )
            sr_rows = await cursor.fetchall()
            summ = _fetch_session_summary(sr_rows)
            if summ:
                summ["session_id"] = sr["id"]
                summ["start_time"] = sr["start_time"]
                sessions_data.append(summ)
        if not sessions_data:
            prompt = _build_current_prompt(building, session, summary_a)
        else:
            prompt = _build_historical_prompt(building, sessions_data)
    elif report_type == "comparison":
        if not summary_b:
            prompt = _build_current_prompt(building, session, summary_a)
        else:
            prompt = _build_comparison_prompt(building, session, summary_a, session_b, summary_b)
    else:
        prompt = _build_current_prompt(building, session, summary_a)

    online = True
    try:
        content = await _call_deepseek(prompt)
    except Exception as e:
        print(f"[LLM] API call failed: {e}, using fallback")
        content = _fallback_report(report_type, building, summary_a, summary_b)
        online = False

    if online:
        content += f"\n\n---\n*报告由 {DEEPSEEK_MODEL} 生成*"
    else:
        content += "\n\n---\n*报告由本地模板生成（离线模式）*"

    cursor = await db.execute(
        """INSERT INTO reports (session_id, compare_session_id, building_id, content, report_type)
           VALUES (?, ?, ?, ?, ?)""",
        (session_id, compare_session_id, building_id, content, report_type),
    )
    await db.commit()
    cursor = await db.execute("SELECT * FROM reports WHERE id = ?", (cursor.lastrowid,))
    return dict(await cursor.fetchone())
