#!/usr/bin/env python3
"""Render the logged Stage 3 map-coordinate estimates over its occupancy grid."""
import csv
import gzip
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import font_manager
from matplotlib.colors import ListedColormap
from matplotlib.patches import FancyArrowPatch, Rectangle
from matplotlib.ticker import MultipleLocator
import matplotlib.pyplot as plt
import numpy as np


ASSETS = Path(__file__).resolve().parent
RUN = "nav_5g_nat_path"
SOURCE = ASSETS.parents[1] / "stage3_5g" / "rounds" / RUN / "goal-run"
COLORS = ("#2553A0", "#138278")
INK, MUTED = "#172945", "#516581"
XLIM, YLIM = (-1.25, 2.35), (-1.05, 1.50)


def configure_fonts():
    available = {record.name for record in font_manager.fontManager.ttflist}
    for family in ("Noto Sans CJK SC", "Noto Sans CJK JP", "Droid Sans Fallback"):
        if family in available:
            plt.rcParams.update({"font.family": family, "axes.unicode_minus": False})
            return
    raise RuntimeError("A Chinese-capable font is required")


def load_route():
    with gzip.open(SOURCE / "map.json.gz", "rt", encoding="utf-8") as data:
        grid = json.load(data)
    with (SOURCE / "goals.json").open(encoding="utf-8") as data:
        goals = json.load(data)
    if grid["frame"] != "map" or abs(grid["origin"]["yaw"]) > 1e-8:
        raise ValueError("Expected the recorded axis-aligned map occupancy grid")
    if [goal["target"]["label"] for goal in goals] != ["A", "C"] or any(goal["status"] != 4 for goal in goals):
        raise ValueError("Expected the two successful archived targets A and C")
    start = goals[0]["start_pose"]["wall_ns"]
    finish = goals[-1]["end_pose"]["wall_ns"]
    with (SOURCE / "topics.csv").open(encoding="utf-8", newline="") as data:
        observations = [
            (int(row["wall_ns"]), float(row["x"]), float(row["y"]))
            for row in csv.DictReader(data)
            if row["topic"] == "/tf_map_base" and row["frame"] == "map"
            and start <= int(row["wall_ns"]) <= finish
        ]
    split = next(i for i, each in enumerate(observations) if each[0] >= goals[1]["sent_wall_ns"])
    if split < 3 or len(observations) - split < 3:
        raise ValueError("Insufficient pose observations for both segments")
    return grid, goals, observations[:split], observations[split - 1:]


def backdrop(axis, grid, accent=False):
    occupancy = np.asarray(grid["data"]).reshape(grid["height"], grid["width"])
    classes = np.where(occupancy < 0, 1, np.where(occupancy >= 65, 2, 0))
    origin = grid["origin"]
    meter = grid["resolution"]
    extent = (origin["x"], origin["x"] + grid["width"] * meter,
              origin["y"], origin["y"] + grid["height"] * meter)
    axis.imshow(classes, origin="lower", extent=extent, interpolation="nearest",
                cmap=ListedColormap(["#FFFFFF", "#E8EFF7", "#778FAA" if accent else "#B3C4D6"]),
                vmin=0, vmax=2, zorder=0)
    axis.set_aspect("equal")


def annotate(axis, label, point, position, color, align="left"):
    axis.annotate(label, point, xytext=position, textcoords="data", color=color, size=13,
                  va="center", ha=align, zorder=7,
                  arrowprops={"arrowstyle": "-", "color": color, "lw": 1.1,
                              "shrinkA": 4, "shrinkB": 7},
                  bbox={"boxstyle": "round,pad=.15", "facecolor": "white", "edgecolor": "none", "alpha": .95})


def render():
    configure_fonts()
    grid, goals, first, second = load_route()
    figure = plt.figure(figsize=(11.4, 7.1), facecolor="white")
    detail = figure.add_axes([0.105, 0.175, 0.62, 0.70])
    overview = figure.add_axes([0.735, 0.295, 0.225, 0.475])
    backdrop(detail, grid, accent=True)
    backdrop(overview, grid)
    detail.set(xlim=XLIM, ylim=YLIM, xlabel="地图 x（m）", ylabel="地图 y（m）")
    detail.xaxis.set_major_locator(MultipleLocator(0.5))
    detail.yaxis.set_major_locator(MultipleLocator(0.5))
    detail.grid(color="#E7EEF6", linewidth=0.8, zorder=1)
    detail.tick_params(labelsize=11, colors=MUTED, length=3)
    for label in (detail.xaxis.label, detail.yaxis.label):
        label.set(size=12, color=INK)
    for frame in detail.spines.values():
        frame.set_color("#BFCBDA")
    for frame in overview.spines.values():
        frame.set_color("#CBD6E4")
    overview.set_xticks([])
    overview.set_yticks([])
    overview.set_title("仓库全图与放大范围", color=MUTED, size=12, pad=10)
    overview.add_patch(Rectangle((XLIM[0], YLIM[0]), XLIM[1]-XLIM[0], YLIM[1]-YLIM[0],
                                 linewidth=1.8, edgecolor=COLORS[0], facecolor="#CEE1F5", alpha=.8))

    for rows, color, label in zip((first, second), COLORS, ("直行段 · 朝目标 A", "转向段 · 朝目标 C")):
        points = [(x, y) for _, x, y in rows]
        detail.plot(*zip(*points), color=color, lw=2.45, marker="o", markersize=4.0,
                    markeredgecolor="white", markeredgewidth=0.55, label=label, zorder=3)
        i = len(points) // 2
        detail.add_patch(FancyArrowPatch(
            points[i], points[i + 1], arrowstyle="-|>", mutation_scale=13, color=color, lw=1.7,
            shrinkA=0, shrinkB=0, zorder=4,
        ))

    targets = [(goal["target"]["x"], goal["target"]["y"]) for goal in goals]
    detail.scatter(*zip(*targets), color="#F9C96C", edgecolor="#8C5A20", marker="*", s=202,
                   linewidth=1.2, label="设定目标", zorder=6)
    start = first[0][1:]
    end = second[-1][1:]
    detail.scatter(*start, facecolor="white", edgecolor=INK, marker="o", s=72,
                   linewidth=1.6, zorder=5)
    detail.scatter(*end, facecolor="white", edgecolor=COLORS[1], marker="s", s=74,
                   linewidth=1.85, zorder=5)
    annotate(detail, "起点（0, 0）", start, (-.88, -.31), INK)
    annotate(detail, "目标 A（1.2, 0）", targets[0], (.63, -.58), "#85551B")
    annotate(detail, "目标 C（1.2, 0.8）", targets[1], (.29, 1.12), "#85551B")
    annotate(detail, "末态估计", end, (1.68, .67), COLORS[1])
    figure.legend(loc="upper left", bbox_to_anchor=(.102, .965), ncol=3, frameon=False,
                  fontsize=12, handlelength=1.9, labelcolor=INK, columnspacing=1.7)
    figure.text(.105, .061, f"阶段③ RCC 5G · {RUN} · 地图坐标轨迹为 AMCL 定位估计",
                size=11.5, color=MUTED)
    figure.savefig(ASSETS / "stage3-map-trajectory.png", dpi=180, facecolor="white")
    plt.close(figure)


if __name__ == "__main__":
    render()
