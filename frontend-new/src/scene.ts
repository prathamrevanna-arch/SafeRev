import symbols from "./routeSymbols.json";
import * as T from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import type {
  LayoutDocument,
  Point2D,
  RuleFinding,
  GeometrySpec,
} from "../contracts/schema";

const loader = new GLTFLoader();
let library: Promise<T.Group[]> | undefined;
export const assets = () =>
  (library ??= Promise.all(
    [
      "wall.glb",
      "opening.glb",
      "storage.glb",
      "equipment.glb",
      "extinguisher.gltf",
      "sprinkler.gltf",
    ].map((name) => loader.loadAsync("/models/" + name).then((g) => g.scene)),
  ));
export type View = {
  az: number;
  elevation: number;
  zoom: number;
  x: number;
  y: number;
  height: number;
  thickness: number;
  solid: boolean;
  labels: boolean;
};
export const initial: View = {
  az: 0.21,
  elevation: 0.74,
  zoom: 1,
  x: 0,
  y: 0,
  height: 2.8,
  thickness: 0.15,
  solid: false,
  labels: true,
};
const vec = ([x, y]: Point2D, h = 0) => new T.Vector3(x, h, -y);
const dist = (a: Point2D, b: Point2D) => Math.hypot(b[0] - a[0], b[1] - a[1]);
const segments = (points: Point2D[], fn: (a: Point2D, b: Point2D) => void) =>
  points.slice(1).forEach((p, i) => fn(points[i], p));
