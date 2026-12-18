"""Run with Blender in background mode or its bpy Python package."""

import base64
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy

root = Path(__file__).resolve().parents[1] / "frontend-new" / "public" / "models"
window = bpy.context.window
previous = window.scene
scene = bpy.data.scenes.new("SafeRev protection")
window.scene = scene
mats = {}


def part(name, pos, size, color, round=False, angle=0):
    if round:
        bpy.ops.mesh.primitive_cylinder_add(
            vertices=16, radius=0.5, depth=1, location=pos
        )
    else:
        bpy.ops.mesh.primitive_cube_add(size=1, location=pos)
    ob = bpy.context.object
    ob.name = name
    ob.dimensions = size
    ob.rotation_euler.y = angle
    if color not in mats:
        m = bpy.data.materials.new("SafeRev " + color)
        m.diffuse_color = tuple(
            (int(color[i : i + 2], 16) / 255) ** 2.2 for i in (0, 2, 4)
        ) + (1,)
        m.use_nodes = True
        shader = m.node_tree.nodes.get("Principled BSDF")
        shader.inputs["Base Color"].default_value = m.diffuse_color
        shader.inputs["Roughness"].default_value = 0.36
        mats[color] = m
    ob.data.materials.append(mats[color])


def clear():
    for obj in list(scene.objects):
        mesh = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        if not mesh.users:
            bpy.data.meshes.remove(mesh)


def emit(name):
    bpy.context.view_layer.update()
    with TemporaryDirectory() as folder:
        path = Path(folder) / (name + ".gltf")
        bpy.ops.export_scene.gltf(
            filepath=str(path),
            export_format="GLTF_SEPARATE",
            use_active_scene=True,
            export_yup=True,
        )
        data = json.loads(path.read_text(encoding="utf8"))
        for buf in data["buffers"]:
            binary = (path.parent / buf["uri"]).read_bytes()
            buf["uri"] = (
                "data:application/octet-stream;base64,"
                + base64.b64encode(binary).decode()
            )
        (root / path.name).write_text(
            json.dumps(data, separators=(",", ":")) + "\n", encoding="utf8"
        )
    clear()


try:
    dark, brass, red = "1E2735", "E8AB55", "F32029"
    part("Tank", (0, 0, 0.255), (0.214, 0.214, 0.49), red, True)
    part("Base", (0, 0, 0.02), (0.22, 0.22, 0.04), dark, True)
    part("Instruction label", (0, -0.105, 0.29), (0.1, 0.012, 0.17), "FFF2CE")
    part("Band", (0, 0, 0.42), (0.216, 0.216, 0.04), "FFE6AC", True)
    part("Shoulder", (0, 0, 0.515), (0.166, 0.166, 0.05), red, True)
    part("Valve", (0, 0, 0.565), (0.075, 0.075, 0.074), brass, True)
    part("Lever", (-0.056, 0, 0.619), (0.215, 0.048, 0.028), dark, angle=-0.17)
    part("Grip", (-0.09, 0, 0.57), (0.154, 0.05, 0.03), dark, angle=0.16)
    part("Tube", (0.083, 0, 0.57), (0.035, 0.035, 0.122), dark, True, math.pi / 2)
    part("Hose", (0.133, 0, 0.39), (0.031, 0.031, 0.37), dark, True)
    part("Nozzle", (0.133, 0, 0.19), (0.054, 0.054, 0.1), dark, True)
    emit("extinguisher")
    part("Ceiling plate", (0, 0, 0), (0.205, 0.205, 0.025), "DAE4E5", True)
    part("Housing", (0, 0, -0.04), (0.097, 0.097, 0.08), brass, True)
    for side in (-1, 1):
        part(
            "Frame",
            (side * 0.049, 0, -0.118),
            (0.018, 0.023, 0.12),
            brass,
            angle=side * 0.13,
        )
    part("Bulb", (0, 0, -0.118), (0.031, 0.031, 0.097), red, True)
    part("Deflector", (0, 0, -0.182), (0.165, 0.165, 0.018), brass, True)
    emit("sprinkler")
finally:
    clear()
    window.scene = previous
    bpy.data.scenes.remove(scene)
    for material in mats.values():
        if not material.users:
            bpy.data.materials.remove(material)
