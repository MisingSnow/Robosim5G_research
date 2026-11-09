#!/usr/bin/env python3
"""Rebuild this AGV's metre-scale visual meshes from the original STEP.

Install requirements-cad.txt in a disposable venv first. This script is specific
 to the SHA-256 below: solid/shell indices are audited against that CAD file,
 rather than guessing which cylindrical components are driven wheels.

Example:
  python tools/agv/prepare_cad.py --source ../三周AGV-新底盘加高5cm-250410/三轴AGV.STEP

Only visual meshes and cad_measurements.json are generated. Physics, mass,
 friction and speed limits are deliberately configured separately.
"""
from pathlib import Path
import argparse
import hashlib
import json
import struct

EXPECTED_SHA256 = 'e27576d34db80418a5e13a414b98e0c259a5f5c80bcbd3ed4f7aa4bddb0798e7'
CHASSIS_LEAF = 51
WHEELS = {
    'right': {'solid': 25, 'shell': 0, 'cad_center_mm': [258.7, -90.5, -8.0]},
    'left': {'solid': 26, 'shell': 91, 'cad_center_mm': [-258.7, -90.5, -8.0]},
}
BASE_CAD_MM = [0.0, -90.5, -8.0]
GEOMETRY_AUDIT = []


def arguments():
    repo = Path(__file__).resolve().parents[2]
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', type=Path, default=repo.parent / '三周AGV-新底盘加高5cm-250410/三轴AGV.STEP')
    p.add_argument('--output', type=Path, default=repo / 'demo_containerized/images/simulation/gazebo_launch/src/robosim_agv_description')
    p.add_argument('--cache-dir', type=Path, default=Path('/tmp/robosim5g-agv-cad-' + EXPECTED_SHA256[:12]))
    p.add_argument('--body-faces', type=int, default=180000)
    p.add_argument('--wheel-faces', type=int, default=30000)
    return p.parse_args()


def imports():
    # Delayed so --help is usable without CAD dependencies.
    global O
    from types import SimpleNamespace
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    from OCP.TDocStd import TDocStd_Document
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDF import TDF_Label
    from OCP.collections import Sequence_TDF_Label
    from OCP.TDataStd import TDataStd_Name
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_SOLID, TopAbs_FACE, TopAbs_SHELL, TopAbs_REVERSED
    from OCP.TopoDS import TopoDS, TopoDS_Shape
    from OCP.BRepTools import BRepTools
    from OCP.BRep import BRep_Builder, BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepCheck import BRepCheck_Analyzer
    O = SimpleNamespace(**locals())


def shapes(shape, kind, avoid=None):
    e = O.TopExp_Explorer(shape, kind) if avoid is None else O.TopExp_Explorer(shape, kind, avoid)
    while e.More():
        yield e.Current()
        e.Next()


def read_brep(path):
    shape = O.TopoDS_Shape()
    if not O.BRepTools.Read_s(shape, str(path), O.BRep_Builder()):
        raise RuntimeError(f'Cannot read cached CAD shape: {path}')
    return shape


def source_to_cache(source, cache):
    index = cache / 'index.json'
    if index.exists():
        data = json.loads(index.read_text())
        if data['source_sha256'] == EXPECTED_SHA256:
            return data['leaves']
    cache.mkdir(parents=True, exist_ok=True)
    doc = O.TDocStd_Document(O.TCollection_ExtendedString('AGV'))
    reader = O.STEPCAFControl_Reader()
    reader.SetNameMode(True)
    reader.SetColorMode(False)
    reader.SetLayerMode(False)
    print('Reading STEP assembly; this may take several minutes.', flush=True)
    reader.ReadFile(str(source))
    if not reader.Transfer(doc):
        raise RuntimeError('OpenCascade could not transfer STEP geometry')
    tool = O.XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    roots = O.Sequence_TDF_Label()
    tool.GetFreeShapes(roots)
    leaves = []

    def walk(label, parent, path):
        referred = O.TDF_Label()
        target = referred if tool.GetReferredShape_s(label, referred) else label
        location = parent.Multiplied(tool.GetLocation_s(label))
        attribute = O.TDataStd_Name()
        name = attribute.Get().ToExtString() if target.FindAttribute(O.TDataStd_Name.GetID_s(), attribute) else ''
        children = O.Sequence_TDF_Label()
        if tool.GetComponents_s(target, children):
            for i in range(1, children.Length() + 1):
                walk(children.Value(i), location, path + [name])
        else:
            shape = tool.GetShape_s(target).Moved(location)
            idx = len(leaves)
            O.BRepTools.Write_s(shape, str(cache / f'leaf-{idx:03}.brep'))
            leaves.append({'id': idx, 'occt_name_path': path + [name]})

    for i in range(1, roots.Length() + 1):
        walk(roots.Value(i), O.TopLoc_Location(), [])
    if len(leaves) != 52:
        raise RuntimeError(f'Expected 52 placed leaf parts; imported {len(leaves)}')
    chassis = read_brep(cache / 'leaf-051.brep')
    shells = list(shapes(chassis, O.TopAbs_SHELL, O.TopAbs_SOLID))
    solids = list(shapes(chassis, O.TopAbs_SOLID))
    if len(shells) != 105 or len(solids) != 61:
        raise RuntimeError(f'Unexpected chassis topology: {len(solids)} solids, {len(shells)} shells')
    for side, info in WHEELS.items():
        O.BRepTools.Write_s(shells[info['shell']], str(cache / f'tire-{side}.brep'))
    index.write_text(json.dumps({'source_sha256': EXPECTED_SHA256, 'leaves': leaves}, ensure_ascii=False, indent=2) + '\n')
    return leaves


