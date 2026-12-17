import "./study.css";
import { useState, lazy, Suspense, useEffect, useMemo, useRef } from "react";
import type { Study, LayoutDocument, Point2D } from "../contracts/schema";
import { api } from "./api";
const Viewer = lazy(() => import("./PlanViewer"));
type Layer = "travel" | "ext" | "sprinkler";
type Heat = {
  origin?: Point2D | null;
  space?: string | null;
  destination?: string | null;
  distance?: number | null;
  cells: [number, number, number | null][];
  limit: number;
  route?: Point2D[];
  maximum?: number;
  missing?: number;
  outside: number;
  points?: Point2D[];
  conflicts?: string[];
  minimum?: number;
  rating?: number;
};
export type MapData = {
  invalid_start: boolean;
  step: number;
  travel: Heat;
  ext?: Heat;
  sprinkler?: Heat;
  dead: Point2D[] | null;
  missing_spaces: string[];
  hints: { kind: "heads" | "extinguishers"; point: Point2D }[];
};
export type Overlay = {
  heat: Heat;
  step: number;
  layer: Layer;
  hints: Point2D[];
  lost?: Set<string>;
  dead?: Point2D[] | null;
};
const initial: Study = {
  preset: "custom",
  distance: 15,
  travel: 30,
  dead: 6,
  area: 12,
  minimum: 1.8,
  span: 4,
  wall_limit: 2,
  radius: 2,
  offset: 0.1,
  exclude: [],
  heads: null,
  extinguishers: null,
};
const names = {
  travel: "Exit routes",
  ext: "Extinguisher reach",
  sprinkler: "Ceiling gaps",
};
const intro = {
  travel:
    "How far would someone walk to the nearest reachable exit? The yellow arrows follow the shortest available walk around obstacles.",
  ext: "Can someone walk to an extinguisher? The route ends at the closest reachable unit, following doors and clear passages.",
  sprinkler:
    "Which ceiling areas are outside the modeled spray coverage? The colored tiles project ceiling coverage onto the floor. There is no walking route here.",
};
const example = "/?demo=routes";
export function ExampleLink() {
  return (
    <a className="study-example" href={example} target="_blank" rel="noopener">
      Try the interactive 3D example ↗
    </a>
  );
}
type Props = {
  plan: LayoutDocument;
  earlier?: LayoutDocument;
  onSave?: (d: LayoutDocument) => void;
  busy?: boolean;
  demo?: boolean;
};
function room(doc: LayoutDocument, id?: string | null) {
  return doc.elements.find((e) => e.id === id)?.properties.name || id || "";
}
export default function StudyPanel(props: Props) {
  const [open, toggle] = useState(false);
  if (props.demo)
    return (
      <section className="study">
        <Study {...props} open />
      </section>
    );
  return (
    <details
      className="sr-settings study"
      onToggle={(e) => toggle(e.currentTarget.open)}
    >
      <summary>3D study · Exit routes and fire equipment</summary>
      <Study {...props} open={open} />
    </details>
  );
}
function Study({
  plan,
  earlier,
  onSave,
  busy,
  demo,
  open,
}: Props & { open: boolean }) {
  const [s, set] = useState<Study>({ ...initial, ...plan.study });
  const [layer, choose] = useState<Layer>("travel");
  const [mirror, copy] = useState(false);
  const [restored, restore] = useState(false);
  const [origin, pick] = useState<Point2D | null>(demo ? [0.5, 3.5] : null);
  const [placing, place] = useState(false);
  const [retry, reload] = useState(0);
  const [maps, show] = useState<MapData[]>([]);
  const [loading, wait] = useState(true);
  const [error, warn] = useState(""),
    [priorError, warnA] = useState("");
  const [notice, tell] = useState("");
  const [history, remember] = useState<Study[]>([]);
  const cache = useRef<{ key: string; data: MapData } | null>(null);
  const [draft, baseline] = useMemo(() => {
    const cabinet = earlier?.elements.find((e) => e.id === "FURN-012");
    const current = {
      ...plan,
      study: s,
      elements:
        demo && restored && cabinet
          ? plan.elements.map((e) => (e.id === cabinet.id ? cabinet : e))
          : plan.elements,
    };
    const prev = earlier
      ? {
          ...earlier,
          study: {
            ...s,
            heads: mirror ? s.heads : (earlier.study?.heads ?? null),
            extinguishers: mirror
              ? s.extinguishers
              : (earlier.study?.extinguishers ?? null),
          },
        }
      : undefined;
    return [current, prev] as const;
  }, [plan, earlier, restored, demo, s, mirror]);
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController(),
      signal = controller.signal;
    wait(true);
    warn("");
    warnA("");
    show([]);
    const timer = window.setTimeout(async () => {
      try {
        const id = JSON.stringify([baseline, origin]);
        const [b, a] = await Promise.all([
          api.study(draft, origin, signal),
          baseline
            ? cache.current?.key === id
              ? cache.current.data
              : api
                  .study(baseline, origin, signal)
                  .then((data) => {
                    if (!signal.aborted) cache.current = { key: id, data };
                    return data;
                  })
                  .catch((e) => {
                    if (!signal.aborted) warnA(String(e));
                    return null;
                  })
            : null,
        ]);
        if (!signal.aborted) show(a ? [b, a] : [b]);
      } catch (e) {
        if (!signal.aborted) warn(String(e));
      } finally {
        if (!signal.aborted) wait(false);
      }
    }, 240);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [draft, baseline, origin, open, retry]);
  const key = layer === "sprinkler" ? "heads" : "extinguishers";
  const walking = layer !== "sprinkler",
    equipment = layer !== "travel";
  const kind = key === "heads" ? "sprinkler" : "extinguisher";
  const inventory = s[key] ?? null;
  const unknown = equipment && inventory === null;
  const current = maps[0],
    prior = maps[1],
    now = current?.[layer],
    then = prior?.[layer];
  const good = new Set(
    then?.cells
      .filter((c) => c[2] != null && c[2] <= then.limit)
      .map((c) => c[0] + "," + c[1]),
  );
  const lost = new Set(
    now?.cells
      .filter(
        (c) =>
          (c[2] === null || c[2] > now.limit) && good.has(c[0] + "," + c[1]),
      )
      .map((c) => c[0] + "," + c[1]),
  );
  const hints = current?.hints.filter((h) => equipment && key === h.kind) ?? [];
  function edit(p: Partial<Study>) {
    remember((old) => [...old.slice(-19), s]);
    set({ ...s, ...p });
    place(false);
    tell("");
  }
  function add(point: Point2D) {
    const list = inventory ?? [];
    if (list.some((p) => Math.hypot(p[0] - point[0], p[1] - point[1]) < 0.01)) {
      tell("There is already a marker here. Pick another point.");
      return;
    }
    edit({ [key]: [...list, point] });
    tell(
      (key === "heads" ? "Sprinkler" : "Extinguisher") +
        " added to the draft. Check the updated coverage.",
    );
  }
  function select(k: Layer) {
    choose(k);
    place(false);
    tell("");
  }
  function overlay(m?: MapData): Overlay | undefined {
    if (!m || !m[layer]) return;
    return {
      heat: m[layer],
      step: m.step,
      layer,
      lost: m === current ? lost : undefined,
      hints: m === current ? hints.map((h) => h.point) : [],
    };
  }
  function routeText(m: MapData, doc: LayoutDocument) {
    const h = m[layer];
    if (!h) return "Inventory unknown";
    if (!walking) return h.outside + " of " + h.cells.length + " uncovered";
    if (m.invalid_start) return "Start outside the clear walking area";
    if (layer === "ext" && !h.points?.length) return "No extinguishers marked";
    if (h.distance == null)
      return "No route" + (h.space ? " from " + room(doc, h.space) : "");
    return (
      room(doc, h.space) +
      " → " +
      h.destination +
      " · " +
      h.distance.toFixed(2) +
      " m"
    );
  }
  function num(
    key:
      | "distance"
      | "travel"
      | "dead"
      | "area"
      | "radius"
      | "minimum"
      | "offset"
      | "span"
      | "wall_limit",
    label: string,
  ) {
    return (
      <label>
        {label}
        <input
          type="number"
          min={key === "offset" ? 0 : 0.01}
          step=".05"
          value={s[key]}
          onChange={(e) => edit({ [key]: +e.target.value })}
        />
      </label>
    );
  }
  if (!open) return null;
  return (
    <>
      <div className="study-tabs" role="group" aria-label="3D analysis">
        {(Object.keys(names) as Layer[]).map((k) => (
          <button key={k} aria-pressed={layer === k} onClick={() => select(k)}>
            {names[k]}
            <small>
              {k === "travel"
                ? "Walk to an exit"
                : k === "ext"
                  ? s.extinguishers == null
                    ? "Set up"
                    : s.extinguishers.length +
                      (s.extinguishers.length === 1 ? " unit" : " units")
                  : s.heads == null
                    ? "Set up"
                    : s.heads.length +
                      (s.heads.length === 1 ? " head" : " heads")}
            </small>
          </button>
        ))}
      </div>
      <div className="study-body">
        <aside className="study-side">
          <h2>{names[layer]}</h2>
          <p>{intro[layer]}</p>
          {unknown && (
            <div className="study-note">
              <strong>No {kind} data in this plan</strong>
              <p>
                Mark what exists, or try a layout starting with zero units. Your
                original plan stays unchanged.
              </p>
            </div>
          )}
          {error && (
            <div role="alert" className="study-note">
              {error}
              <button onClick={() => reload(retry + 1)}>Retry</button>
            </div>
          )}
          {priorError && (
            <p role="alert">Earlier plan unavailable. {priorError}</p>
          )}
          <div aria-live="polite">
            {loading && <p>Calculating both routes and coverage…</p>}
            {current && !unknown && (
              <>
                {prior && baseline && (
                  <div className="study-readout">
                    <small>A · Earlier</small>
                    <strong>{routeText(prior, baseline)}</strong>
                  </div>
                )}
                <div
                  className="study-readout active"
                  data-alert={
                    walking
                      ? now?.distance == null || now.distance > now.limit
                      : !!now?.outside || !!now?.conflicts?.length
                  }
                >
                  <small>{earlier ? "B · Current" : "Current plan"}</small>
                  <strong>{routeText(current, draft)}</strong>
                  {now && walking && (
                    <span>
                      {now.missing} unreachable floor points ·{" "}
                      {now.outside - (now.missing ?? 0)} beyond {now.limit} m
                    </span>
                  )}
                  {now && !walking && (
                    <span>
                      Study radius {now.limit} m · {now.conflicts?.length ?? 0}{" "}
                      {now.conflicts?.length === 1 ? "warning" : "warnings"}
                    </span>
                  )}
                </div>
                {walking && (
                  <p>
                    {origin
                      ? "Your start snaps to a nearby clear floor tile."
                      : "Auto start picks the farthest reachable floor point on each plan. Blocked areas are counted separately."}
                    {now?.origin && (
                      <>
                        {" "}
                        Start on current plan · {now.origin[0].toFixed(2)},{" "}
                        {now.origin[1].toFixed(2)} m.
                      </>
                    )}
                  </p>
                )}
                {then && now && (
                  <p className="study-loss" data-ok={lost.size === 0}>
                    {lost.size} previously covered points lost in B
                    {walking
                      ? " (pink). Purple points were already unreachable or had no matching floor tile in A."
                      : "."}
                  </p>
                )}
              </>
            )}
          </div>
          {walking && !unknown && (
            <div className="study-actions">
              <button
                onClick={() => {
                  place(false);
                  pick(null);
                }}
                disabled={!origin}
              >
                {origin
                  ? "Use farthest point"
                  : "Auto · farthest reachable point"}
              </button>
            </div>
          )}
          {demo && walking && (
            <div className="study-note">
              <strong>
                {restored
                  ? "Cabinet back in Room 1"
                  : "Cabinet blocks the corridor"}
              </strong>
              <p>
                {restored
                  ? "Check the walk from Room 1 again."
                  : "The cabinet in B cuts Room 1 off from the exit and the original extinguisher in Room 2."}
              </p>
              <button
                className="study-cta"
                onClick={() => {
                  restore(!restored);
                  tell("Cabinet moved. Comparing the original Room 1 start.");
                  pick([0.5, 3.5]);
                  place(false);
                }}
              >
                {restored ? "Block corridor again" : "Move cabinet back"}
              </button>
            </div>
          )}
          {demo && !walking && (
            <div className="study-note">
              <strong>Room 2 · Corner sprinkler</strong>
              <p>
                The original B layout lost one head here. Compare the uncovered
                point counts as you edit.
              </p>
              {(inventory ?? []).some(([x, y]) => x === 13 && y === 3) ? (
                <strong>Corner head restored</strong>
              ) : (
                <button className="study-cta" onClick={() => add([13, 3])}>
                  Restore missing sprinkler
                </button>
              )}
            </div>
          )}
          {equipment && (
            <div className="study-actions">
              <button
                className={placing ? "" : "study-cta"}
                onClick={() => {
                  place(!placing);
                  tell("");
                }}
              >
                {placing
                  ? "Cancel placement"
                  : "Place " +
                    (key === "heads" ? "a sprinkler" : "an extinguisher")}
              </button>
              {unknown && (
                <button onClick={() => edit({ [key]: [] })}>
                  Test with zero units
                </button>
              )}
              {hints.length > 0 && (
                <button onClick={() => add(hints[0].point)}>
                  Try suggested {kind} +1
                </button>
              )}
            </div>
          )}
          {notice && <p role="status">{notice}</p>}
          {history.length > 0 && (
            <button
              onClick={() => {
                set(history[history.length - 1]);
                remember(history.slice(0, -1));
                tell("");
                place(false);
              }}
            >
              Undo last edit
            </button>
          )}
          {!demo && <ExampleLink />}
        </aside>
        <div className="study-visual">
          <div className="study-guide">
            {placing
              ? "Click the floor in " +
                (earlier ? "B" : "the plan") +
                " to place " +
                (key === "heads"
                  ? "a sprinkler directly above it."
                  : "an extinguisher access point.")
              : walking && !unknown
                ? "Click a colored floor tile in " +
                  (earlier ? "B" : "the plan") +
                  " to set the start. Drag to rotate."
                : unknown
                  ? "Choose a placement action or open the example."
                  : "Each vertical line connects a sprinkler to its position on the floor."}
          </div>
          <Suspense fallback="Loading 3D…">
            <Viewer
              layout={draft}
              earlier={baseline}
              findings={[]}
              overlayData={overlay(current)}
              previousData={overlay(prior)}
              studyMode
              onPlace={
                placing
                  ? add
                  : walking && !unknown
                    ? (pt) => {
                        pick(pt);
                        tell("");
                      }
                    : undefined
              }
            />
          </Suspense>
          {!unknown && (
            <div className="study-legend">
              <span style={{ color: "#5ce4ba" }}>■ Within limit</span>
              <span style={{ color: "#ffad59" }}>■ Near limit</span>
              <span style={{ color: "#ff7777" }}>■ Outside</span>
              <span style={{ color: "#c591ff" }}>
                ■ {walking ? "Unreachable" : "No coverage"}
              </span>
              {then && <span style={{ color: "#ff80b9" }}>■ Lost in B</span>}
              {walking && <span style={{ color: "#ffdf77" }}>➜ Walk</span>}
              {!!hints.length && (
                <span style={{ color: "#ffcd57" }}>+ Suggestion</span>
              )}
            </div>
          )}
        </div>
      </div>
      {now?.conflicts?.map((c) => (
        <p key={c}>{c}</p>
      ))}
      {!!current?.missing_spaces.length && (
        <p>No walkable area · {current.missing_spaces.join(", ")}</p>
      )}
      <details className="study-settings">
        <summary>Limits, equipment and calculation details</summary>
        <p>
          Walking paths use a 0.90 m clear passage and a {current?.step ?? "…"}{" "}
          m grid. Limits are illustrative unless a reference is selected. These
          results are estimates for review.
        </p>
        {now && (
          <p>
            {now.outside} of {now.cells.length} samples outside limit or
            unreachable.{" "}
            {now.maximum != null &&
              "Longest reachable walk " + now.maximum.toFixed(2) + " m."}{" "}
            {now.minimum != null &&
              "Count lower bound " + now.minimum + " at " + now.rating + "A."}
          </p>
        )}
        {layer === "travel" && current && (
          <p>
            Longest terminal corridor branch ·{" "}
            {current.dead === null
              ? "Needs clear corridor centerlines and exit anchors"
              : current.dead
                  .slice(1)
                  .reduce(
                    (a, p, i) =>
                      a +
                      Math.hypot(
                        p[0] - current.dead![i][0],
                        p[1] - current.dead![i][1],
                      ),
                    0,
                  )
                  .toFixed(2) + " m"}
          </p>
        )}
        {earlier && equipment && (
          <label>
            <input
              type="checkbox"
              checked={mirror}
              onChange={(e) => copy(e.target.checked)}
            />
            Compare A using B’s equipment inventory
          </label>
        )}
        {layer === "travel" && (
          <div className="sr-options">
            {num("travel", "Exit travel (m)")}
            {num("dead", "Terminal branch (m)")}
          </div>
        )}
        {equipment && (
          <div className="sr-options">
            <button onClick={() => edit({ [key]: null })}>
              Skip this inventory
            </button>
            <button onClick={() => edit({ [key]: [] })}>
              Clear all and evaluate
            </button>
            {inventory?.map(([x, y], i) => (
              <button
                key={i}
                onClick={() =>
                  edit({ [key]: inventory.filter((_, j) => i !== j) })
                }
              >
                Remove {key === "heads" ? "H" : "EXT"} {i + 1} · {x}, {y}
              </button>
            ))}
            {key === "extinguishers" ? (
              <>
                {" "}
                <label>
                  Travel reference
                  <select
                    value={s.preset}
                    onChange={(e) =>
                      edit({ preset: e.target.value as Study["preset"] })
                    }
                  >
                    <option value="custom">Custom</option>
                    <option value="light">India · Class A light</option>
                    <option value="moderate">India · Class A moderate</option>
                    <option value="high">India · Class A high</option>
                    <option value="us-a">US workplace · Class A</option>
                  </select>
                </label>
                {s.preset === "custom" ? (
                  num("distance", "Travel limit (m)")
                ) : s.preset === "us-a" ? (
                  <a href="https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.157">
                    OSHA 1910.157(d)(2) · 22.9 m
                  </a>
                ) : (
                  <a href="https://services.bis.gov.in/tmp/CED20221197_21082024_1.pdf">
                    IS 2190:2024 · Table 1 and §7.2.2
                  </a>
                )}
                <p>
                  Mark access points on the walking side. Verify hazard, actual
                  mounting, ratings and individual service areas separately.
                </p>
              </>
            ) : (
              <>
                {num("radius", "Study radius (m)")}
                {num("area", "Area per head (m²)")}
                {num("minimum", "Minimum spacing (m)")}
                {num("span", "Neighbor link limit (m)")}
                {num("offset", "Wall inset (m)")}
                {num("wall_limit", "Perimeter reach (m)")}
                <p>
                  Ceiling line-of-sight estimate. No hydraulic or code
                  determination. Exclude spaces manually.
                </p>
                {plan.elements
                  .filter((e) => ["room", "corridor"].includes(e.type))
                  .map((e) => (
                    <label key={e.id}>
                      <input
                        type="checkbox"
                        checked={s.exclude.includes(e.id)}
                        onChange={(ev) =>
                          edit({
                            exclude: ev.target.checked
                              ? [...s.exclude, e.id]
                              : s.exclude.filter((id) => id !== e.id),
                          })
                        }
                      />
                      Exclude {e.id}
                    </label>
                  ))}
              </>
            )}
          </div>
        )}
        {equipment &&
          hints.map((h, i) => (
            <button key={i} onClick={() => add(h.point)}>
              Try +{i + 1} · {h.point.join(", ")}
            </button>
          ))}
      </details>
      <div className="study-footer">
        <span>
          {demo
            ? "Interactive example · Edits reset on reload."
            : "Edits stay in a draft until you save a new revision."}{" "}
          Geometric estimates only.
        </span>
        {onSave && (
          <button
            disabled={!current || busy || loading || !!error}
            onClick={() => onSave(draft)}
          >
            Save study as revision
          </button>
        )}
      </div>
    </>
  );
}
