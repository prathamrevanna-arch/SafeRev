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
    ["wall", "opening", "storage", "equipment"].map((name) =>
      loader.loadAsync("/models/" + name + ".glb").then((g) => g.scene),
    ),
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
) {
  const scene = new T.Scene(),
    labels: { p: T.Vector3; text: string; tone: string }[] = [];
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
    const color = focus === e.id ? "#428aff" : selectedColor;
    if (g.kind === "polygon") {
      const ring = g.coordinates[0],
        bounds = new T.Box3().setFromPoints(ring.map((p) => vec(p))),
        center = bounds.getCenter(new T.Vector3());
      if (t === "room" || t === "corridor") {
        polygon(g.coordinates, -0.2, 0.2, t === "room" ? "#d6c9ac" : "#9eb8c4");
        if (!hasWalls)
          for (const r of g.coordinates)
            segments(r, (p, q) => partition(p, q, view.thickness, true));
        if (view.labels)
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
        if (rectangular)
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
    if (t === "exit" && g.kind !== "polygon")
      labels.push({
        p: vec(g.kind === "point" ? g.coordinates : g.coordinates[0], 0.75),
        text: "EXIT",
        tone: "exit",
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
  if (ghost)
    for (const e of ghost.elements) {
      const now = plan.elements.find((item) => item.id === e.id);
      if (JSON.stringify(now?.geometry) !== JSON.stringify(e.geometry))
        outline(e.geometry, 0.19, "#1671ff", 0.08);
    }
  for (const f of shown) {
    const color = f.status === "INDETERMINATE" ? amber : selectedColor;
    for (const ev of f.evidence_geometry)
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
  return {
    scene,
    labels,
    dispose() {
      resources.forEach((r) => r.dispose());
    },
  };
}