def face_triangles(shape, component='unknown'):
    # This STEP contains 52 references to the UINT64_MAX sentinel. In the BM
    # KTH40 module they leave broken face boundaries; meshing these faces makes
    # large stray triangles. Neither tessellation nor decimation repairs CAD.
    # Keep valid geometry, quarantine invalid faces, and record the omission.
    shape_valid = O.BRepCheck_Analyzer(shape).IsValid()
    invalid_faces = []
    # 0.7 mm linear / 0.4 rad angular tolerance, before optional decimation.
    O.BRepMesh_IncrementalMesh(shape, 0.7, False, 0.4, True)
    for face_index, item in enumerate(shapes(shape, O.TopAbs_FACE)):
        face = O.TopoDS.Face(item)
        if not shape_valid and not O.BRepCheck_Analyzer(face).IsValid():
            invalid_faces.append(face_index)
            continue
        location = O.TopLoc_Location()
        tri = O.BRep_Tool.Triangulation_s(face, location)
        if tri is None:
            continue
        transform = location.Transformation()
        for i in range(1, tri.NbTriangles() + 1):
            ids = list(tri.Triangle(i).Get())
            if face.Orientation() == O.TopAbs_REVERSED:
                ids[1], ids[2] = ids[2], ids[1]
            yield [tri.Node(n).Transformed(transform).Coord() for n in ids]
    if invalid_faces:
        GEOMETRY_AUDIT.append({'component': component,
                               'invalid_face_indices': invalid_faces,
                               'invalid_face_count': len(invalid_faces),
                               'action': 'omitted; no invented replacement surfaces'})


def cad_to_ros(point, origin=BASE_CAD_MM):
    x, y, z = [point[i] - origin[i] for i in range(3)]
    return [-z * .001, -x * .001, y * .001]


def write_stl(items, path, origin, component_labels=None):
    import numpy as np
    count = 0
    with path.open('wb') as out:
        out.write(b'AGV CAD mesh; metres; ROS axes'.ljust(80, b'\0'))
        out.write(struct.pack('<I', 0))
        for index, shape in enumerate(items):
            label = component_labels[index] if component_labels else f'{path.stem}:{index}'
            for tri in face_triangles(shape, label):
                pts = np.array([cad_to_ros(p, origin) for p in tri])
                normal = np.cross(pts[1] - pts[0], pts[2] - pts[0])
                length = np.linalg.norm(normal)
                if length > 0:
                    normal /= length
                out.write(struct.pack('<12fH', *normal, *pts.flatten(), 0))
                count += 1
        out.seek(80)
        out.write(struct.pack('<I', count))
    return count


