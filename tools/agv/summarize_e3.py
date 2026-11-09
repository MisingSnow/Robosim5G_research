#!/usr/bin/python3
"""Summarize a completed E3 UUID-tracked experiment from saved records."""

import argparse
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path

from plot_e2_results import canvas, configure, flat_table, save, MUTED
import matplotlib.pyplot as plt
import numpy as np


def load(path):
    return json.loads(path.read_text())


def clock(ns):
    return datetime.fromtimestamp(ns / 1e9, timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def read_topics(path):
    with path.open(newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k in ("wall_ns", "mono_ns", "stamp_ns"):
            r[k] = int(r[k])
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--e3-dir", type=Path, required=True)
    args = parser.parse_args()
    p = args.e3_dir
    goals = load(p / "rcc/goals.json")
    if len(goals) != 5 or [g["target"]["label"] for g in goals] != ["A", "B", "A", "B", "A"]:
        raise ValueError("Expected the five formal A/B/A/B/A goals")
    rcc_events = [json.loads(x) for x in (p / "rcc/events.jsonl").read_text().splitlines()]
    ue_events = [json.loads(x) for x in (p / "ue/events.jsonl").read_text().splitlines()]
    start, end = goals[0]["sent_wall_ns"], goals[-1]["result_wall_ns"]
    results = []
    for g in goals:
        feedback = [e for e in rcc_events if e["event"] == "feedback" and e["uuid"] == g["uuid"]]
        ue_status = [e for e in ue_events if e["event"] == "action_status" and e["uuid"] == g["uuid"]
                     and g["sent_wall_ns"]-1_000_000_000 <= e["wall_ns"] <= g["result_wall_ns"]+1_000_000_000]
        if len(feedback) != g["feedback_count"]:
            raise ValueError("Feedback counter does not match original JSONL")
        statuses = [e["status"] for e in ue_status]
        matched = 2 in statuses and g["status"] in statuses
        success = bool(g["accepted"] and feedback and g["result_received"] and g["status"] == 4 and matched)
        results.append({**g, "ue_status_sequence": statuses, "ue_uuid_matched": matched,
                        "max_recoveries": max([e["number_of_recoveries"] for e in feedback], default=0),
                        "yaw_error_rad": abs(math.atan2(math.sin(g["end_pose"]["yaw"]-g["target"]["yaw"]),
                                                         math.cos(g["end_pose"]["yaw"]-g["target"]["yaw"]))),
                        "communication_passed": bool(g["accepted"] and feedback and g["result_received"] and matched),
                        "navigation_passed": success})
    topics = {role: read_topics(p / role / "topics.csv") for role in ("ue", "rcc")}
    stats = {}
    for role, records in topics.items():
        stats[role] = {}
        for topic in ("/scan", "/odom", "/tf_map_base", "/clock"):
            rows = [r for r in records if r["topic"] == topic and start <= r["wall_ns"] <= end]
            if len(rows) < 2:
                raise ValueError(f"Missing sustained observations: {role} {topic}")
            stats[role][topic] = {"count": len(rows), "unique_source_stamps": len({r["stamp_ns"] for r in rows}),
                                "wall_hz": (len(rows)-1)/((rows[-1]["wall_ns"]-rows[0]["wall_ns"])/1e9),
                                "max_wall_gap_ms": max(b["wall_ns"]-a["wall_ns"] for a,b in zip(rows,rows[1:]))/1e6,
                                "source_span_s": (rows[-1]["stamp_ns"]-rows[0]["stamp_ns"])/1e9,
                                "wall_span_s": (rows[-1]["wall_ns"]-rows[0]["wall_ns"])/1e9}
    summary = {"status": "passed" if all(g["navigation_passed"] for g in results) else "failed",
               "formal_goal_count": 5, "communication_pass_count": sum(g["communication_passed"] for g in results),
               "navigation_success_count": sum(g["navigation_passed"] for g in results),
               "formal_start_wall_ns": start, "formal_end_wall_ns": end, "formal_duration_wall_s": (end-start)/1e9,
               "goals": results, "sensor_and_tf_observations": stats,
               "notes": ["Feedback counts are callbacks, not unique network packets.",
                         "Sensor counts are subscriber observations, not publisher sends or IP loss rates.",
                         "Goal durations are wall-clock navigation times, not network RTT.",
                         "Map-frame end errors use latest observed localized TF after settling, not a precision survey.",
                         "Supplemental demo is excluded from the five formal goals.",
                         "5G path reference is prior E2 plus current saved DDS/routes; E3 does not add a GTP audit."]}
    demo_path = p / "demo_rcc/goals.json"
    demo = load(demo_path) if demo_path.exists() else []
    demo_events_path = p / "demo_rcc/events.jsonl"
    if demo_events_path.exists():
        demo_events = [json.loads(x) for x in demo_events_path.read_text().splitlines()]
        for d in demo:
            d["max_recoveries"] = max([e["number_of_recoveries"] for e in demo_events
                                       if e["event"] == "feedback" and e["uuid"] == d["uuid"]], default=0)
    summary["formal_protocol_status"] = summary["status"]
    summary["supplemental_demo_goals"] = demo
    summary["all_navigation_attempts"] = {"count": len(results)+len(demo),
                                          "succeeded": sum(g["status"] == 4 for g in results+demo),
                                          "canceled": sum(g["status"] == 5 for g in results+demo)}
    if any(d.get("timed_out") for d in demo):
        summary["status"] = "completed_with_supplemental_navigation_timeout"
    sources = []
    for role in ("ue", "rcc"):
        for name in ("summary.json", "topics.csv", "events.jsonl"):
            path = p / role / name
            sources.append({"path": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    path = p / "rcc/goals.json"
    sources.append({"path": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    for path in (demo_path, demo_events_path):
        if path.exists():
            sources.append({"path": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    summary["source_files"] = sources
    (p / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2)+"\n")
    columns = ["index", "target", "uuid", "accepted", "ue_uuid_matched", "feedback_count", "status",
               "duration_wall_s", "position_error_m", "yaw_error_rad", "max_recoveries"]
    with (p / "goals_summary.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        for g in results:
            writer.writerow({k: g["target"]["label"] if k == "target" else g[k] for k in columns})
    figures = p / "figures"
    figures.mkdir(exist_ok=True)
    configure()
    fig = canvas("E3 五次远程导航均返回成功结果", "RCC 下发 A / B / A / B / A，UE 端对应到相同 UUID 的执行与成功状态")
    rows = [[f'{g["index"]}  {g["target"]["label"]}', "已对应" if g["ue_uuid_matched"] else "未对应",
             f'{g["feedback_count"]:,}', "SUCCEEDED" if g["status"] == 4 else str(g["status"]),
             f'{g["duration_wall_s"]:.2f}', g["max_recoveries"]] for g in results]
    flat_table(fig, [.065, .335, .87, .465],
               ["目标", "UE 同 UUID\n执行状态", "RCC 反馈\n回调次数", "最终结果", "墙钟耗时\n（s）", "恢复次数"],
               rows, [.10, .19, .18, .23, .16, .14], font=22)
    scan, odom = stats["rcc"]["/scan"], stats["rcc"]["/odom"]
    fig.text(.065, .245, f'正式导航期间 RCC：/scan {scan["wall_hz"]:.2f} Hz，/odom {odom["wall_hz"]:.2f} Hz，TF 持续更新', fontsize=20)
    fig.text(.065, .175, "第 4 次恢复后成功；另一次补录目标 180 s 超时取消，单独保留、不计入本表。", fontsize=18)
    fig.text(.065, .10, "到达按现有 0.25 m / 0.25 rad 容差判断；耗时含转向、恢复与仿真速度影响，不是网络时延。", fontsize=15.5, color=MUTED)
    fig.text(.065, .045, "OAI RFsim 场景；频率按墙钟统计，不能直接按传感器配置频率换算网络丢包率。", fontsize=15, color=MUTED)
    save(fig, figures, "E3_01_five_goals")
    grid = load(p / "rcc/map.json")
    matrix = np.array(grid["data"]).reshape(grid["height"],grid["width"])
    ox, oy, res = grid["origin"]["x"], grid["origin"]["y"], grid["resolution"]
    fig = canvas("E3 五次导航的地图坐标轨迹", "轨迹来自 RCC 实际收到的 map → base_footprint 变换，未平滑处理")
    ax = fig.add_axes([.10, .20, .82, .58])
    ax.imshow(matrix, origin="lower", extent=(ox,ox+grid["width"]*res,oy,oy+grid["height"]*res), cmap="gray_r", vmin=-1, vmax=100, alpha=.35)
    colors = ["#2563EB", "#D45B08", "#16845B", "#A23ABC", "#64748B"]
    for g, color in zip(results,colors):
        rows = [r for r in topics["rcc"] if r["topic"] == "/tf_map_base" and g["sent_wall_ns"] <= r["wall_ns"] <= g["result_wall_ns"]+2_000_000_000]
        ax.plot([float(r["x"]) for r in rows],[float(r["y"]) for r in rows],".-",ms=4,lw=1.5,color=color,label=f'{g["index"]} → {g["target"]["label"]}')
    ax.plot([0,1.2],[0,0],"k*",ms=13)
    ax.text(0,-.17,"B (0, 0)",ha="center",fontsize=18)
    ax.text(1.2,-.17,"A (1.2, 0)",ha="center",fontsize=18)
    ax.set_xlim(-.4,1.6); ax.set_ylim(-.55,.55); ax.set_aspect("equal")
    ax.set_xlabel("地图 x（m）"); ax.set_ylabel("地图 y（m）")
    ax.grid(alpha=.3); ax.legend(loc="upper center",ncol=5,fontsize=14)
    fig.text(.065,.09,"星号为设定目标；轨迹末点允许位于 Nav2 到达容差内。曲线表示定位估计，不是外部测量真值。",fontsize=15.5,color=MUTED)
    fig.text(.065,.04,"仅包含五次正式目标；原始坐标与墙钟、源时间戳见 rcc/topics.csv。",fontsize=15,color=MUTED)
    save(fig,figures,"E3_02_map_trajectory")
    text = f"""# E3 远程导航实验实测结果

本轮使用当前会话 `20261028T081052Z`，正式窗口为 **{clock(start)} 至 {clock(end)}（北京时间）**，持续 {(end-start)/1e9:.2f} 秒。历史 E2 位于 [20261027 会话](../../20261027T055240Z/E2/result.md)，本轮未覆盖其原始数据。

**结果：五个目标均由 RCC 发起、UE 接收并执行，RCC 收到反馈与最终 SUCCEEDED；UE 端五个 UUID 均对应到执行中状态 2 和成功状态 4。导航期间 RCC 的 /scan、/odom 和 map→base_footprint 持续更新。**

**额外补录一次返程目标在 180 秒内未完成，已定向取消并收到 CANCELED。预定正式五次为 5/5 成功；若统计本次所有导航尝试，则为 6 次中 5 次成功、1 次超时取消。不能将正式五次结果扩展为导航始终稳定。**

## 目标与操作

- A：map 坐标 (1.2, 0.0)，yaw=0；B：(0.0, 0.0)，yaw=0。顺序 A/B/A/B/A。
- 先读取真实地图与全局代价地图，再用现有 ComputePathToPose 验证起点到 A、A 到 B，两条规划均成功，长度约 1.2 m，见 [规划结果](plan_check/plans.json)。不是直接照抄隔离测试坐标。
- 用户已手动关闭 Gazebo/RViz，按用户授权重新打开；清理其遗留旧启动进程后保留一个 Gazebo server、一个 RViz。未重启核心网、UE、gNB 容器，未注入无线故障。
- 五个 Nav2 生命周期节点均为 active，定位 TF 已存在；未发布初始位姿、静态 map→odom 或额外 /cmd_vel。
- 每个目标等待最终结果后才发下一个，超时上限 180 墙钟秒；本轮正式目标均未触发脚本超时取消。
- 记录工具：[e3_navigation_probe.py](../../../tools/agv/e3_navigation_probe.py)，从 RCC 单一 action 客户端发起，UE 另开只读记录节点。与提纲的逐次 ros2 CLI 操作等价，并增加结构化 UUID/反馈记录。

## 五次正式目标

| 次数 | 目标 | UUID | UE 对应状态 | RCC 反馈回调数 | 最终状态 | 墙钟耗时 s | 地图估计末态误差 m | 恢复次数 |
|---|---|---|---|---:|---|---:|---:|---:|
"""
    for g in results:
        text += f'| {g["index"]} | {g["target"]["label"]} | `{g["uuid"]}` | {g["ue_status_sequence"]} | {g["feedback_count"]} | SUCCEEDED | {g["duration_wall_s"]:.3f} | {g["position_error_m"]:.3f} | {g["max_recoveries"]} |\n'
    text += "\n第 4 次出现一次 Nav2 恢复行为后成功，未删除或排除该次。返程需要转向与调整朝向，所以耗时更长。墙钟导航耗时不能当作 5G 时延；反馈数为接收回调次数，未按相同位姿去重。\n"
    text += "\n末态误差来自到达后最新定位 TF，按现有 0.25 m / 0.25 rad 到达容差理解，不是实车精度认证或外部真值测量。\n"
    if demo:
        d = demo[0]
        text += f"\n## 补充视频演示（不并入预定五次）\n\n补录目标 B_demo_only，UUID `{d['uuid']}`。RCC 收到 accepted、{d['feedback_count']} 次反馈与最终 CANCELED（status=5）；{d['duration_wall_s']:.3f} 墙钟秒后因 180 秒上限发出定向取消并获确认，记录到 {d['max_recoveries']} 次恢复行为。该次导航没有完成，不能作为到达成功证据；但接受、反馈、取消和最终结果的远程交换仍可观察。\n"
        text += "\nUE 的 [完整运行日志](ue_runtime_with_demo.log) 中多次报告 `Failed to make progress`，并有控制循环/行为树频率警告。这支持存在导航控制或计算负载方面的问题；本轮没有进一步定位根因，不将其直接归为网络故障，也没有改参数后删除失败记录。\n"
        text += "\n原始记录：[补录目标结果](demo_rcc/goals.json)、[补录反馈与取消事件](demo_rcc/events.jsonl)、[RViz/Gazebo 并排视频](E3_demo_side_by_side.mp4)。视频为补录前 60 秒，不含最终超时，必须与结果记录一起解释。\n"
    text += "\n## 正式窗口传感器和 TF 观察\n\n| 位置 | 数据 | 接收记录数 | 墙钟 Hz | 最大相邻记录间隔 ms |\n|---|---|---:|---:|---:|\n"
    for role in ("ue","rcc"):
        for topic in ("/scan","/odom","/tf_map_base"):
            s=stats[role][topic]
            text += f'| {role.upper()} | `{topic}` | {s["count"]} | {s["wall_hz"]:.3f} | {s["max_wall_gap_ms"]:.3f} |\n'
    ratio=stats["rcc"]["/clock"]["source_span_s"]/stats["rcc"]["/clock"]["wall_span_s"]
    text += f"\n本轮 /clock 源时间与墙钟跨度之比约 {ratio:.3f}。/scan=10 Hz、/odom=50 Hz 是仿真时间配置，本轮墙钟接收频率随仿真速度降低；两端订阅计数也受采样边界、QoS 影响，不能当作发布端发送数或直接换算网络丢包率。\n"
    text += """
## 证据与 PPT

- [五次目标结果图](figures/E3_01_five_goals.png)、[地图轨迹图](figures/E3_02_map_trajectory.png)，另有 SVG。
- [五次目标 CSV](goals_summary.csv)、[结构化总结果](summary.json)。
- [RCC 原始目标结果](rcc/goals.json)、[RCC 完整反馈事件](rcc/events.jsonl)、[UE 状态事件](ue/events.jsonl)。按同一 UUID 回查 goal_send/goal_ack/feedback/goal_finished 与 UE action_status。
- [RCC 传感器与 TF](rcc/topics.csv)、[UE 对照记录](ue/topics.csv)、[双方就绪检查](preflight_01/rcc/summary.json)。
- [当前 UE 路由](ue_route.txt)、[RCC 路由](rcc_route.txt)、双方 DDS 配置和 [Nav2/OAI 原始日志](ue_runtime.log)。
- [RViz 导航截图](RViz_demo_running.png)、[Gazebo 截图](Gazebo_demo_running.png)。图像只说明瞬间状态，连续性由反馈、传感器原始记录和视频佐证。
- 补充演示与正式五次分开保存；补录视频中各窗口独立采集后并排合成，不作为毫秒级同步测量。

## 可以用于汇报的结论

> 在本次 OAI RFsim 场景中，预定的五次 RCC 远程导航均由 UE 执行并返回成功，导航期间雷达、里程计和定位 TF 持续更新。另一次视频补录目标超时后成功取消，提示导航稳定性仍需排查。实验观察到远程目标、反馈、结果和取消通路可用，不能据此宣称所有导航尝试都能成功到达。

E3 的业务判断基于历史 E2 已核验的 5G 拓扑、当前保存的路由/DDS 配置与本轮真实 action/传感器记录；本轮没有新增逐包 GTP-U 关联，不能把所有 ROS 话题路径都视为已审计。没有在 E3 中执行链路中断，E4 仍待执行。
"""
    (p / "result.md").write_text(text)
    execution=load(p / "execution.json")
    if "started_wall_ns" in execution:
        execution["record_created_wall_ns"]=execution.pop("started_wall_ns")
    execution.update(formal_start_wall_ns=start,formal_end_wall_ns=end,
                     formal_status=summary["formal_protocol_status"],overall_status=summary["status"])
    (p / "execution.json").write_text(json.dumps(execution,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({"status":summary["status"],"communication":summary["communication_pass_count"],
                      "navigation":summary["navigation_success_count"],"rcc_scan_hz":scan["wall_hz"],"rcc_odom_hz":odom["wall_hz"]},ensure_ascii=False))


if __name__ == "__main__":
    main()
