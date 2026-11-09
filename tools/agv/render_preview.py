#!/usr/bin/env python3
"""Render the actual STL triangles, with no additional mesh simplification."""

import argparse
import json
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection


ROOT = Path(__file__).resolve().parents[2]
DESCRIPTION = ROOT / 'demo_containerized/images/simulation/gazebo_launch/src/robosim_agv_description'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--description', type=Path, default=DESCRIPTION)
    parser.add_argument('--output', type=Path, default=ROOT / 'docs/assets/agv_model_preview.png')
    args = parser.parse_args()
    measured = json.loads((args.description / 'config/cad_measurements.json').read_text())
    radius = measured['differential_drive']['wheel_radius_m']
    separation = measured['differential_drive']['wheel_separation_m']
    datatype = np.dtype([('normal', '<f4', (3,)), ('vertices', '<f4', (3, 3)), ('attribute', '<u2')])
    triangles, colors = [], []
    for name, offset_y, color in [('body.stl', 0, [.57, .66, .73]),
                                  ('wheel_left.stl', separation / 2, [.13, .16, .20]),
                                  ('wheel_right.stl', -separation / 2, [.13, .16, .20])]:
        contents = (args.description / 'meshes' / name).read_bytes()
        mesh = np.frombuffer(contents, dtype=datatype, offset=84)['vertices'].copy()
        mesh[:, :, 1] += offset_y
        mesh[:, :, 2] += radius
        normal = np.cross(mesh[:, 1] - mesh[:, 0], mesh[:, 2] - mesh[:, 0])
        normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)
        shade = .45 + .55 * np.abs(normal @ np.array([.3, -.4, .866]))
        triangles.append(mesh)
        colors.append(np.clip(np.array(color)[None, :] * shade[:, None], 0, 1))
    fig = plt.figure(figsize=(14, 8), facecolor='#eef2f6')
    for index, azimuth in enumerate([-45, 135]):
        axes = fig.add_subplot(1, 2, index + 1, projection='3d')
        axes.set_facecolor('#eef2f6')
        axes.add_collection3d(Poly3DCollection(np.concatenate(triangles),
                              facecolors=np.concatenate(colors), edgecolors='none', rasterized=True))
        axes.set(xlim=(-.42, .42), ylim=(-.42, .42), zlim=(0, 1),
                 xlabel='X forward (m)', ylabel='Y left (m)', zlabel='Z up (m)')
        axes.set_box_aspect((.84, .84, 1))
        axes.view_init(elev=22, azim=azimuth)
        axes.grid(False)
        axes.set_title('Front / right view' if index == 0 else 'Rear / left view')
    fig.suptitle('AGV CAD conversion: invalid STEP faces omitted; valid geometry retained', fontsize=15)
    fig.text(.5, .025, 'Actual exported triangles; no additional preview decimation', ha='center')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.output, dpi=140, bbox_inches='tight')
    print(args.output)


if __name__ == '__main__':
    main()