const path = (ring: Point2D[]) => ring.map(([x, y]) => new T.Vector2(x, y));
export function build(
  plan: LayoutDocument,
  issues: RuleFinding[],
  focus: string,
  view: View,
  models: T.Group[],
  ghost?: LayoutDocument,
  study?: import("./StudyPanel").Overlay,
  roof = false,
) {
  const scene = new T.Scene(),
    labels: { p: T.Vector3; text: string; tone: string }[] = [];
  const scenario = study?.scenario;
  const sun = new T.DirectionalLight(0xfff6e8, 2.1);
  sun.position.set(5, 10, 4);
  scene.add(sun, new T.HemisphereLight(0xe3f4ff, 0xa5b6c0, 1.9));
  const resources = new Set<T.BufferGeometry | T.Material>();
  function mesh(g: T.BufferGeometry, color: string, opacity = 1) {
    const mat = new T.MeshStandardMaterial({
      color,
      side: T.DoubleSide,
      transparent: opacity < 1,
      opacity,
      depthWrite: opacity === 1,
      roughness: 0.85,
    });
    resources.add(g);
    resources.add(mat);
    const m = new T.Mesh(g, mat);
    scene.add(m);
    return m;
  }
  function model(
    index: number,
    p: T.Vector3,
    x: number,
    h: number,
    z: number,
    angle: number,
  ) {
    const m = models[index].clone();
    m.position.copy(p);
    m.scale.set(x, h, z);
    m.rotation.y = angle;
    scene.add(m);
  }
  function bar(a: Point2D, b: Point2D, y: number, w: number, c: string) {
    const m = mesh(new T.BoxGeometry(dist(a, b) + 0.01, w, w), c);
    m.position.copy(vec(a, y).lerp(vec(b, y), 0.5));
    m.rotation.y = Math.atan2(b[1] - a[1], b[0] - a[0]);
  }
  function outline(g: GeometrySpec, y: number, c: string, w = 0.045) {
    if (g.kind === "point") {
      mesh(new T.SphereGeometry(w * 2), c).position.copy(vec(g.coordinates, y));
      return;
    }
    for (const ring of g.kind === "polygon" ? g.coordinates : [g.coordinates])
      segments(ring, (a, b) => bar(a, b, y, w, c));
  }
  function polygon(
    rings: Point2D[][],
    base: number,
    height: number,
    c: string,
    opacity = 1,
  ) {
    const shape = new T.Shape(path(rings[0]));
    shape.holes = rings.slice(1).map((r) => new T.Path(path(r)));
    const m = mesh(
      new T.ExtrudeGeometry(shape, { depth: height, bevelEnabled: false }),
      c,
      opacity,
    );
    m.rotation.x = -Math.PI / 2;
    m.position.y = base;
  }
  const [a, b, c, d] = plan.bounds;
  const n = Math.ceil(Math.max(c - a, d - b, 8) * 1.5);
  const grid = new T.GridHelper(n, Math.min(n, 120), 0x3b484e, 0x273138);
  grid.position.set((a + c) / 2, -0.24, -(b + d) / 2);
  scene.add(grid);
  resources.add(grid.geometry);
  resources.add(grid.material);
  const wallHeight = view.solid ? view.height : Math.min(0.38, view.height);
  const hasWalls = plan.elements.some((e) => e.type === "wall");
  const doors = plan.elements.filter((e) => e.type === "door");
  const active = issues.find((f) => f.finding_key === focus);
  const shown = active
    ? [active]
    : issues.filter((f) => ["FAIL", "INDETERMINATE"].includes(f.status));
  const red = "#f52d36",
    amber = "#f69815";
  const hot = new Set(shown.flatMap((f) => f.affected_elements));
  const selectedColor =
    active?.status === "PASS"
      ? "#049b76"
      : active?.status === "INDETERMINATE"
        ? amber
        : red;
  // Split illustrative partitions around openings so doors stay visible.
  function partition(p: Point2D, q: Point2D, width: number, inferred: boolean) {
    const length = dist(p, q);
    if (length < 0.001) return;
    const angle = Math.atan2(q[1] - p[1], q[0] - p[0]);
    let spans = [[0, length]];
    if (inferred)
      for (const door of doors) {
        const g = door.geometry;
        if (g.kind !== "linestring") continue;
        const pts = g.coordinates.map((x) => [
          (x[0] - p[0]) * Math.cos(angle) + (x[1] - p[1]) * Math.sin(angle),
          (x[1] - p[1]) * Math.cos(angle) - (x[0] - p[0]) * Math.sin(angle),
        ]);
        if (pts.some((x) => Math.abs(x[1]) > 0.04)) continue;
        const lo = Math.min(...pts.map((x) => x[0])),
          hi = Math.max(...pts.map((x) => x[0]));
        spans = spans
          .flatMap(([l, r]) => [
            [l, Math.min(r, lo)],
            [Math.max(l, hi), r],
          ])
          .filter(([l, r]) => r - l > 0.01);
      }
    for (const [l, r] of spans)
      model(
        0,
        vec(p).lerp(vec(q), (l + r) / 2 / length),
        r - l,
        wallHeight,
        width,
        angle,
      );
  }
  for (const e of plan.elements) {
    const g = e.geometry,
      t = e.type,
      marked = hot.has(e.id) || focus === e.id;
    if (roof && (t === "door" || t === "wall")) continue;
    const color = focus === e.id ? "#428aff" : selectedColor;
    if (g.kind === "polygon") {
      const ring = g.coordinates[0],
        bounds = new T.Box3().setFromPoints(ring.map((p) => vec(p))),
        center = bounds.getCenter(new T.Vector3());
      if (t === "room" || t === "corridor") {
        polygon(g.coordinates, -0.2, 0.2, t === "room" ? "#d6c9ac" : "#9eb8c4");
        if (roof) {
          polygon(g.coordinates, view.height, 0.045, "#93ddef", 0.24);
          for (const r of g.coordinates)
            segments(r, (p, q) =>
              bar(p, q, view.height + 0.025, 0.035, "#94ccdc"),
            );
        }
        if (!roof && !hasWalls)
          for (const r of g.coordinates)
            segments(r, (p, q) => partition(p, q, view.thickness, true));
        if (
          view.labels &&
          !(
            scenario?.mode === "block" &&
            scenario.center &&
            dist(scenario.center, [center.x, -center.z]) < 1.2
          )
        )
          labels.push({
            p: center,
            text: String(e.properties.name || e.id),
            tone: "room",
          });
      } else if (t === "exit_route")
        polygon(g.coordinates, 0.012, 0.01, "#0db995", 0.53);
      else if (t === "wall") polygon(g.coordinates, 0, wallHeight, "#dde9ef");
      else {
        const h = Math.max(
          0.05,
          Math.min(8, Number(e.properties.height_m) || 1.15),
        );
        const [p, q, r, s] = ring;
        const rectangular =
          ring.length === 5 &&
          g.coordinates.length === 1 &&
          Math.abs(
            (q[0] - p[0]) * (r[0] - q[0]) + (q[1] - p[1]) * (r[1] - q[1]),
          ) < 1e-6 &&
          Math.abs(dist(p, q) - dist(r, s)) < 1e-6 &&
          Math.abs(dist(q, r) - dist(s, p)) < 1e-6;
        const face = e.properties.front_face;
        const aligned =
          Math.abs(p[0] - q[0]) < 1e-6 || Math.abs(p[1] - q[1]) < 1e-6;
        if (rectangular && face && aligned) {
          const size = bounds.getSize(new T.Vector3()),
            side = face === "E" || face === "W";
          model(
            t === "equipment" ? 3 : 2,
            center,
            side ? size.z : size.x,
            h,
            side ? size.x : size.z,
            ("SENW".indexOf(face) * Math.PI) / 2,
          );
        } else if (rectangular)
          model(
            t === "equipment" ? 3 : 2,
            center,
            dist(p, q),
            h,
            dist(q, r),
            Math.atan2(q[1] - p[1], q[0] - p[0]),
          );
        else polygon(g.coordinates, 0, h, "#b28255");
        if (marked) {
          polygon(g.coordinates, 0.01, h + 0.035, color, 0.43);
          outline(g, h + 0.06, color, 0.07);
        }
        if (view.labels)
          labels.push({
            p: center.clone().setY(h + 0.15),
            text: e.id,
            tone: marked ? "fault" : "object",
          });
      }
    } else if (t === "wall" && g.kind === "linestring")
      segments(g.coordinates, (p, q) =>
        partition(p, q, e.properties.thickness_m ?? 0.15, false),
      );
    else if (t === "door" && g.kind === "linestring")
      segments(g.coordinates, (p, q) =>
        model(
          1,
          vec(p).lerp(vec(q), 0.5),
          dist(p, q),
          view.solid ? Math.min(2.1, view.height) : 0.45,
          1,
          Math.atan2(q[1] - p[1], q[0] - p[0]),
        ),
      );
    else outline(g, 0.08, "#14c7a2", 0.11);
    if (
      t === "door" &&
      g.kind === "linestring" &&
      scenario?.mode !== "doors" &&
      e.properties.hinge &&
      e.properties.swing_side
    ) {
      const endpoints = [
        g.coordinates[0],
        g.coordinates[g.coordinates.length - 1],
      ];
      if (e.properties.hinge === "end") endpoints.reverse();
      const [p, q] = endpoints,
        r = dist(p, q),
        angle = Math.atan2(q[1] - p[1], q[0] - p[0]);
      const arc = Array.from({ length: 33 }, (_, i): Point2D => {
        const a =
          angle +
          ((e.properties.swing_side === "left" ? 1 : -1) * i * Math.PI) / 64;
        return [p[0] + r * Math.cos(a), p[1] + r * Math.sin(a)];
      });
      segments([...arc, p], (u, v) => bar(u, v, 0.115, 0.035, "#30bdef"));
    }
    if (
      t === "exit" &&
      g.kind !== "polygon" &&
      study?.heat.destination !== e.id
    )
      labels.push({
        p: vec(g.kind === "point" ? g.coordinates : g.coordinates[0], 0.75),
        text:
          scenario?.mode === "block" && scenario.closed === e.id
            ? "Closed"
            : scenario
              ? e.id
              : "Marked exit",
        tone:
          scenario?.mode === "block" && scenario.closed === e.id
            ? "fault"
            : "exit",
      });
    if (marked)
      outline(
        g,
        t === "wall" || t === "room" || t === "corridor"
          ? wallHeight + 0.045
          : 0.095,
        color,
        0.06,
      );
  }
  if (ghost && !roof)
    for (const e of ghost.elements) {
      const now = plan.elements.find((item) => item.id === e.id);
      if (JSON.stringify(now?.geometry) !== JSON.stringify(e.geometry))
        outline(e.geometry, 0.19, "#1671ff", 0.08);
    }
  for (const f of shown) {
    const color = f.status === "INDETERMINATE" ? amber : selectedColor;
    for (const ev of f.evidence_geometry.filter(
      (ev) => ev.role !== "walking_path" || active,
    ))
      outline(ev.geometry, 0.135, color, 0.065);
    if (f.pinch_point) {
      const top = (view.solid ? view.height : 1.3) + 0.42;
      const pin = mesh(new T.CylinderGeometry(0.034, 0.034, top), color);
      pin.position.copy(vec(f.pinch_point, top / 2));
      mesh(new T.SphereGeometry(0.105), color).position.copy(
        vec(f.pinch_point, top),
      );
      labels.push({
        p: vec(f.pinch_point, top + 0.2),
        text:
          f.measured_value == null
            ? f.rule_id
            : f.measured_value.toFixed(2) + " " + f.unit,
        tone:
          f.status === "PASS"
            ? "exit"
            : f.status === "INDETERMINATE"
              ? "unknown"
              : "fault",
      });
    }
  }
  if (study) {
    const { heat, layer, step } = study;
    const tile = new T.BoxGeometry(step * 0.95, 0.028, step * 0.95),
      mat = new T.MeshStandardMaterial({ transparent: true, opacity: 0.8 });
    resources.add(tile);
    resources.add(mat);
    const cells = scenario?.cells ?? heat.cells;
    const palette: Record<string, string> = {
      prior: "#65717b",
      zone: "#ff8328",
      open: "#00a782",
      lost: "#ee2332",
      linked: "#368ada",
      blind: "#dc3954",
    };
    const tiles = new T.InstancedMesh(tile, mat, cells.length);
    cells.forEach(([x, y, value], index) => {
      tiles.setMatrixAt(index, new T.Matrix4().makeTranslation(x, 0.055, -y));
      tiles.setColorAt(
        index,
        new T.Color(
          typeof value === "string"
            ? palette[value]
            : study.lost?.has(x + "," + y)
              ? "#ff2089"
              : value == null
                ? "#863ad1"
                : value > heat.limit
                  ? "#ee2332"
                  : value > heat.limit * 0.8
                    ? "#db7927"
                    : "#009673",
        ),
      );
    });
    if (layer === "travel" || heat.points?.length || study.lost?.size)
      scene.add(tiles);
    const line = heat.route ?? [];
    let since = 0;
    segments(line, (p, q) => {
      const length = dist(p, q);
      if (length < 1e-6) return;
      bar(p, q, 0.16, 0.075, "#ffe478");
      since += length;
      if (since < 0.8) return;
      since = 0;
      const arrow = mesh(new T.ConeGeometry(0.127, 0.31, 8), "#ffe478");
      arrow.position.copy(vec(p, 0.19).lerp(vec(q, 0.19), 0.5));
      arrow.quaternion.setFromUnitVectors(
        new T.Vector3(0, 1, 0),
        vec(q).sub(vec(p)).normalize(),
      );
    });
    for (const [i, p] of study.hints.entries()) {
      const head = layer === "sprinkler",
        y = head ? view.height : 0.59;
      model(head ? 5 : 4, vec(p, y), 1, 1, 1, 0);
      const ring = mesh(new T.TorusGeometry(0.22, 0.04, 8, 24), "#ffc43d");
      ring.rotation.x = Math.PI / 2;
      ring.position.copy(vec(p, head ? y + 0.09 : 0.15));
      if (head)
        mesh(
          new T.CylinderGeometry(0.012, 0.012, y - 0.12),
          "#ffd564",
          0.65,
        ).position.copy(vec(p, y / 2));
      if (view.labels)
        labels.push({
          p: vec(p, head ? y + 0.29 : 1.55),
          text: "+" + (i + 1),
          tone: "proposed",
        });
    }
  }
  // Blender-authored symbols are instanced at the coordinates used in the analysis.
  function symbol(
    kind: keyof typeof symbols,
    p: Point2D,
    h: number,
    angle = 0,
    x = 1,
    y = 1,
    z = 1,
  ) {
    for (const part of symbols[kind]) {
      const geom = new T.BufferGeometry();
      geom.setAttribute(
        "position",
        new T.Float32BufferAttribute(part.vertices, 3),
      );
      geom.setIndex(part.faces);
      geom.computeVertexNormals();
      const obj = mesh(geom, part.color);
      obj.rotation.y = angle;
      obj.position.copy(vec(p, h));
      obj.scale.set(x, y, z);
      if (kind === "fire" || kind === "sign") {
        obj.material.emissive.set(part.color);
        obj.material.emissiveIntensity = 0.32;
      }
    }
  }
  const direction = (p: Point2D, q: Point2D) =>
    Math.atan2(q[1] - p[1], q[0] - p[0]);
  if (scenario?.mode === "block" && scenario.center) {
    const { center, radius } = scenario;
    mesh(
      new T.CylinderGeometry(radius, radius, 0.09, 64),
      "#ff5621",
      0.52,
    ).position.copy(vec(center, 0.12));
    const rim = mesh(new T.TorusGeometry(radius, 0.04, 8, 64), "#ff4318");
    rim.rotation.x = Math.PI / 2;
    rim.position.copy(vec(center, 0.18));
    symbol("fire", center, 0.18);
    if (view.labels)
      labels.push({ p: vec(center, 1.32), text: "Blocked", tone: "fault" });
  }
  if (scenario?.mode === "signs" && study?.showSigns) {
    const y = Math.min(2.3, view.height - 0.2);
    scenario.signs.forEach((s, i) => {
      const angle = direction(s.point, s.to);
      symbol("sign", s.point, y, angle, 1.25, 1, 1.25);
      mesh(new T.CylinderGeometry(0.015, 0.015, y), "#32443e").position.copy(
        vec(s.point, y / 2),
      );
      const ring = mesh(new T.TorusGeometry(0.14, 0.025, 8, 20), "#ffce5f");
      ring.rotation.x = Math.PI / 2;
      ring.position.copy(vec(s.point, 0.15));
      for (let n = 0; n < dist(s.point, s.to); n += 0.35) {
        const point = (d: number): Point2D => [
          s.point[0] + Math.cos(angle) * d,
          s.point[1] + Math.sin(angle) * d,
        ];
        bar(
          point(n),
          point(Math.min(n + 0.18, dist(s.point, s.to))),
          0.14,
          0.03,
          "#ffcd5b",
        );
      }
      if (view.labels)
        labels.push({
          p: vec(s.point, y + 0.46),
          text: "Sign " + (i + 1),
          tone: "proposed",
        });
    });
  }
  if (scenario?.mode === "doors") {
    const focusId =
      scenario.doors.find((d) => d.id === study?.door)?.id ??
      scenario.doors[0]?.id;
    for (const d of scenario.doors) {
      const active = focusId === d.id;
      const coords = plan.elements.find((e) => e.id === d.id)?.geometry;
      if (active && coords?.kind === "linestring" && view.labels)
        [coords.coordinates[0], coords.coordinates.at(-1)!].forEach((pt, i) =>
          labels.unshift({
            p: vec(pt, 0.82),
            text: "End " + String(i + 1),
            tone: "proposed",
          }),
        );
      const p = d.hinge,
        q = d.arc.at(-1);
      if (!p || !q) continue;
      const flagged = d.hits.length + d.pinches.length + d.notes.length > 0;
      const c = flagged ? "#f43832" : "#399bfe";
      polygon([[p, ...d.arc, p]], 0.08, 0.025, c, active ? 0.74 : 0.44);
      segments(d.arc, (u, v) => bar(u, v, 0.13, 0.037, c));
      symbol(
        "leaf",
        p,
        0.12,
        direction(p, q),
        dist(p, q),
        view.solid ? Math.min(2.05, view.height) : 0.69,
        1,
      );
      bar(p, q, 0.14, 0.07, active ? "#ffdc66" : c);
      if (view.labels)
        for (const w of d.pinches)
          labels.push({
            p: vec(w.point, 1.66),
            text: w.remaining.toFixed(2) + " m left",
            tone: "fault",
          });
    }
  }
  for (const [i, p] of (plan.study?.extinguishers ?? []).entries()) {
    model(4, vec(p, 0.59), 1, 1, 1, 0);
    if (
      view.labels &&
      (!study || study.layer === "ext" || scenario?.mode === "doors") &&
      study?.heat.destination !== "EXT " + (i + 1)
    )
      labels.push({ p: vec(p, 1.46), text: "EXT " + (i + 1), tone: "object" });
  }
  for (const [i, p] of (plan.study?.heads ?? []).entries()) {
    if (study && study.layer !== "sprinkler") continue;
    model(5, vec(p, view.height), 1, 1, 1, 0);
    mesh(
      new T.CylinderGeometry(0.016, 0.016, view.height - 0.1),
      "#78bada",
      0.46,
    ).position.copy(vec(p, view.height / 2));
    if (view.labels)
      labels.push({
        p: vec(p, view.height + 0.2),
        text: "H " + (i + 1),
        tone: "object",
      });
  }
  if (study?.heat.origin) {
    const { origin, route, destination } = study.heat;
    const col = destination ? "#ffe478" : "#ff4066";
    const pin = mesh(new T.TorusGeometry(0.17, 0.05, 8, 24), col);
    pin.rotation.x = Math.PI / 2;
    pin.position.copy(vec(origin, 0.15));
    mesh(new T.CylinderGeometry(0.04, 0.04, 0.54), col).position.copy(
      vec(origin, 0.4),
    );
    mesh(new T.SphereGeometry(0.095), col).position.copy(vec(origin, 0.68));
    if (route?.length && destination) {
      const end = route[route.length - 1];
      const ring = mesh(new T.TorusGeometry(0.21, 0.047, 8, 24), "#a4fff0");
      ring.rotation.x = Math.PI / 2;
      ring.position.copy(vec(end, 0.15));
      labels.push({
        p: vec(end, study.layer === "ext" ? 1.48 : 0.95),
        text: "End · " + destination,
        tone: "exit",
      });
    }
    labels.push({
      p: vec(origin, 0.97),
      text: destination ? "Start" : "Start · No route",
      tone: destination ? "start" : "fault",
    });
  }
  return {
    scene,
    labels,
    dispose() {
      scene.traverse((o) => {
        if (o instanceof T.InstancedMesh) o.dispose();
      });
      resources.forEach((r) => r.dispose());
    },
  };
}
