#!/usr/bin/env python3
"""Plot all valid formal rounds and their medians from the comparison CSV."""
import argparse
import csv
import math
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use('Agg')
from matplotlib import font_manager
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator
import matplotlib.pyplot as plt


ROOT = Path(__file__).resolve().parents[1]
GROUPS = {'A': 'UE 导航 · 5G', 'B': 'RCC · 直连', 'C': 'RCC · 5G'}
PANELS = (
    ('任务耗时（秒）', ('task_wall_s', '墙钟'), ('task_sim_s', '仿真')),
    ('容器 CPU（逻辑核）', ('ue_cpu_cores', 'UE'), ('rcc_cpu_cores', 'RCC')),
    ('双端 IP 流量（Mb/s）', ('up_mbps', 'UE → RCC'), ('down_mbps', 'RCC → UE')),
)
COLORS = ('#2056ad', '#a64017')
INK, MUTED, GRID = '#172538', '#536779', '#e0e7ef'
VALID = {'true', '1', 'yes', 'valid'}


def formal_rows(source):
    groups = {group: [] for group in GROUPS}
    fields = [key for _, *series in PANELS for key, _ in series]
    with source.open(newline='', encoding='utf-8-sig') as stream:
        reader = csv.DictReader(stream)
        missing = set(['group', 'run', 'valid', 'outcome', *fields]) - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f'Missing summary fields: {sorted(missing)}')
        for row in reader:
            if 'pilot' in row['run'].lower() or row['valid'].strip().lower() not in VALID:
                continue
            for key in fields:
                value = float(row[key])
                if not math.isfinite(value) or value < 0:
                    raise ValueError(f"{row['run']} has an unusable value for {key}")
                row[key] = value
            groups[row['group']].append(row)
    counts = {name: len({row['run'] for row in records}) for name, records in groups.items()}
    if any(counts[name] != 3 or len(records) != 3 for name, records in groups.items()):
        raise ValueError(f'The formal chart requires three unique valid rounds per group: {counts}')
    return groups


def number(value):
    if value >= 10:
        return f'{value:.1f}'
    if value >= .1:
        return f'{value:.2f}'
    if value >= .001:
        return f'{value:.3f}'
    return f'{value:.2g}'


def render(groups, output):
    available = {entry.name for entry in font_manager.fontManager.ttflist}
    families = ('Noto Sans CJK SC', 'Noto Sans CJK JP', 'Droid Sans Fallback')
    font = next((name for name in families if name in available), None)
    if font is None:
        raise RuntimeError('Install Noto Sans CJK or Droid Sans Fallback before plotting')
    plt.rcParams.update({'font.family': font, 'axes.unicode_minus': False,
                         'text.color': INK, 'axes.edgecolor': MUTED,
                         'xtick.color': MUTED, 'ytick.color': MUTED})

    figure, axes = plt.subplots(1, 3, figsize=(13.6, 7.65), facecolor='white')
    figure.subplots_adjust(left=.075, right=.965, top=.715, bottom=.255, wspace=.34)
    figure.text(.075, .925, 'UE 导航与 RCC 导航的三组对照', fontsize=26, weight='bold')
    figure.text(.075, .865, '单台仿真 AGV · 同一仓库地图与两段路线 · 每组 3 轮',
                color=MUTED, fontsize=12.5)
    failures = any(row['outcome'] != 'succeeded' for rows in groups.values() for row in rows)
    for axis, (title, *series) in zip(axes, PANELS):
        maximum = max(row[key] for rows in groups.values() for row in rows for key, _ in series)
        axis.set_title(title, loc='left', fontsize=13.5, weight='bold', pad=30)
        axis.legend(handles=[Line2D([], [], color=color, marker='o', lw=2, markersize=4.5,
                                    label=label) for color, (_, label) in zip(COLORS, series)],
                    loc='lower left', bbox_to_anchor=(-.04, 1.01),
                    frameon=False, fontsize=10, ncol=2, columnspacing=1.2)
        for group_x, rows in enumerate(groups.values()):
            for offset, (color, (key, _)) in zip((-.2, .2), zip(COLORS, series)):
                x = group_x + offset
                center = median(row[key] for row in rows)
                for jitter, row in zip((-.08, 0, .08), rows):
                    face = color if row['outcome'] == 'succeeded' else 'white'
                    axis.scatter(x + jitter, row[key], s=34, facecolors=face, edgecolors=color,
                                 linewidths=1.2, zorder=4)
                axis.hlines(center, x - .145, x + .145, color=color, linewidth=2.1, zorder=3)
                axis.annotate(number(center), (x, max(row[key] for row in rows)), xytext=(0, 8),
                              textcoords='offset points', ha='center', va='bottom',
                              color=color, fontsize=10, weight='bold')
        scale = maximum if maximum > 0 else 1
        axis.set(xlim=(-.48, 2.48), ylim=(-.03 * scale, 1.21 * scale))
        axis.set_xticks(range(len(GROUPS)), [f'{key}\n{label}' for key, label in GROUPS.items()], fontsize=9.6)
        axis.yaxis.set_major_locator(MaxNLocator(nbins=5, min_n_ticks=3))
        axis.tick_params(axis='both', which='both', length=0, pad=8)
        axis.grid(axis='y', color=GRID, linewidth=1)
        axis.set_axisbelow(True)
        axis.spines[['right', 'top', 'left']].set_visible(False)
    note = '点为单轮，短横线和数值为中位数。'
    if failures:
        note += ' 空心点表示该轮任务未全程成功。'
    figure.text(.075, .11, note, color=MUTED, fontsize=10.5)
    figure.text(.075, .074, 'CPU 与流量使用首个目标发出后的同一窗口，最长 6 墙钟秒。',
                color=MUTED, fontsize=10.5)
    output.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output, dpi=160, facecolor='white')
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT / 'summary.csv')
    parser.add_argument('--output', type=Path, default=ROOT / 'assets' / 'comparison.png')
    args = parser.parse_args()
    render(formal_rows(args.source), args.output)


if __name__ == '__main__':
    main()
