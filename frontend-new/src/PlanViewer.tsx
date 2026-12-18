import { useState, useRef, useEffect } from "react";
import * as T from "three";
import { assets, build, initial, type View } from "./scene";
import type { LayoutDocument, RuleFinding } from "../contracts/schema";
import "./viewer.css";
import type { Overlay } from "./StudyPanel";
type Props = {
  studyMode?: boolean;
  roof?: boolean;
  overlayData?: Overlay;
  previousData?: Overlay;
  onPlace?: (p: [number, number]) => void;
  layout: LayoutDocument;
  findings: RuleFinding[];
  focus?: string;
  earlier?: LayoutDocument;
  baseline?: RuleFinding[];
  candidate?: boolean;
};
function Frame({
  layout,
  findings,
  focus = "",
  overlayData,
  onPlace,
  roof,
  view,
  bounds,
  ghost,
  title,
  change,
}: Props & {
  view: View;
  bounds: number[];
  ghost?: LayoutDocument;
  title: string;
  change: (v: Partial<View>) => void;
}) {
  const ref = useRef<HTMLDivElement>(null),
    drag = useRef<{ x: number; y: number; v: View } | null>(null);
  const [error, setError] = useState("");
  const [models, setModels] = useState<T.Group[]>();
  const renderer = useRef<T.WebGLRenderer | null>(null);
  useEffect(() => {
    const el = ref.current!;
    try {
      const r = new T.WebGLRenderer({ antialias: true, alpha: true });
      renderer.current = r;
      r.setPixelRatio(Math.min(devicePixelRatio, 2));
      el.prepend(r.domElement);
      assets()
        .then(setModels)
        .catch(() => setError("Model download failed. Reload to retry."));
      return () => {
        r.dispose();
        r.domElement.remove();
        renderer.current = null;
      };
    } catch {
      setError(
        "WebGL unavailable. Enable hardware acceleration to view this model.",
      );
    }
  }, []);
  const camera = useRef<T.OrthographicCamera | null>(null);
  const scene = useRef<ReturnType<typeof build> | null>(null);
  useEffect(() => {
    if (!models) return;
    const model = build(
      layout,
      findings,
      focus,
      view,
      models,
      ghost,
      overlayData,
      roof,
    );
    scene.current = model;
    return () => {
      model.dispose();
      scene.current = null;
    };
  }, [
    models,
    layout,
    findings,
    focus,
    view.solid,
    view.labels,
    view.height,
    view.thickness,
    ghost,
    overlayData,
    roof,
  ]);
  useEffect(() => {
    const el = ref.current!,
      r = renderer.current,
      model = scene.current;
    if (!r || !model) return;
    const draw = () => {
      const w = el.clientWidth,
        h = el.clientHeight;
      if (!w || !h) return;
      const [a, b, c, d] = bounds,
        mid = new T.Vector3(
          (a + c) / 2,
          roof ? view.height * 0.54 : view.solid ? view.height * 0.38 : 0.48,
          -(b + d) / 2,
        );
      const { az, elevation: e } = view;
      const cam = new T.OrthographicCamera(-1, 1, 1, -1, 0.01, 100000);
      cam.position
        .copy(mid)
        .addScaledVector(
          new T.Vector3(
            Math.sin(az) * Math.cos(e),
            Math.sin(e),
            Math.cos(az) * Math.cos(e),
          ),
          Math.max(c - a, d - b, 10) * 2,
        );
      cam.lookAt(mid);
      cam.updateMatrixWorld();
      const sw =
        Math.abs(Math.cos(az)) * (c - a) + Math.abs(Math.sin(az)) * (d - b);
      const sh =
        (Math.abs(Math.sin(az)) * (c - a) + Math.abs(Math.cos(az)) * (d - b)) *
          Math.sin(e) +
        Math.cos(e) * (roof ? view.height + 1 : view.solid ? view.height : 2);
      const k = (Math.max(sw / w, sh / h) * 1.14) / view.zoom;
      cam.left = (-0.5 - view.x) * w * k;
      cam.right = (0.5 - view.x) * w * k;
      cam.top = (0.5 + view.y) * h * k;
      cam.bottom = (-0.5 + view.y) * h * k;
      cam.updateProjectionMatrix();
      camera.current = cam;
      r.setSize(w, h, false);
      r.render(model.scene, cam);
      el.querySelectorAll(".sr-label").forEach((x) => x.remove());
      const used: number[][] = [];
      for (const { p, text, tone } of [...model.labels]
        .reverse()
        .slice(0, 60)) {
        const v = p.clone().project(cam),
          x = ((1 + v.x) * w) / 2,
          y = ((1 - v.y) * h) / 2;
        if (x < 0 || x > w || y < 0 || y > h) continue;
        const tag = document.createElement("span");
        tag.className = "sr-label " + tone;
        tag.textContent = text;
        el.appendChild(tag);
        const width = tag.offsetWidth;
        let yy = y;
        while (
          used.some(
            ([u, v, t]) =>
              Math.abs(u - x) < (width + t) / 2 + 4 && Math.abs(v - yy) < 21,
          )
        )
          yy += 22;
        if (yy > h - 10 || yy - y > 60) {
          tag.remove();
          continue;
        }
        tag.style.left = x + "px";
        tag.style.top = yy + "px";
        used.push([x, yy, width]);
      }
    };
    draw();
    const observer = new ResizeObserver(draw);
    observer.observe(el);
    return () => observer.disconnect();
  });
  return (
    <div
      ref={ref}
      className={"sr-frame" + (onPlace ? " can-place" : "")}
      aria-label={title}
      data-roof={!!roof}
      onPointerDown={(ev) => {
        ev.currentTarget.setPointerCapture(ev.pointerId);
        drag.current = { x: ev.clientX, y: ev.clientY, v: view };
      }}
      onPointerUp={(ev) => {
        const start = drag.current;
        drag.current = null;
        if (
          !start ||
          !camera.current ||
          !onPlace ||
          Math.hypot(ev.clientX - start.x, ev.clientY - start.y) > 5
        )
          return;
        const rect = ev.currentTarget.getBoundingClientRect(),
          ray = new T.Raycaster();
        ray.setFromCamera(
          new T.Vector2(
            (2 * (ev.clientX - rect.left)) / rect.width - 1,
            1 - (2 * (ev.clientY - rect.top)) / rect.height,
          ),
          camera.current,
        );
        const p = ray.ray.intersectPlane(
          new T.Plane(new T.Vector3(0, 1, 0), roof ? -view.height : 0),
          new T.Vector3(),
        );
        if (p) onPlace([+p.x.toFixed(2), -Number(p.z.toFixed(2))]);
      }}
      onPointerCancel={() => (drag.current = null)}
      onPointerMove={(ev) => {
        const start = drag.current;
        if (!start) return;
        const dx = ev.clientX - start.x,
          dy = ev.clientY - start.y;
        change(
          ev.shiftKey
            ? {
                x: start.v.x + dx / ev.currentTarget.clientWidth,
                y: start.v.y + dy / ev.currentTarget.clientHeight,
              }
            : {
                az: start.v.az - dx * 0.009,
                elevation: Math.min(
                  1.5707,
                  Math.max(0.14, start.v.elevation + dy * 0.008),
                ),
              },
        );
      }}
    >
      <b>{title}</b>
      {(error || !models) && <p>{error || "Loading 3D plan…"}</p>}
    </div>
  );
}
export default function PlanViewer({
  layout,
  findings,
  earlier,
  baseline,
  focus,
  candidate,
  overlayData,
  previousData,
  studyMode,
  roof,
  onPlace,
}: Props) {
  const [view, set] = useState(initial),
    [overlay, toggle] = useState(false);
  const [first, setFirst] = useState(initial);
  const [active, activate] = useState<"A" | "B">("B");
  const editingA = earlier && !overlay && active === "A";
  const selectedView = editingA ? first : view;
  const change = (v: Partial<View>) =>
    (editingA ? setFirst : set)((old) => ({ ...old, ...v }));
  const moveA = (v: Partial<View>) => {
    activate("A");
    setFirst((old) => ({ ...old, ...v }));
  };
  const moveB = (v: Partial<View>) => {
    activate("B");
    set((old) => ({ ...old, ...v }));
  };
  const bounds = layout.bounds.map((n, i) =>
    earlier ? (i < 2 ? Math.min : Math.max)(n, earlier.bounds[i]) : n,
  );
  const common = { bounds, focus, roof };
  const selected = findings.find((f) => f.finding_key === focus);
  return (
    <div className="sr-viewer">
      <div className="sr-tools">
        {earlier && !overlay && (
          <select
            className="camera-select"
            aria-label="Camera controls for"
            title="Choose which plan the toolbar moves"
            value={active}
            onChange={(e) => activate(e.target.value as "A" | "B")}
          >
            <option value="A">{candidate ? "Current" : "Plan A"}</option>
            <option value="B">{candidate ? "Candidate" : "Plan B"}</option>
          </select>
        )}
        <button
          title="Reset and fit the plan in the 3D view"
          onClick={() =>
            change({
              ...initial,
              height: selectedView.height,
              thickness: selectedView.thickness,
            })
          }
        >
          Fit 3D
        </button>
        <button
          title="Look straight down at the floor plan"
          onClick={() => change({ az: 0, elevation: 1.5707, x: 0, y: 0 })}
        >
          Top
        </button>
        <button
          aria-label="Zoom out"
          onClick={() =>
            change({ zoom: Math.max(0.35, selectedView.zoom / 1.3) })
          }
        >
          −
        </button>
        <button
          aria-label="Zoom in"
          onClick={() => change({ zoom: Math.min(8, selectedView.zoom * 1.3) })}
        >
          +
        </button>
        {earlier && (
          <button
            title={
              overlay
                ? "Show the two plans side by side"
                : "Draw both plan versions over one another"
            }
            onClick={() => toggle(!overlay)}
          >
            {overlay ? "Split" : "Overlay"}
          </button>
        )}
        {!roof && (
          <button
            title={
              selectedView.solid
                ? "Lower the displayed walls to see the rooms"
                : "Show walls at their displayed height"
            }
            onClick={() => change({ solid: !selectedView.solid })}
          >
            {selectedView.solid ? "Cutaway" : "Full walls"}
          </button>
        )}
        <button
          aria-pressed={selectedView.labels}
          onClick={() => change({ labels: !selectedView.labels })}
        >
          Labels
        </button>
        <details>
          <summary>Display dimensions</summary>
          <div>
            <label>
              {roof ? "Roof height" : "Wall height"}{" "}
              {selectedView.height.toFixed(1)} m
              <input
                type="range"
                min=".5"
                max="8"
                step=".1"
                value={selectedView.height}
                onChange={(e) =>
                  change({ height: +e.target.value, solid: true })
                }
              />
            </label>
            {!roof && (
              <label>
                Illustrative thickness {selectedView.thickness.toFixed(2)} m
                <input
                  type="range"
                  min=".04"
                  max=".6"
                  step=".01"
                  value={selectedView.thickness}
                  onChange={(e) => change({ thickness: +e.target.value })}
                />
              </label>
            )}
            <p>
              Display only. Where no walls are supplied, partitions follow room
              and corridor boundaries. Edit actual wall widths under Plan
              details.
            </p>
          </div>
        </details>
      </div>
      {earlier && !overlay && (
        <Frame
          {...common}
          view={first}
          change={moveA}
          overlayData={previousData}
          layout={earlier}
          findings={baseline ?? []}
          title={candidate ? "Current" : "A · Earlier"}
        />
      )}
      <Frame
        {...common}
        view={view}
        change={moveB}
        overlayData={overlayData}
        onPlace={onPlace}
        layout={layout}
        findings={findings}
        ghost={overlay ? earlier : undefined}
        title={
          candidate
            ? "Candidate"
            : earlier
              ? "B · Current"
              : "Plan " + layout.version_label
        }
      />
      <div className="sr-key">
        {!studyMode && (
          <>
            <span style={{ color: "#ff7875" }}>● Flagged</span>
            <span style={{ color: "#ffbd65" }}>◆ Needs input</span>
            <span style={{ color: "#73dcca" }}>Marked route</span>
          </>
        )}
        {overlay && earlier && <span>Blue · earlier</span>}
        <span>Drag a plan to rotate it · Shift + drag to pan</span>
      </div>
      {selected && <div className="sr-key">{selected.explanation}</div>}
    </div>
  );
}
