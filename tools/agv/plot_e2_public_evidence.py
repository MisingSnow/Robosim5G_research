#!/usr/bin/python3
"""Recheck saved public-interface pcaps and render E-terminal PPT evidence."""

import argparse
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re

from audit_link_pcaps import TAIL_NS, audit_capture, load_capture_lifecycle
from plot_e2_results import canvas, configure, flat_table, save, MUTED


ROUNDS = ("R01", "R02", "R03")
STREAMS = ("up_sample", "up_echo", "down_sample", "down_echo")
TZ = timezone(timedelta(hours=8))


def clock(ns):
    return datetime.fromtimestamp(ns // 1_000_000_000, TZ).strftime("%H:%M:%S") + f".{ns % 1_000_000_000 // 1_000_000:03d}"


def collect(root):
    records, sources = [], []
    for rnd in ROUNDS:
        current = root / rnd
        report = json.loads((current / "path_evidence.json").read_text())
        metadata = report["common"]
        start = metadata["start_wall_ns"]
        stop = start + metadata["duration_ns"] + TAIL_NS
        lifecycle, errors = load_capture_lifecycle(current)
        if errors:
            raise ValueError(errors)
        capture, _ = audit_capture(current / "ue_public.pcap", "public", metadata, stop,
                                   lifecycle.get("public"))
        stored = report["captures"]["public"]
        if capture["errors"] or not capture["covers_formal_window_and_tail"]:
            raise ValueError(f"{rnd}: public capture audit failed: {capture['errors']}")
        for key in ("sha256", "matches", "coverage_basis", "first_packet_wall_ns", "last_packet_wall_ns"):
            if capture[key] != stored[key]:
                raise ValueError(f"{rnd}: saved report disagrees with raw public pcap: {key}")
        row = {"round": rnd, "run_id": metadata["run_id"],
               "pcap_records": capture["stats"].get("packets", 0),
               **{label: capture["matches"][label]["unique_sample_key_count"] for label in STREAMS},
               "coverage_basis": capture["coverage_basis"], "target_start_ns": start, "target_stop_ns": stop,
               "captured": None, "received_by_filter": None, "dropped_by_kernel": None,
               "raw_tcpdump_log": None, "public_audit": capture}
        if row["coverage_basis"] == "packet_timestamps":
            row["coverage_start_ns"], row["coverage_stop_ns"] = capture["first_packet_wall_ns"], capture["last_packet_wall_ns"]
        else:
            row["coverage_start_ns"] = lifecycle["public"]["started_wall_ns"]
            row["coverage_stop_ns"] = lifecycle["public"]["stopped_wall_ns"]
        log = current / "ue_public.tcpdump.log"
        if log.exists():
            row["raw_tcpdump_log"] = log.read_text()
            for key, phrase in (("captured", "captured"), ("received_by_filter", "received by filter"),
                                ("dropped_by_kernel", "dropped by kernel")):
                match = re.search(r"(\d+) packets " + phrase, row["raw_tcpdump_log"])
                if not match:
                    raise ValueError(f"{rnd}: missing tcpdump counter {phrase}")
                row[key] = int(match[1])
            if row["captured"] != row["pcap_records"]:
                raise ValueError(f"{rnd}: tcpdump captured count disagrees with pcap")
        records.append(row)
        for name in ("path_evidence.json", "ue_public.pcap", "capture_timing.json", "ue_public.tcpdump.log"):
            path = current / name
            if path.exists():
                sources.append({"path": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    events = root / "capture_docker_events_ef56877c1b.jsonl"
    if events.exists():
        sources.append({"path": str(events.resolve()), "sha256": hashlib.sha256(events.read_bytes()).hexdigest()})
    return records, sources


def matches_figure(records, output):
    fig = canvas("已保存抓包中未检出目标探针直接绕行",
                 "E 终端：UE 公共接口 UDP 检查，按消息身份匹配 sample 与 echo")
    fig.text(.065, .815, "表中 sample / echo 为公共接口直接匹配数，不是 ROS 应用接收数。", fontsize=18, color=MUTED)
    rows = [[r["round"], f'{r["pcap_records"]:,}', f'{r["up_sample"]} / {r["up_echo"]}',
             f'{r["down_sample"]} / {r["down_echo"]}',
             "报文时间范围" if r["coverage_basis"] == "packet_timestamps" else "采集进程起止"] for r in records]
    table = flat_table(fig, [.065, .405, .87, .365],
                       ["轮次", "公共接口 pcap\n总包记录数", "UE 发起探针\nsample / echo", "RCC 发起探针\nsample / echo", "覆盖依据"],
                       rows, [.10, .22, .23, .23, .22], font=23)
    for row in range(1, 4):
        for col in (2, 3):
            table[(row, col)].set_text_props(color="#18704A", weight="bold")
    fig.text(.065, .325, "匹配依据：本轮 run_id、方向、seq、源时间戳，并区分 sample / echo", fontsize=20)
    fig.text(.065, .255, "R01 保存了其他 UDP 包，目标探针匹配为 0；R02/R03 的 pcap 为零包记录。", fontsize=19)
    fig.text(.065, .188, "R02/R03 另有采集起止、正常退出及原始计数记录，见配套覆盖证据图。", fontsize=19)
    fig.text(.065, .10, "范围：本次已保存的直接 IPv4 UDP/RTPS；需结合 D、F 与接收日志判断业务路径。", fontsize=16.5, color=MUTED)
    fig.text(.065, .045, "总包数统计整个 pcap；目标匹配限正式 sample 与其 echo，接收截止含 2 s 尾部。", fontsize=15.5, color=MUTED)
    save(fig, output, "E2_E_01_public_matches")


def coverage_figure(records, output):
    fig = canvas("E 终端采集覆盖与原始 tcpdump 计数",
                 "2026-10-27，北京时间；目标窗口包含正式测试 120 s 和接收尾部 2 s")
    rows = [[r["round"], clock(r["target_start_ns"]) + "\n至 " + clock(r["target_stop_ns"]),
             clock(r["coverage_start_ns"]) + "\n至 " + clock(r["coverage_stop_ns"]),
             "报文首末时间" if r["coverage_basis"] == "packet_timestamps" else "进程起止，退出码 0"] for r in records]
    flat_table(fig, [.065, .455, .87, .355], ["轮次", "目标窗口", "采集覆盖依据的时间范围", "记录来源"],
               rows, [.10, .27, .31, .32], font=20)
    counters = [[r["round"], *["未保存" if r[k] is None else r[k] for k in
                 ("captured", "received_by_filter", "dropped_by_kernel")]] for r in records]
    table = flat_table(fig, [.065, .195, .87, .21],
               ["轮次", "captured\n已捕获", "received by filter\n过滤器统计", "dropped by kernel\n内核报告捕获丢包"],
               counters, [.10, .24, .32, .34], font=18)
    for col in range(4):
        table[(0, col)].set_text_props(fontsize=15.5)
    fig.text(.065, .125, "过滤器统计 5 / 9 不是目标探针数，也不等于 pcap 包数；不能据空 pcap 宣称接口无流量。", fontsize=16, color=MUTED)
    fig.text(.065, .075, "进程运行覆盖不保证每个到达内核的包均已保存；内核丢包计数不代表网络丢包率。", fontsize=15.5, color=MUTED)
    fig.text(.065, .035, "数据来自各轮 path_evidence.json、capture_timing.json 与 ue_public.tcpdump.log。", fontsize=15, color=MUTED)
    save(fig, output, "E2_E_02_capture_records")


def export(records, sources, root, output):
    columns = ["round", "run_id", "pcap_records", *STREAMS, "coverage_basis", "target_start_ns", "target_stop_ns",
               "coverage_start_ns", "coverage_stop_ns", "captured", "received_by_filter", "dropped_by_kernel"]
    with (output / "E_terminal_data.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)
    (output / "E_terminal_recheck.json").write_text(json.dumps({"records": records, "source_files": sources},
                                                           ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    text = """# E 终端结果：PPT 图片与原始证据

推荐正文使用 [目标探针匹配结果](E2_E_01_public_matches.png)，附录使用 [采集覆盖与原始计数](E2_E_02_capture_records.png)。两张图均为 3200×1800 PNG，并提供 SVG。它们是实际保存数据的统计图，不是终端或 Wireshark 截图。

## PPT 可用表述

> 在覆盖正式测试窗口的三轮已保存抓包中，目标探针的直接 UDP/RTPS 匹配均为 0，未检出目标消息经 UE 公共接口直接绕行。

建议与 D（TUN）、F（GTP-U 内层）及双方收发日志的正向匹配证据放在同一页。空抓包或零匹配本身不足以证明整个 5G 路径。

## 统计口径

- 本工具重新解析三轮原始 ue_public.pcap，核对哈希、匹配结果和覆盖依据，与现有 path_evidence.json 一致。
- 公共接口 pcap 总包数统计整个抓包文件；目标匹配仅针对本轮 run_id 的正式 sample 与对应 echo，并包含 2 秒接收尾部。
- 匹配同时检查方向、消息种类、序号、源墙钟与单调时钟时间；不是只搜索一个序号。
- 四类目标为 up_sample、up_echo、down_sample、down_echo。up/down 表示最初发起端，不是 echo 实际传输方向。
- R01 原始公共 pcap 有 18860 条包记录，四类目标匹配均为 0。R02/R03 只有合法 pcap 文件头，均为 0 条包记录，另有采集生命周期覆盖记录。
- R02/R03 的 tcpdump 分别报告 received by filter 为 5/9，captured 均为 0，dropped by kernel 均为 0。这些计数口径不同，5/9 不能认定为目标探针，也不能从零包 pcap 推断接口完全没有流量。
- R01 未保存 tcpdump stderr，不补写内核丢包为 0。内核捕获丢包计数也不是网络丢包率。
- 生命周期起止记录证明采集辅助进程运行覆盖，不保证每个到达内核的包均已存盘；需要结合日志、路由、TUN/GTP-U 的完整目标关联理解。
- 本次检查直接 IPv4 UDP/RTPS，不覆盖 RFsim TCP、其他 ROS 业务、IPv6 或 IP/DDS 分片重组。结论使用“本次未检出”，不使用“任何情况下都不存在绕行”。

## 原始文件入口
"""
    for r in records:
        current = root.resolve() / r["round"]
        text += f"\n### {r['round']}\n\n"
        text += f"- [原始公共接口抓包]({current / 'ue_public.pcap'})\n- [路径审计结果]({current / 'path_evidence.json'})\n"
        if r["raw_tcpdump_log"] is not None:
            text += f"- [采集覆盖记录]({current / 'capture_timing.json'})\n- [tcpdump 原始日志]({current / 'ue_public.tcpdump.log'})\n\n原始日志逐字摘录：\n\n```text\n{r['raw_tcpdump_log'].rstrip()}\n```\n"
    text += "\nE_terminal_data.csv 为三轮作图数据；E_terminal_recheck.json 保存重新审查结果及输入文件 SHA-256。\n"
    text += "\n复现：\n\n```bash\ncd /home/bing6866/work/bing_work/robosim5g\n/usr/bin/python3 tools/agv/plot_e2_public_evidence.py \\\n  --e2-dir experiments/20261027T055240Z/E2 \\\n  --output-dir /home/bing6866/文档/ChatGPT/robosim5G/outputs/E2_E_terminal_evidence\n```\n"
    (output / "README_E终端证据.md").write_text(text, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--e2-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    records, sources = collect(args.e2_dir)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    configure()
    matches_figure(records, args.output_dir)
    coverage_figure(records, args.output_dir)
    export(records, sources, args.e2_dir, args.output_dir)
    print(f"Rechecked 3 public pcaps; exported 2 PNG/SVG evidence figures to {args.output_dir}")


if __name__ == "__main__":
    main()