def simplify(path, max_faces):
    import vtk
    read = vtk.vtkSTLReader()
    read.SetFileName(str(path))
    read.Update()
    data = read.GetOutput()
    before = data.GetNumberOfCells()
    if before > max_faces:
        dec = vtk.vtkQuadricDecimation()
        dec.SetInputData(data)
        dec.SetTargetReduction(1 - max_faces / before)
        dec.VolumePreservationOn()
        dec.Update()
        data = dec.GetOutput()
    writer = vtk.vtkSTLWriter()
    writer.SetFileName(str(path))
    writer.SetFileTypeToBinary()
    writer.SetInputData(data)
    if not writer.Write():
        raise RuntimeError(f'Cannot write {path}')
    b = data.GetBounds()
    return {'triangles_before_decimation': before, 'triangles': data.GetNumberOfCells(),
            'bounds_m': {'min': [b[0], b[2], b[4]], 'max': [b[1], b[3], b[5]]},
            'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'bytes': path.stat().st_size}


def measurements(source, meshes):
    return {
        'source': {'file': source.name, 'sha256': EXPECTED_SHA256, 'bytes': source.stat().st_size,
                   'format': 'STEP AP214, SolidWorks 2020', 'cad_units': 'mm', 'placed_leaf_parts': 52,
                   'chassis_solids': 61, 'chassis_non_solid_shells': 105},
        'coordinate_convention': {
            'base_link_origin_in_cad_mm': BASE_CAD_MM,
            'cad_to_ros': 'ROS X=-(CAD Z+8)/1000, Y=-CAD X/1000, Z=(CAD Y+90.5)/1000',
            'evidence': 'CAD Y is the vertical assembly/lift axis. Helios and D435 are on CAD negative Z; forward is assigned toward those sensors.',
            'mesh_units': 'm', 'body_mesh_frame': 'base_link',
            'wheel_mesh_frame': 'each wheel centre; same axis directions as base_link; rotation axle is Y',
            'base_link_height_above_ground_m': .0625},
        'dimensions_m': {'length': .71307385, 'width': .61000734, 'height': .943,
                         'base_link_bounds': {'min': [-.36007385, -.30500367, -.0625], 'max': [.353, .30500367, .8805]},
                         'method': 'Finite trimmed solid bounds plus wheel triangulation; no unbounded curve/surface control-point boxes.'},
        'differential_drive': {'wheel_radius_m': .0625, 'wheel_separation_m': .5174,
                               'wheel_collision_width_m': .038,
                               'wheel_visible_max_width_m_approx': .04271,
                               'left_joint_xyz_m': [0, .2587, 0], 'right_joint_xyz_m': [0, -.2587, 0],
                               'cad_wheel_centres_mm': {side: info['cad_center_mm'] for side, info in WHEELS.items()},
                               'method': 'Two mirrored hub/tyre axes at CAD Y=-90.5,Z=-8mm; visible tyre outer radial extent is approximately62.5mm.'},
        'support_wheels': {
            'cad_type': 'four dual-wheel swivel casters; fixed appearance only in this version',
            'equivalent_sphere_radius_m': .0375,
            'equivalent_sphere_centres_base_link_m': [[.272, .183, -.025], [.27195457, -.18304543, -.025], [-.238, .1977, -.025], [-.238, -.1977, -.025]],
            'method': 'CAD tyre torus major radius12.5+minor radius25mm; CAD wheel axle Y=-115.5mm; sphere at pair midpoint is a simulation approximation.'},
        'sensor_reference': {'planar_lidar_xyz_base_link_m': [.303, 0, .1899],
                             'method': 'Centre of the placed Helios product bounding box including connector; reference for a virtual planar scanner, not a calibrated Helios optical origin.',
                             'imu_xyz_base_link_m': [0, 0, 0], 'imu_placement': 'virtual sensor assumption'},
        'mesh_preparation': {'linear_deflection_mm': .7, 'angular_deflection_rad': .4,
                             'body_exclusions': 'TRC2 chassis solid25/26 (hubs) and all105 standalone shells; primary tyre shells0/91 are exported separately. Other103 tiny tyre lettering/detail shells are omitted.',
                             'fixed_upper_structure': 'All XYZ axes are frozen at the source CAD pose; visual body includes four support caster assemblies.',
                             'source_quirks': 'The STEP contains52 references to #18446744073709551615 (UINT64_MAX). The BM KTH40 module has invalid face boundaries; those faces are omitted and logged. Re-export that part from SolidWorks for complete geometry. Some tyre detail surfaces also have unbounded boxes; bounded triangulation is used.',
                             'geometry_audit': GEOMETRY_AUDIT,
                             'meshes': meshes},
        'not_inferred_from_cad': ['mass', 'centre_of_mass', 'inertia_tensor', 'friction', 'motor_torque', 'velocity_limits', 'acceleration_limits', 'sensor_calibration'],
    }


def main():
    a = arguments()
    source_hash = hashlib.sha256(a.source.read_bytes()).hexdigest()
    if source_hash != EXPECTED_SHA256:
        raise SystemExit('This conversion mapping was audited for a different STEP. Re-audit solid/shell indices before using another CAD revision.')
    imports()
    leaves = source_to_cache(a.source, a.cache_dir)
    a.output.joinpath('meshes').mkdir(parents=True, exist_ok=True)
    a.output.joinpath('config').mkdir(parents=True, exist_ok=True)
    chassis = list(shapes(read_brep(a.cache_dir / 'leaf-051.brep'), O.TopAbs_SOLID))
    body = [read_brep(a.cache_dir / f'leaf-{i:03}.brep') for i in range(51)]
    body_labels = [f'leaf-{i:03}' for i in range(51)]
    for i, shape in enumerate(chassis):
        if i not in (25, 26):
            body.append(shape)
            body_labels.append(f'chassis-solid-{i}')
    products = {}
    path = a.output / 'meshes/body.stl'
    print('Meshing fixed body...', flush=True)
    write_stl(body, path, BASE_CAD_MM, body_labels)
    products[path.name] = simplify(path, a.body_faces)
    for side, info in WHEELS.items():
        path = a.output / f'meshes/wheel_{side}.stl'
        print(f'Meshing {side} wheel...', flush=True)
        write_stl([read_brep(a.cache_dir / f'tire-{side}.brep'), chassis[info['solid']]], path, info['cad_center_mm'])
        products[path.name] = simplify(path, a.wheel_faces)
    report = measurements(a.source, products)
    (a.output / 'config/cad_measurements.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(products, indent=2), flush=True)


if __name__ == '__main__':
    main()
