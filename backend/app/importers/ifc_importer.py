"""Single-storey IFC STEP subset. Never infer a leaf hand from its location."""

import re
from math import isfinite
from uuid import uuid4

from shapely.errors import GEOSException
from shapely.geometry import LineString, Polygon

from backend.app.models.layout import LayoutDocument, LayoutElement

MAX_BYTES = 4 * 1024 * 1024
TOKEN = re.compile(
    r"\s+|/\*.*?\*/|'(?:''|[^'])*'|#[0-9]+|[(),;=]|[^#\s'(),;=/]+", re.DOTALL
)
TYPES = {
    "IFCWALL": "wall",
    "IFCWALLSTANDARDCASE": "wall",
    "IFCSPACE": "room",
    "IFCDOOR": "door",
    "IFCFURNISHINGELEMENT": "furniture",
    "IFCFURNITURE": "furniture",
}


def records(content):
    text = content.decode("utf-8-sig")

    def tokens():
        pos = 0
        while pos < len(text):
            m = TOKEN.match(text, pos)
            if not m:
                raise ValueError("Invalid STEP token")
            pos = m.end()
            t = m[0]
            if not t.isspace() and not t.startswith("/*"):
                yield t if t.startswith("'") else t.upper()

    stream = tokens()

    def expect(value):
        if next(stream) != value:
            raise ValueError("Invalid STEP structure")

    def args(depth=0):
        if depth > 16:
            raise ValueError("IFC nesting limit")
        values = []
        t = next(stream)
        while t != ")":
            if t == "(":
                values.append(args(depth + 1))
                t = next(stream)
            else:
                value = t
                t = next(stream)
                if t == "(":  # typed property value
                    value = (value, args(depth + 1))
                    t = next(stream)
                values.append(value)
            if t == ")":
                break
            if t != ",":
                raise ValueError("Invalid IFC arguments")
            t = next(stream)
        return values

    expect("ISO-10303-21")
    expect(";")
    while next(stream) != "DATA":
        pass
    expect(";")
    rows = {}
    for key in stream:
        if key == "ENDSEC":
            expect(";")
            expect("END-ISO-10303-21")
            expect(";")
            return rows
        if not key.startswith("#") or key in rows or len(rows) >= 50000:
            raise ValueError("Invalid or excessive IFC records")
        expect("=")
        kind = next(stream)
        expect("(")
        rows[key] = kind, args()
        expect(";")
    raise ValueError("Incomplete STEP file")


