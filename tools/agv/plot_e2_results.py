#!/usr/bin/python3
"""Render PPT-ready E2 evidence charts from audited experiment data."""

import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/robosim5g-matplotlib")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import Patch
from matplotlib.ticker import MultipleLocator


ROUNDS = ("R01", "R02", "R03")
COLORS = {"down": "#2563EB", "up": "#D45B08"}
LABELS = {"down": "RCC 发起（下行探针）", "up": "UE 发起（上行探针）"}
INK, MUTED, RULE, GREEN = "#172033", "#526074", "#D6DFE8", "#18704A"
FOOT = "数据范围：OAI RFsim 场景中的 E2 诊断探针，三轮正式窗口各 120 s"


def percentile(values, q):
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    lo, hi = math.floor(position), math.ceil(position)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (position - lo)


def load_data(directory):
    data, provenance = {}, []
    for rnd in ROUNDS:
        current = directory / rnd
        summary = json.loads((current / "summary.json").read_text())
        audit = json.loads((current / "path_evidence.json").read_text())
        if not summary["evidence_complete"] or not audit["path_evidence_complete"]:
            raise ValueError(f"{rnd}: incomplete collection or path evidence")
        common = summary["common"]
        start = common["start_wall_ns"]
        end = start + common["duration_ns"]
        points = {}
        for role, direction in (("ue", "up"), ("rcc", "down")):
            source = current / f"{role}.csv"
            with source.open(newline="", encoding="utf-8") as stream:
                rows = list(csv.DictReader(stream))
            if any(r["run_id"] != common["run_id"] or int(r["start_wall_ns"]) != start for r in rows):
                raise ValueError(f"{rnd}/{role}: mixed run metadata")
            sent = {(int(r["seq"]), int(r["source_wall_ns"]), int(r["source_mono_ns"]))
                    for r in rows if r["event"] == "send" and r["phase"] == "measurement"
                    and start <= int(r["source_wall_ns"]) < end}
            echoes = {}
            for row in rows:
                if row["event"] != "echo_receive" or row["phase"] != "measurement":
                    continue
                key = (int(row["seq"]), int(row["source_wall_ns"]), int(row["source_mono_ns"]))
                if key not in sent or not start <= int(row["local_wall_ns"]) <= end + 2_000_000_000:
                    continue
                value = float(row["rtt_ms"])
                if not math.isfinite(value) or value < 0:
                    raise ValueError("Invalid RTT")
                candidate = (int(row["local_wall_ns"]), {
                    "seq": key[0], "send_elapsed_s": (key[1] - start) / 1e9, "rtt_ms": value})
                if key not in echoes or candidate[0] < echoes[key][0]:
                    echoes[key] = candidate
            points[direction] = sorted((item[1] for item in echoes.values()), key=lambda x: x["send_elapsed_s"])
            metrics = summary["directions"][direction]
            if len(sent) != metrics["sent_samples"] or len(echoes) != metrics["rtt_count"]:
                raise ValueError(f"{rnd}/{direction}: sample count mismatch")
            values = [p["rtt_ms"] for p in points[direction]]
            for name, q in (("p50", .5), ("p95", .95)):
                if not math.isclose(percentile(values, q), metrics["rtt_ms"][name], abs_tol=1e-8):
                    raise ValueError(f"{rnd}/{direction}: percentile mismatch")
        data[rnd] = {"summary": summary, "audit": audit, "points": points}
        for filename in ("summary.json", "path_evidence.json", "ue.csv", "rcc.csv"):
            path = current / filename
            provenance.append({"path": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    return data, provenance


def configure():
    path = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    font_manager.fontManager.addfont(path)
    plt.rcParams.update({
        "font.family": font_manager.FontProperties(fname=path).get_name(),
        "font.size": 18, "axes.unicode_minus": False, "svg.fonttype": "path", "path.simplify": False,
        "text.color": INK, "axes.labelcolor": MUTED,
        "axes.edgecolor": "#64748B", "xtick.color": MUTED, "ytick.color": MUTED,
        "axes.spines.top": False, "axes.spines.right": False,
        "savefig.facecolor": "white",
    })


def canvas(title, subtitle):
    fig = plt.figure(figsize=(16, 9), facecolor="white")
    fig.text(.065, .942, title, fontsize=32, weight="bold")
    fig.text(.065, .893, subtitle, fontsize=18, color=MUTED)
    return fig


def footer(fig, note):
    fig.text(.065, .073, note, fontsize=15.5, color=MUTED)
    fig.text(.065, .035, FOOT, fontsize=14, color=MUTED)


def save(fig, output, name):
    for extension in ("png", "svg"):
        fig.savefig(output / f"{name}.{extension}", dpi=200)
    plt.close(fig)


def flat_table(fig, box, columns, rows, widths, font=22):
    ax = fig.add_axes(box)
    ax.axis("off")
    table = ax.table(cellText=rows, colLabels=columns, colWidths=widths,
                     cellLoc="center", bbox=[0, 0, 1, 1], edges="horizontal")
    table.auto_set_font_size(False)
    table.set_fontsize(font)
    for (row, col), cell in table.get_celld().items():
        cell.set_edgecolor(RULE)
        cell.set_linewidth(.7)
        cell.PAD = .10
        if row == 0:
            cell.set_text_props(weight="bold", color="#334155", fontsize=font - 1)
    return table


def delivery(data, output):
    fig = canvas("三轮双向 ROS 探针接收率均为 100%",
                 "每轮 120 s    每方向 10 Hz    填充 256 B    best effort")
    total_sent = sum(d["summary"]["directions"][k]["sent_samples"] for d in data.values() for k in ("up", "down"))
    total_received = sum(d["summary"]["directions"][k]["received_unique_samples"] for d in data.values() for k in ("up", "down"))
    fig.text(.065, .775, f"三轮累计接收 / 发送：{total_received:,} / {total_sent:,} 条正式消息", fontsize=26)
    rows = []
    for rnd in ROUNDS:
        up, down = (data[rnd]["summary"]["directions"][k] for k in ("up", "down"))
        rows.append([rnd, f'{up["received_unique_samples"]} / {up["sent_samples"]}',
                     f'{down["received_unique_samples"]} / {down["sent_samples"]}',
                     f'{up["receive_ratio"]:.0%} / {down["receive_ratio"]:.0%}'])
    table = flat_table(fig, [.065, .31, .87, .36],
                       ["轮次", "UE 发起（上行）\n接收 / 发送", "RCC 发起（下行）\n接收 / 发送", "上行 / 下行\n接收率"],
                       rows, [.13, .30, .30, .27], font=24)
    table[(0, 1)].set_text_props(color=COLORS["up"])
    table[(0, 2)].set_text_props(color=COLORS["down"])
    for row in range(1, 4):
        table[(row, 3)].set_text_props(color=GREEN, weight="bold")
    fig.text(.065, .205, "接收率按实际发送数和接收端唯一序号计算，六组均无重复接收", fontsize=20)
    footer(fig, "以上仅统计正式 sample 消息，不含预热和 echo。接收截止为正式窗口结束后 2 s。")
    save(fig, output, "E2_01_delivery")


def percentiles(data, output):
    fig = canvas("E2 三轮往返时延的 P50 与 P95", "同一探针负载下分轮展示，所有数值均为往返时延 RTT")
    fig.legend(handles=[Patch(color=COLORS[k], label=LABELS[k]) for k in ("down", "up")],
               loc="upper center", bbox_to_anchor=(.5, .86), frameon=False, ncol=2, fontsize=18)
    for x, metric, label in ((.075, "p50", "P50（中位数）"), (.555, "p95", "P95（95% 分位数）")):
        ax = fig.add_axes([x, .235, .375, .50])
        for direction, offset in (("down", -.18), ("up", .18)):
            values = [data[r]["summary"]["directions"][direction]["rtt_ms"][metric] for r in ROUNDS]
            bars = ax.bar([i + offset for i in range(3)], values, width=.32,
                          color=COLORS[direction], zorder=3)
            ax.bar_label(bars, labels=[f"{v:.2f}" for v in values], padding=5, fontsize=17)
        ax.set_ylim(0, 35)
        ax.set_xlim(-.6, 2.6)
        ax.set_xticks(range(3), ROUNDS)
        ax.set_ylabel("RTT（ms）", fontsize=19)
        ax.set_title(label, fontsize=21, pad=16)
        ax.yaxis.set_major_locator(MultipleLocator(5))
        ax.grid(axis="y", color="#E2E8F0", zorder=0)
        ax.tick_params(labelsize=17)
    fig.text(.065, .142, "P50 表示典型水平，P95 表示约 95% 的样本 RTT 不高于该值", fontsize=18)
    footer(fig, "柱上数值保留两位小数。不同发起端均含请求和回显过程，不代表单向上行或下行时延。")
    save(fig, output, "E2_02_rtt_percentiles")


def path_evidence(data, output):
    fig = canvas("目标 ROS 消息已与 5G 用户面报文对应",
                 "按 run_id、序号和源时间戳逐条匹配，以下为 sample 消息的唯一数")
    rows = []
    for rnd in ROUNDS:
        for direction, label in (("up", "上行"), ("down", "下行")):
            evidence = data[rnd]["audit"]["directions"][direction]["sample"]
            rows.append([f"{rnd} {label}", evidence["csv_sent_unique"],
                         evidence["tun"]["matched_unique_sample_keys"],
                         evidence["gtp"]["matched_unique_sample_keys"],
                         evidence["csv_received_unique"], evidence["public_direct_udp_rtps_unique"]])
    table = flat_table(fig, [.055, .325, .89, .48],
                       ["轮次 / 方向", "发送端\n日志", "UE TUN\n抓包", "GTP-U 内层\n抓包", "接收端\n日志", "公网直达\n同一探针"],
                       rows, [.20, .14, .16, .18, .14, .18], font=21)
    for row in range(1, 7):
        table[(row, 0)].set_text_props(color=COLORS["up" if row % 2 else "down"])
        table[(row, 5)].set_text_props(color=GREEN)
    r3 = data["R03"]["audit"]
    for direction, y, label in (("up", .245, "上行"), ("down", .190, "下行")):
        tun = next(e for e in r3["captures"]["tun"]["examples"] if e["direction"] == direction and e["kind"] == "sample")
        gtp = next(e for e in r3["captures"]["gtp"]["examples"] if e["direction"] == direction and e["kind"] == "sample")
        if tun["seq"] != gtp["seq"] or tun["source_wall_ns"] != gtp["source_wall_ns"]:
            raise ValueError("Displayed frame examples must refer to the same message")
        fig.text(.065, y, f'R03 {label}样例：seq = {tun["seq"]}，TUN 帧 {tun["frame"]}，GTP-U 帧 {gtp["frame"]}', fontsize=18)
    fig.text(.065, .12, "上行 sample 由 UE 发起，下行由 RCC 发起。echo 也已完整核对。", fontsize=17)
    footer(fig, "公网列仅指目标探针的直接 UDP/RTPS。抓包覆盖已核验，R02/R03 的公网零包由进程起止记录佐证。")
    save(fig, output, "E2_03_path_evidence")


def traces(data, output):
    fig = canvas("E2 三轮探针 RTT 随测试时间的变化", "保留全部正式回显样本，不做平滑处理")
    fig.legend(handles=[Patch(color=COLORS[k], label=LABELS[k]) for k in ("down", "up")],
               loc="upper center", bbox_to_anchor=(.5, .88), frameon=False, ncol=2, fontsize=18)
    peak = max(p["rtt_ms"] for d in data.values() for k in ("down", "up") for p in d["points"][k])
    ceiling = math.ceil(peak * 1.1 / 10) * 10
    for rnd, y in zip(ROUNDS, (.62, .40, .18)):
        ax = fig.add_axes([.095, y, .84, .16])
        for direction in ("down", "up"):
            points = data[rnd]["points"][direction]
            ax.plot([p["send_elapsed_s"] for p in points], [p["rtt_ms"] for p in points],
                    color=COLORS[direction], lw=.75, alpha=.80)
        ax.set_xlim(0, 120)
        ax.set_ylim(0, ceiling)
        ax.set_xticks(range(0, 121, 20))
        ax.yaxis.set_major_locator(MultipleLocator(20))
        ax.grid(axis="y", color="#E2E8F0", lw=.7)
        ax.tick_params(labelsize=15)
        counts = {k: len(data[rnd]["points"][k]) for k in ("up", "down")}
        ax.set_title(f'{rnd}    UE 发起 {counts["up"]} 条，RCC 发起 {counts["down"]} 条',
                     loc="left", fontsize=17, pad=7)
        if rnd == "R03":
            ax.set_xlabel("正式窗口内的发送时间（s）", fontsize=18, labelpad=8)
        else:
            ax.tick_params(labelbottom=False)
    fig.text(.025, .52, "往返时延 RTT（ms）", rotation=90, va="center", fontsize=20)
    footer(fig, "每轮分别以正式窗口开始为 0 s，各轮独立采集。曲线中的高点为真实样本，不是单向时延。")
    save(fig, output, "E2_04_rtt_traces")


def export_data(data, provenance, output):
    with (output / "E2_summary_data.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(["round", "initiator", "sample_direction", "sent", "received_unique", "receive_ratio", "rtt_p50_ms", "rtt_p95_ms", "rtt_max_ms"])
        for rnd in ROUNDS:
            for direction, initiator in (("down", "RCC"), ("up", "UE")):
                m = data[rnd]["summary"]["directions"][direction]
                writer.writerow([rnd, initiator, direction, m["sent_samples"], m["received_unique_samples"],
                                 m["receive_ratio"], m["rtt_ms"]["p50"], m["rtt_ms"]["p95"], m["rtt_ms"]["max"]])
    with (output / "E2_RTT_samples.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(["round", "initiator", "sample_direction", "seq", "send_elapsed_s", "rtt_ms"])
        for rnd in ROUNDS:
            for direction, initiator in (("down", "RCC"), ("up", "UE")):
                for point in data[rnd]["points"][direction]:
                    writer.writerow([rnd, initiator, direction, point["seq"], point["send_elapsed_s"], point["rtt_ms"]])
    with (output / "E2_path_evidence_data.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(["round", "direction", "csv_sent", "tun_matched", "gtpu_inner_matched", "csv_received", "public_direct_rtps"])
        for rnd in ROUNDS:
            for direction in ("up", "down"):
                e = data[rnd]["audit"]["directions"][direction]["sample"]
                writer.writerow([rnd, direction, e["csv_sent_unique"], e["tun"]["matched_unique_sample_keys"],
                                 e["gtp"]["matched_unique_sample_keys"], e["csv_received_unique"], e["public_direct_udp_rtps_unique"]])
    (output / "E2_figure_sources.json").write_text(json.dumps({
        "scope": "E2 diagnostic ROS probes only; OAI RFsim; not E3/E4 or universal ROS path proof",
        "source_files": provenance,
        "figures": ["E2_01_delivery", "E2_02_rtt_percentiles", "E2_03_path_evidence", "E2_04_rtt_traces"],
        "source_rtt_samples": sum(len(d["points"][k]) for d in data.values() for k in ("up", "down")),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--e2-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    data, provenance = load_data(args.e2_dir)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    configure()
    for render in (delivery, percentiles, path_evidence, traces):
        render(data, args.output_dir)
    export_data(data, provenance, args.output_dir)
    print(f"Exported 4 PNG/SVG figures and source CSVs to {args.output_dir}")


if __name__ == "__main__":
    main()
