"""Generate the lightweight 3D route review symbols inside Blender, in Y-up coordinates."""

import json
import math
import os
from pathlib import Path

import bmesh

parts = {}


def emit(kind, color, vertices, faces, bevel=0):
    bm = bmesh.new()
    try:
        points = [bm.verts.new(p) for p in vertices]
        for f in faces:
            bm.faces.new([points[i] for i in f])
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        if bevel:
            bmesh.ops.bevel(
                bm, geom=list(bm.edges), offset=bevel, segments=2, affect="EDGES"
            )
        bmesh.ops.triangulate(bm, faces=list(bm.faces))
        bm.verts.index_update()
        parts.setdefault(kind, []).append(
            {
                "color": color,
                "vertices": [round(x, 5) for v in bm.verts for x in v.co],
                "faces": [v.index for f in bm.faces for v in f.verts],
            }
        )
    finally:
        bm.free()


def slab(kind, color, outline, y, h, bevel=0.006):
    n = len(outline)
    emit(
        kind,
        color,
        [(x, t, z) for t in (y, y + h) for x, z in outline],
        [list(range(n)), list(range(n, 2 * n))]
        + [[i, (i + 1) % n, (i + 1) % n + n, i + n] for i in range(n)],
        bevel,
    )


def box(kind, color, x1, z1, x2, z2, y, h, bevel=0.006):
    slab(kind, color, [(x1, z1), (x2, z1), (x2, z2), (x1, z2)], y, h, bevel)


def flame(color, rings):
    verts = []
    faces = []
    for i, (cx, cz, h, r) in enumerate(rings):
        for j in range(10):
            a = j * math.pi / 5 + i * 0.12
            verts.append((cx + r * math.sin(a), h, cz + r * math.cos(a)))
            if i:
                k = (i - 1) * 10 + j
                l = (i - 1) * 10 + (j + 1) % 10
                faces.append([k, l, l + 10, k + 10])
    emit(
        "fire",
        color,
        verts,
        faces + [list(range(10)), list(range(len(verts) - 10, len(verts)))],
    )


flame(
    "#ff4619",
    [
        (0, 0, 0, 0.14),
        (0, 0, 0.21, 0.29),
        (-0.03, 0, 0.42, 0.22),
        (0.07, 0, 0.64, 0.12),
        (-0.06, 0, 0.97, 0.006),
    ],
)
flame(
    "#ffad18",
    [
        (0.04, 0.16, 0.01, 0.08),
        (0.04, 0.19, 0.16, 0.18),
        (0.06, 0.19, 0.32, 0.12),
        (-0.01, 0.16, 0.61, 0.005),
    ],
)
flame(
    "#ffdf61",
    [(-0.15, 0.1, 0.03, 0.05), (-0.2, 0.1, 0.18, 0.13), (-0.27, 0.06, 0.5, 0.005)],
)
box("sign", "#143333", -0.4, -0.23, 0.4, 0.23, 0, 0.085, 0.024)
box("sign", "#00b584", -0.38, -0.21, 0.38, 0.21, 0.085, 0.016)
slab(
    "sign",
    "#f6fff9",
    [
        (-0.27, -0.052),
        (0.05, -0.052),
        (0.05, -0.16),
        (0.29, 0),
        (0.05, 0.16),
        (0.05, 0.052),
        (-0.27, 0.052),
    ],
    0.102,
    0.014,
    0.003,
)
box("leaf", "#88431c", 0, -0.028, 1, 0.028, 0, 1, 0.009)
box("leaf", "#e7b779", 0.04, -0.033, 0.96, 0.033, 0.04, 0.92)
box("leaf", "#335e64", 0.17, -0.036, 0.83, 0.036, 0.61, 0.25)
box("leaf", "#202b32", 0.74, -0.085, 0.91, 0.085, 0.47, 0.034)
box("leaf", "#243437", 0, -0.04, 0.045, 0.04, 0, 1)
Path(os.environ["SAFEREV_SYMBOLS"]).write_text(
    json.dumps(parts, separators=(",", ":")) + "\n", encoding="utf8"
)