class Floor:
    def __init__(self, rows):
        self.rows = rows
        self.budget = 200000
        self.operations = {}
        self.property_sets = {}
        self.space_links = {}
        for kind, a in rows.values():
            if kind == "IFCRELDEFINESBYPROPERTIES" and isinstance(a[5], str):
                for obj in a[4]:
                    self.property_sets.setdefault(obj, set()).add(a[5])
            if (
                kind
                in {
                    "IFCRELSPACEBOUNDARY",
                    "IFCRELSPACEBOUNDARY1STLEVEL",
                    "IFCRELSPACEBOUNDARY2NDLEVEL",
                }
                and a[7] == ".PHYSICAL."
                and rows.get(a[4], (None,))[0] == "IFCSPACE"
                and rows.get(a[5], (None,))[0] == "IFCDOOR"
            ):
                self.space_links.setdefault(a[5], set()).add(a[4])
        for kind, args in rows.values():
            if kind == "IFCRELDEFINESBYTYPE":
                target, data = rows[args[5]]
                if target in ("IFCDOORTYPE", "IFCDOORSTYLE"):
                    for door in args[4]:
                        if isinstance(data[5], list):
                            self.property_sets.setdefault(door, set()).update(data[5])
                        self.operations.setdefault(door, set()).add(
                            data[9 if target == "IFCDOORTYPE" else 8]
                        )
        units = [
            a for k, a in rows.values() if k == "IFCSIUNIT" and a[1] == ".LENGTHUNIT."
        ]
        if (
            len(units) != 1
            or units[0][3] != ".METRE."
            or any(
                k == "IFCCONVERSIONBASEDUNIT" and a[1] == ".LENGTHUNIT."
                for k, a in rows.values()
            )
        ):
            raise ValueError("Declare one SI length unit")
        self.unit, self.scale = {
            "$": ("m", 1),
            ".MILLI.": ("mm", 0.001),
            ".CENTI.": ("cm", 0.01),
        }[units[0][2]]
        if sum(k == "IFCBUILDINGSTOREY" for k, _ in rows.values()) > 1:
            raise ValueError("Export one storey at a time")

    def fire_exit(self, ref):
        values = set()
        for pset in sorted(self.property_sets.get(ref, ())):
            kind, args = self.rows[pset]
            if kind != "IFCPROPERTYSET" or args[2].upper() != "'PSET_DOORCOMMON'":
                continue
            for prop in args[4]:
                kind, args = self.rows[prop]
                if kind != "IFCPROPERTYSINGLEVALUE" or args[0].upper() != "'FIREEXIT'":
                    continue
                value = args[2]
                if value == ("IFCBOOLEAN", [".T."]):
                    values.add(True)
                elif value == ("IFCBOOLEAN", [".F."]):
                    values.add(False)
                else:
                    values.add(None)
        return values == {True}, len(values) > 1 or None in values

    def get(self, key, kind=None):
        self.budget -= 1
        if self.budget < 0:
            raise ValueError("IFC reference limit")
        name, a = self.rows[key]
        if kind and name != kind:
            raise ValueError(f"Expected {kind}")
        return a

    def point(self, key, kind="IFCCARTESIANPOINT"):
        xy = self.get(key, kind)[0]
        if len(xy) not in (2, 3) or (
            kind == "IFCDIRECTION" and len(xy) == 3 and float(xy[2]) != 0
        ):
            raise ValueError("Expected planar coordinates")
        return complex(float(xy[0]), float(xy[1]))

    def placement(self, key, frame=(0j, 1 + 0j), depth=0):
        """Origin and unit local X vector. Multiplication composes XY rotations."""
        if key == "$":
            return frame
        if depth > 32:
            raise ValueError("Cyclic or deep placement")
        a = self.get(key)
        name = self.rows[key][0]
        if name == "IFCLOCALPLACEMENT":
            return self.placement(
                a[1], self.placement(a[0], frame, depth + 1), depth + 1
            )
        if name == "IFCAXIS2PLACEMENT3D":
            if a[1] != "$":
                x, y, z = map(float, self.get(a[1], "IFCDIRECTION")[0])
                if x or y or not z > 0:
                    raise ValueError("Tilted placement")
        elif name != "IFCAXIS2PLACEMENT2D":
            raise ValueError("Unsupported placement")
        axis = 1 if a[-1] == "$" else self.point(a[-1], "IFCDIRECTION")
        origin, direction = frame
        return origin + direction * self.point(a[0]), direction * axis / abs(axis)

    def shape(self, ref, frame, kind):
        choices = []
        for rep in self.get(ref, "IFCPRODUCTDEFINITIONSHAPE")[2]:
            _, label, _, items = self.get(rep, "IFCSHAPEREPRESENTATION")
            for item in items:
                a = self.get(item)
                entity = self.rows[item][0]
                if entity in ("IFCEXTRUDEDAREASOLID", "IFCPOLYLINE"):
                    choices.append((label, entity, a))
                elif label.upper() == "'BODY'":
                    raise ValueError("Unsupported physical representation")
        # Prefer physical footprints over optional centre lines.
        bodies = [
            c for c in choices if c[0] == "'Body'" or c[1] == "IFCEXTRUDEDAREASOLID"
        ]
        ((label, entity, a),) = bodies or choices
        if entity == "IFCPOLYLINE":
            points = [self.point(p) for p in a[0]]
            polygon = kind not in ("wall", "exit_route") or (
                kind == "wall" and label != "'Axis'" and points[0] == points[-1]
            )
        else:
            frame = self.placement(a[1], frame)
            x, y, z = map(float, self.get(a[2], "IFCDIRECTION")[0])
            if x or y or not z:
                raise ValueError("Sloped extrusion")
            profile = self.get(a[0])
            shape = self.rows[a[0]][0]
            if shape == "IFCRECTANGLEPROFILEDEF":
                frame = self.placement(profile[2], frame)
                w, h = float(profile[3]) / 2, float(profile[4]) / 2
                if min(w, h) <= 0:
                    raise ValueError("Invalid rectangle")
                points = [
                    complex(i, j)
                    for i, j in [(-w, -h), (w, -h), (w, h), (-w, h), (-w, -h)]
                ]
            elif shape == "IFCARBITRARYCLOSEDPROFILEDEF":
                points = [self.point(p) for p in self.get(profile[2], "IFCPOLYLINE")[0]]
            else:
                raise ValueError("Unsupported profile")
            polygon = True
        return frame, points, polygon

    def layout(self):
        elements = []
        warnings = [
            "Single-floor screening only. Verify IFC fire-exit declarations, name-based routes, corridor spines and inferred door connections. Furniture is treated as movable unless labelled fixed or built-in."
        ]
        spaces = {}
        doors = []
        vertices = []

        def add(key, kind, shape, coords, **props):
            e = LayoutElement(
                id=key,
                type=kind,
                geometry={"kind": shape, "coordinates": coords},
                properties=props,
                source_ref={"format": "ifc", "handle": ref},
            )
            elements.append(e)
            return e

        for ref, (entity, a) in self.rows.items():
            kind = TYPES.get(entity)
            if not kind and entity != "IFCANNOTATION":
                continue
            name = a[2].strip("'") if a[2] != "$" else ""
            if entity == "IFCANNOTATION":
                if not re.match(r"exit[ _-]?route\b", name, re.IGNORECASE):
                    continue
                kind = "exit_route"
            if kind == "room" and re.search(
                r"\b(corridor|hallway)\b", name + " " + a[7], re.IGNORECASE
            ):
                kind = "corridor"
            key = "IFC-" + ref[1:]
            if a[5] == "$":
                raise ValueError("Missing placement")
            frame = self.placement(a[5])
            props = {"name": name}
            if kind == "door":
                width = float(a[9])
                operation = a[11] if len(a) > 11 else "$"
                declared = (self.operations.get(ref, set()) | {operation}) - {
                    "$",
                    ".NOTDEFINED.",
                }
                operation = next(iter(declared)) if len(declared) == 1 else None
                hand = {
                    ".SINGLE_SWING_LEFT.": ("start", "left"),
                    ".SINGLE_SWING_RIGHT.": ("end", "right"),
                }.get(operation)
                hinge, side = hand or (None, None)
                if declared and not hand:
                    props["ifc_door_operation_issue"] = (
                        "CONFLICTING" if len(declared) > 1 else "UNSUPPORTED"
                    )
                    warnings.append(
                        f"IFC door operation requires review: {name} ({key}), "
                        f"{', '.join(sorted(declared))}. No hinged-door preview."
                    )
                elif not hand:
                    warnings.append(
                        f"Unknown swing and hinge: {name} ({key}). Check door operation."
                    )
                    props["swing_direction"] = "UNKNOWN"
                props.update(width_m=width * self.scale, hinge=hinge, swing_side=side)
                points, polygon = [0, width], False
            else:
                frame, points, polygon = self.shape(a[6], frame, kind)
            coords = []
            for p in points:
                z = (frame[0] + p * frame[1]) * self.scale
                if not isfinite(z.real) or not isfinite(z.imag):
                    raise ValueError("Invalid coordinate")
                coords.append([z.real, z.imag])
            if (
                len(coords) > 8192
                or len(vertices) + len(coords) > 100000
                or len(elements) >= 10000
            ):
                raise ValueError("Excessive IFC geometry")
            vertices.extend(coords)
            if kind in ("room", "corridor"):
                space = spaces[key] = Polygon(coords)
                if not space.is_valid or space.is_empty:
                    raise ValueError("Invalid space")
                if kind == "corridor":
                    x, y, X, Y = space.bounds
                    if space.equals(space.envelope):
                        props["spine"] = (
                            [[x, (y + Y) / 2], [X, (y + Y) / 2]]
                            if X - x > Y - y
                            else [[(x + X) / 2, y], [(x + X) / 2, Y]]
                        )
                    else:
                        warnings.append(f"Review nonrectangular corridor spine: {key}")
            if kind == "furniture":
                props["movable"] = not bool(
                    re.search(r"\b(fixed|built-in)\b", name, re.IGNORECASE)
                )
            element = add(
                key,
                kind,
                "polygon" if polygon else "linestring",
                [coords] if polygon else coords,
                **props,
            )
            if kind == "door":
                leaf = LineString(coords)
                exit_id = None
                is_exit, bad_flag = self.fire_exit(ref)
                if is_exit:
                    exit_id = key + "-exit"
                elif bad_flag or re.search(r"\bexit\b", name, re.IGNORECASE):
                    warnings.append(
                        f"No confirmed IFC FireExit flag: {name} ({key}). "
                        "No exit marker created."
                    )
                doors.append((ref, element, leaf, exit_id))
        if not elements or len(spaces) * len(doors) > 100000:
            raise ValueError("Empty or excessive floor")
        for ref, door, leaf, exit_id in doors:
            declared = self.space_links.get(ref)
            if declared is not None:
                evidence = sorted("IFC-" + space[1:] for space in declared)
                links = [key for key in evidence if key in spaces]
                if links != evidence:
                    warnings.append(f"Unresolved IFC boundary reference: {door.id}")
                    continue
            else:
                center = leaf.centroid
                links = [
                    key
                    for key, space in spaces.items()
                    if space.boundary.distance(center) < 0.001
                ]
            # Preserve a declared two-space door; do not invent an external edge.
            if exit_id and len(links) == 1:
                ref = door.source_ref.handle
                add(exit_id, "exit", "point", list(leaf.centroid.coords[0]))
                links.append(exit_id)
            if len(links) == 2:
                door.properties.connects = tuple(links)
                if declared is None:
                    warnings.append(
                        f"Geometry-inferred door connections: {door.id}. Verify."
                    )
                if exit_id and exit_id not in links:
                    warnings.append(f"IFC FireExit marker not connected: {door.id}")
            else:
                warnings.append(f"Unresolved door connections: {door.id}")
                if exit_id:
                    warnings.append(f"IFC FireExit marker not connected: {door.id}")
        xs, ys = zip(*vertices, strict=True)
        return LayoutDocument(
            layout_version_id=str(uuid4()),
            version_label="B",
            units="m",
            source_units=self.unit,
            unit_resolution_status="DECLARED",
            transform={
                "scale_factor_to_m": self.scale,
                "origin_offset_m": (0, 0),
                "rotation_deg": 0,
                "is_mirrored": False,
            },
            bounds=(min(xs), min(ys), max(xs), max(ys)),
            elements=elements,
            warnings=warnings,
        )


def import_ifc(content: bytes) -> LayoutDocument:
    if len(content) > MAX_BYTES:
        raise ValueError("IFC exceeds 4 MiB")
    try:
        return Floor(records(content)).layout()
    except (
        GEOSException,
        AttributeError,
        IndexError,
        KeyError,
        TypeError,
        ValueError,
        ArithmeticError,
        StopIteration,
    ) as exc:
        raise ValueError(
            "Invalid or unsupported IFC. Export one SI floor with planar polylines or rectangular or closed profile extrusions and door widths."
        ) from exc
