#!/usr/bin/python3
"""Export an E1 RTT figure from original iputils ping output."""

import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re

os.environ.setdefault("MPLCONFIGDIR", "/tmp/robosim5g-matplotlib")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.ticker import MultipleLocator


def read_ping(path):
    raw = path.read_text(encoding="utf-8")
    samples = {}
    for match in re.finditer(r"icmp_seq=(\d+)\s+ttl=(\d+)\s+time=([\d.]+)\s*ms", raw):
        seq, ttl, rtt = int(match[1]), int(match[2]), float(match[3])
        if seq in samples:
            raise ValueError(f"Duplicate sequence {seq} in {path}")
        samples[seq] = {"rtt_ms": rtt, "ttl": ttl}
    totals = re.search(r"(\d+) packets transmitted,\s*(\d+)(?: packets)? received,\s*([\d.]+)% packet loss", raw)
    stats = re.search(r"(?:rtt|round-trip) min/avg/max/(?:mdev|stddev) = ([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+) ms", raw)
    target = re.search(r"^PING\s+([^\s(]+)", raw)
    if not samples or not totals or not stats or not target:
        raise ValueError(f"Missing samples or summary in {path}")
    return {
        "source": str(path.resolve()),
        "target": target[1],
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "sent": int(totals[1]), "received": int(totals[2]),
        "loss_pct": float(totals[3]),
        "summary_ms": dict(zip(("min", "avg", "max", "mdev"), map(float, stats.groups()))),
        "samples": samples,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    series = [
        ("rcc", "RCC 发起（目标 UE）", "#2563EB", read_ping(args.input_dir / "ping_rcc_to_ue.txt")),
        ("ue_tun", "UE 绑定 TUN 发起（目标 RCC）", "#D45B08", read_ping(args.input_dir / "ping_ue_tun_to_rcc.txt")),
    ]

    font_path = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    font_manager.fontManager.addfont(font_path)
    font_name = font_manager.FontProperties(fname=font_path).get_name()
    plt.rcParams.update({
        "font.family": font_name, "font.size": 18,
        "axes.unicode_minus": False, "svg.fonttype": "none",
        "axes.spines.top": False, "axes.spines.right": False,
        "axes.edgecolor": "#64748B", "text.color": "#172033",
        "axes.labelcolor": "#334155", "xtick.color": "#475569", "ytick.color": "#475569",
        "savefig.facecolor": "white",
    })
    fig = plt.figure(figsize=(16, 9), facecolor="white")
    fig.text(0.085, 0.945, "E1 双向 IP 探测的往返时延", fontsize=29, weight="bold")
    fig.text(0.085, 0.898,
             f'OAI RFsim    UE：{series[0][3]["target"]}    RCC：{series[1][3]["target"]}    '
             f'探测次数：{series[0][3]["sent"]} / {series[1][3]["sent"]}',
             fontsize=17, color="#526074")
    ax = fig.add_axes([0.085, 0.335, 0.865, 0.46])
    for key, label, color, data in series:
        # Keep absent sequences as gaps rather than inventing zero-RTT samples.
        seqs = list(range(1, data["sent"] + 1))
        values = [data["samples"].get(seq, {}).get("rtt_ms", math.nan) for seq in seqs]
        ax.plot(seqs, values, color=color, lw=2, marker="o", ms=3.5, label=label, zorder=3)
        ax.axhline(data["summary_ms"]["avg"], color=color, lw=1.4, ls=(0, (5, 4)), alpha=0.7)
    max_seq = max(data["sent"] for key, label, color, data in series)
    max_rtt = max(data["summary_ms"]["max"] for key, label, color, data in series)
    ax.set_xlim(0.5, max_seq + 0.5)
    ax.set_ylim(0, max(5, math.ceil(max_rtt * 1.15 / 5) * 5))
    ax.set_xticks(sorted(set([1, max_seq] + list(range(10, max_seq + 1, 10)))))
    ax.yaxis.set_major_locator(MultipleLocator(5))
    ax.set_xlabel("探测序号 icmp_seq", labelpad=10)
    ax.set_ylabel("往返时延 RTT（ms）", labelpad=12)
    ax.tick_params(labelsize=16, length=4)
    ax.grid(axis="y", color="#E2E8F0", lw=0.8, zorder=0)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.025), ncol=2, frameon=False,
              fontsize=17, borderaxespad=0, handlelength=2.5, columnspacing=2.0)

    table_ax = fig.add_axes([0.085, 0.115, 0.865, 0.115])
    table_ax.axis("off")
    rows = []
    for key, label, color, data in series:
        stats = data["summary_ms"]
        rows.append(["RCC 发起" if key == "rcc" else "UE 绑定 TUN 发起",
                     f'{data["received"]}/{data["sent"]}', f'{data["loss_pct"]:g}%',
                     f'{stats["avg"]:.3f}', f'{stats["max"]:.3f}'])
    table = table_ax.table(
        cellText=rows, colLabels=["探测发起端", "收到回复 / 发送", "丢包率", "平均 RTT（ms）", "最大 RTT（ms）"],
        colWidths=[0.25, 0.21, 0.12, 0.21, 0.21], cellLoc="center", bbox=[0, 0, 1, 1], edges="horizontal")
    table.auto_set_font_size(False)
    table.set_fontsize(16)
    for (row, col), cell in table.get_celld().items():
        cell.set_linewidth(0.6)
        cell.set_edgecolor("#D6DFE8")
        if row == 0:
            cell.set_text_props(weight="bold", color="#334155")
        elif col == 0:
            cell.set_text_props(color=series[row - 1][2])
    fig.text(0.085, 0.075, "实线为逐次 RTT，虚线为平均值。两次独立测试按各自序号排列，横轴并非同步时间。", fontsize=14, color="#526074")
    fig.text(0.085, 0.038, "曲线取逐包输出，统计取 ping 摘要（打印精度略有差别）。两条曲线均为往返时延。", fontsize=14, color="#526074")

    for extension in ("png", "svg"):
        fig.savefig(args.output_dir / f"E1_ping_RTT.{extension}", dpi=200)
    plt.close(fig)
    with (args.output_dir / "E1_ping_RTT_samples.csv").open("w", newline="", encoding="utf-8-sig") as output:
        writer = csv.writer(output)
        writer.writerow(["initiator", "icmp_seq", "rtt_ms", "reply_ttl"])
        for key, label, color, data in series:
            for seq, sample in sorted(data["samples"].items()):
                writer.writerow([key, seq, sample["rtt_ms"], sample["ttl"]])
    (args.output_dir / "E1_ping_RTT_sources.json").write_text(
        json.dumps({"scope": "E1 ICMP RTT; not one-way latency or ROS path proof",
                    "series": {key: {k: v for k, v in data.items() if k != "samples"}
                               for key, label, color, data in series}}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    print(args.output_dir / "E1_ping_RTT.png")


if __name__ == "__main__":
    main()
