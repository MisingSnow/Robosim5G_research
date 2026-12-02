#!/usr/bin/env python3
"""Plot the verified interruption rounds from the archived odometry and velocity logs."""
import json
import math
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.ticker import MultipleLocator


ROOT = Path(__file__).resolve().parents[1]
NS = 10**9
COMMAND_COLOR = '#315ca8'
MOTION_COLOR = '#a24115'


def series(path, topic, zero):
    x, y = [], []
    with path.open() as source:
        for line in source:
            item = json.loads(line)
            if item.get('topic') != topic:
                continue
            seconds = (item['mono_ns'] - zero) / NS
            if -0.75 <= seconds <= 8.6:
                x.append(seconds)
                y.append(math.hypot(*item['linear']))
    return x, y


def main():
    available_fonts = {entry.name for entry in font_manager.fontManager.ttflist}
    families = ('Noto Sans CJK SC', 'Noto Sans CJK JP', 'Droid Sans Fallback')
    family = next((candidate for candidate in families if candidate in available_fonts), None)
    if family is None:
        raise RuntimeError('Install Noto Sans CJK or Droid Sans Fallback before plotting')
    plt.rcParams.update({'font.family': family, 'axes.unicode_minus': False})
    figure, axes = plt.subplots(1, 2, sharex=True, sharey=True, figsize=(12.0, 4.5))
    figure.subplots_adjust(left=0.08, right=0.98, top=0.77, bottom=0.21, wspace=0.12)
    figure.suptitle('RCC 5G 导航定向断流后的停车时间线', x=0.08, y=0.97,
                    ha='left', fontsize=20, weight='bold')
    figure.text(0.08, 0.865, '单台仿真 AGV · 同图同路线 · 注入生效时记为 0 秒',
                color='#475569', fontsize=11)
    rounds = (
        ('uplink', '感知上行断流', 'rcc', '/navigation/cmd_vel', 'RCC 输出'),
        ('downlink', '速度下行断流', 'ue', '/cmd_vel', 'UE 输出'),
    )
    for axis, (name, title, role, topic, command_label) in zip(axes, rounds):
        path = ROOT / 'rounds' / name
        result = json.loads((path / 'verification.json').read_text())
        trigger = result['trigger_mono_ns']
        axis.set_title(title, loc='left', fontsize=13, weight='bold', pad=8)
        axis.axvspan(0, result['fault_seconds'], color='#e6eef9')
        axis.text(result['fault_seconds'] - 0.16, 0.952, '断流窗口', fontsize=9, color='#3f5675',
                  ha='right', va='top', transform=axis.get_xaxis_transform())
        axis.step(*series(path / f'{role}.jsonl', topic, trigger), where='post',
                  color=COMMAND_COLOR, linewidth=1.8, label=command_label)
        axis.plot(*series(path / 'ue.jsonl', '/odom', trigger),
                  color=MOTION_COLOR, linewidth=2.1, label='车体线速度（UE 里程计）')
        for seconds, label, color, y in (
            (result['fault_to_zero_s'], '持续发零', COMMAND_COLOR, 0.76),
            (result['physical_stop_s'], '车体停稳', MOTION_COLOR, 0.44),
        ):
            axis.axvline(seconds, color=color, linewidth=1.0, linestyle='--')
            axis.text(seconds + 0.14, y, f'{label}  {seconds:.2f} s',
                      color=color, fontsize=9, transform=axis.get_xaxis_transform(),
                      bbox=dict(facecolor='white', alpha=0.92, edgecolor='none', pad=2))
        axis.legend(loc='upper right', bbox_to_anchor=(1, -0.16), frameon=False, ncol=2, fontsize=9)
        axis.set(xlim=(-0.65, 8.5), ylim=(-0.012, 0.43))
        axis.xaxis.set_major_locator(MultipleLocator(2))
        axis.yaxis.set_major_locator(MultipleLocator(0.1))
        axis.grid(axis='y', color='#dce1e8', linewidth=0.7)
        axis.spines[['right', 'top']].set_visible(False)
    axes[0].set_ylabel('线速度大小（m/s）')
    figure.supxlabel('距断流生效的墙钟时间（s）', y=0.025, fontsize=11)
    output = ROOT / 'assets' / 'stop-timeline.png'
    output.parent.mkdir(exist_ok=True)
    figure.savefig(output, dpi=185, facecolor='white')


if __name__ == '__main__':
    main()
