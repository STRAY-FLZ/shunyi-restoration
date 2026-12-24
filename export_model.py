"""Publish only static triangles, local transforms and plain material colors."""
import json
import re
import struct
import sys
from pathlib import Path

import bpy
import numpy as np

source, target = map(Path, sys.argv[1:])
if source.suffix != ".blend" or target.suffix != ".glb":
    raise ValueError("Expected a .blend source and a separate .glb destination")
bpy.ops.wm.open_mainfile(filepath=str(source.resolve()), use_scripts=False)
scene = bpy.context.scene
scene.frame_set(1)
depsgraph = bpy.context.evaluated_depsgraph_get()
doc = dict(asset=dict(version="2.0", generator="Shunyi Restoration D.03",
                      copyright="Spatial references: Esri World Imagery / Vantor 2025, OpenStreetMap contributors (ODbL)"),
           scene=0, scenes=[dict(nodes=[])], nodes=[], meshes=[], materials=[], accessors=[], bufferViews=[])
binary = bytearray()
mesh_ids = {}
material_ids = {}


def append(key, item):
    doc[key].append(item)
    return len(doc[key]) - 1


def accessor(a, position=False):
    offset = len(binary)
    binary.extend(a.tobytes())
    binary.extend(bytes(-len(binary) % 4))
    view = append("bufferViews", dict(buffer=0, byteOffset=offset, byteLength=a.nbytes,
                                      target=34962 if position else 34963))
    if position:
        return append("accessors", dict(bufferView=view, componentType=5126, type="VEC3",
                      count=len(a), min=a.min(axis=0).tolist(), max=a.max(axis=0).tolist()))
    return append("accessors", dict(bufferView=view, componentType=5123 if a.itemsize==2 else 5125,
                                    type="SCALAR", count=a.size))


def material(m):
    if m not in material_ids:
        color = np.clip(m.diffuse_color[:3], 0, 1).tolist() if m else [.4]*3
        pbr = dict(baseColorFactor=color+[1], metallicFactor=float(m.metallic) if m else 0,
                   roughnessFactor=float(m.roughness) if m else .65)
        material_ids[m] = append("materials", dict(doubleSided=True, pbrMetallicRoughness=pbr))
    return material_ids[m]


def geometry(mesh, slots):
    mesh.calc_loop_triangles()
    vertices = np.empty(len(mesh.vertices)*3, dtype="<f4")
    mesh.vertices.foreach_get("co", vertices)
    vertices = vertices.reshape(-1, 3)
    triangles = np.empty(len(mesh.loop_triangles)*3, dtype=np.int32)
    mesh.loop_triangles.foreach_get("vertices", triangles)
    triangles = triangles.reshape(-1, 3)
    indices = np.empty(len(triangles), dtype=np.int32)
    mesh.loop_triangles.foreach_get("material_index", indices)
    primitives = []
    for index in np.unique(indices):
        coords = vertices[triangles[indices == index].ravel()]
        points, ids = np.unique(coords, axis=0, return_inverse=True)
        ids = ids.reshape(-1, 3)
        ids = ids[(ids[:,0]!=ids[:,1]) & (ids[:,0]!=ids[:,2]) & (ids[:,1]!=ids[:,2])]
        if not len(ids):
            continue
        compact = ids.astype("<u2" if len(points)<65536 else "<u4")
        mat = slots[index] if index < len(slots) else None
        primitives.append(dict(attributes=dict(POSITION=accessor(points, True)),
                               indices=accessor(compact), material=material(mat)))
    if primitives:
        return append("meshes", dict(primitives=primitives))


# Only geometry is read. Source image buffers, UVs, properties, animation and
# camera tracks never enter the output document. Preserve shared tree meshes.
axis = np.array([[1,0,0,0],[0,0,1,0],[0,-1,0,0],[0,0,0,1]])
for obj in scene.objects:
    if obj.hide_render or obj.type not in {"MESH", "CURVE", "FONT"}:
        continue
    slots = tuple(s.material for s in obj.material_slots)
    key = (obj.data, slots)
    if key not in mesh_ids:
        if obj.type == "MESH":
            mesh_ids[key] = geometry(obj.data, slots)
        else:
            evaluated = obj.evaluated_get(depsgraph)
            mesh_ids[key] = geometry(evaluated.to_mesh(), slots)
            evaluated.to_mesh_clear()
    if mesh_ids[key] is None:
        continue
    label = re.match(r"L[0-9]{2}|BASE|ROADS", obj.name)
    name = (label.group() if label else "Part") + f"-{len(doc['nodes']):04}"
    matrix = (axis @ np.array(obj.matrix_world)).T.ravel().tolist()
    n = append("nodes", dict(name=name, mesh=mesh_ids[key], matrix=matrix))
    doc["scenes"][0]["nodes"].append(n)

doc["buffers"] = [dict(byteLength=len(binary))]
header = json.dumps(doc, separators=(",", ":"), allow_nan=False).encode()
header += b" " * (-len(header) % 4)
with target.open("wb") as out:
    out.write(struct.pack("<4sIII4s", b"glTF", 2, 28+len(header)+len(binary), len(header), b"JSON"))
    out.write(header)
    out.write(struct.pack("<I4s", len(binary), b"BIN\0"))
    out.write(binary)
print(len(doc["meshes"]), len(doc["nodes"]), target.stat().st_size)
