import bpy, os
from pathlib import Path

# Run from Blender's Text Editor with this script loaded from disk.
root = Path(__file__).resolve().parents[1] / "frontend-new" / "public" / "models"
root.mkdir(exist_ok=True, parents=True)
win = bpy.context.window
previous = win.scene
scene = bpy.data.scenes.new("SafeRev export")
win.scene = scene
mats = {}


def block(name, pos, size, color, bevel=0.012):
    bpy.ops.mesh.primitive_cube_add(size=1, location=pos)
    obj = bpy.context.object
    obj.name = name
    obj.dimensions = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if color not in mats:
        m = bpy.data.materials.new("SR " + color)
        m.diffuse_color = tuple(
            (int(color[i : i + 2], 16) / 255) ** 2.2 for i in (0, 2, 4)
        ) + (1,)
        m.use_nodes = True
        shader = m.node_tree.nodes.get("Principled BSDF")
        shader.inputs["Base Color"].default_value = m.diffuse_color
        shader.inputs["Roughness"].default_value = 0.62
        mats[color] = m
    obj.data.materials.append(mats[color])
    mod = obj.modifiers.new("Soft edge", "BEVEL")
    mod.width = bevel
    mod.segments = 3


def export(name):
    bpy.context.view_layer.update()
    bpy.ops.export_scene.gltf(
        filepath=str(root / (name + ".glb")),
        use_active_scene=True,
        export_apply=True,
        export_format="GLB",
        export_yup=True,
        export_cameras=False,
        export_lights=False,
    )
    for ob in list(scene.objects):
        mesh = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        if not mesh.users:
            bpy.data.meshes.remove(mesh)


try:
    block("Skirting", (0, 0, 0.05), (0.92, 0.92, 0.1), "344052")
    block("Carcass", (0, 0.02, 0.52), (1, 0.96, 0.9), "946144")
    for x in [-1, 1]:
        block("Veneer", (x * 0.245, -0.472, 0.52), (0.48, 0.05, 0.87), "DCAB77")
        block("Pull", (x * 0.05, -0.506, 0.55), (0.024, 0.025, 0.19), "323C49")
    block("Crown", (0, 0, 0.975), (1, 1, 0.05), "E9BC88")
    export("storage")
    block("Equipment", (0, 0, 0.49), (1, 1, 0.98), "53657A", 0.04)
    for i in range(6):
        block("Vent", (0, -0.5, 0.18 + i * 0.063), (0.78, 0.03, 0.025), "253342")
    block("Panel", (0, -0.502, 0.8), (0.8, 0.02, 0.19), "D5DFE4")
    block("Indicator", (0.26, -0.518, 0.8), (0.09, 0.02, 0.06), "11D499")
    export("equipment")
    block("Partition", (0, 0, 0.5), (1, 1, 1), "DFE8ED", 0.006)
    block("Base", (0, 0, 0.045), (1, 1.01, 0.09), "7B91A2", 0.003)
    block("Cap", (0, 0, 0.992), (1, 1.02, 0.016), "FFFFFF", 0.004)
    export("wall")
    for x in [-0.475, 0.475]:
        block("Jamb", (x, 0, 0.5), (0.05, 0.12, 1), "32675F")
    block("Lintel", (0, 0, 0.975), (1, 0.12, 0.05), "42897F")
    block("Threshold", (0, 0, 0.01), (1, 0.16, 0.02), "73DAC2")
    export("opening")
    result = {p.name: p.stat().st_size for p in root.glob("*.glb")}
finally:
    win.scene = previous
    bpy.data.scenes.remove(scene)
    for mat in mats.values():
        if not mat.users:
            bpy.data.materials.remove(mat)
