import { createPortal } from "react-dom";
import "./study.css";
import { useState, lazy, Suspense, useEffect, useMemo, useRef } from "react";
import type {
  RuleFinding,
  Study,
  LayoutDocument,
  Point2D,
} from "../contracts/schema";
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
  hints: {
    kind: "heads" | "extinguishers";
    point: Point2D;
    space: string;
    gain: number;
  }[];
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
  faults: "Plan faults",
  travel: "Exit routes",
  ext: "Extinguishers",
  sprinkler: "Sprinklers",
};
export type Mode = keyof typeof names;
type Props = {
  mode: Mode;
  choose: (mode: Mode) => void;
  plan: LayoutDocument;
  earlier?: LayoutDocument;
  side: HTMLDivElement | null;
  findings: RuleFinding[];
  baselineFindings?: RuleFinding[];
  focus: string;
  onSave: (d: LayoutDocument) => void;
  busy: boolean;
};
function room(doc: LayoutDocument, id?: string | null) {
  const name = doc.elements.find((e) => e.id === id)?.properties.name;
  return typeof name === "string" && name ? name : (id ?? "");
}
function routeText(m: MapData, doc: LayoutDocument, layer: Layer) {
  const h = m[layer];
  if (!h) return "No equipment recorded";
  if (layer === "sprinkler")
    return h.outside + " of " + h.cells.length + " ceiling points uncovered";
  if (m.invalid_start) return "Pick a clear floor tile";
  if (layer === "ext" && !h.points?.length) return "No units recorded";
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
export default function StudyPanel({
  mode,
  choose,
  plan,
  earlier,
  side,
  findings,
  baselineFindings,
  focus,
  onSave,
  busy,
}: Props) {
  const [s, set] = useState<Study>({ ...initial, ...plan.study });

  const [mirror, copy] = useState(false);
  const [origin, pick] = useState<Point2D | null>(null);
  const [placing, place] = useState(false);
  const [retry, reload] = useState(0);
  const [maps, show] = useState<MapData[]>([]);
  const [loading, wait] = useState(true);
  const [error, warn] = useState(""),
    [priorError, warnA] = useState("");
  const [notice, tell] = useState("");
  const [history, remember] = useState<Study[]>([]);
  const layer: Layer = mode === "faults" ? "travel" : mode;
  const faults = mode === "faults",
    ceiling = mode === "sprinkler";
  const equipment = mode === "sprinkler" || mode === "ext";
  const key = ceiling ? "heads" : "extinguishers";
  const inventory = s[key] ?? null;
  const label = ceiling ? "sprinkler" : "extinguisher";
  const cache = useRef<{ key: string; data: MapData } | null>(null);
  const [draft, baseline] = useMemo(
    () =>
      [
        { ...plan, study: s },
        earlier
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
          : undefined,
      ] as const,
    [plan, earlier, s, mirror],
  );
  // Unknown equipment is modeled as an empty inventory for planning only.
  // Saving passes the unchanged null through unless the reviewer edits that inventory.
  useEffect(() => {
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
          api.study(
            {
              ...draft,
              study: {
                ...s,
                heads: s.heads ?? [],
                extinguishers: s.extinguishers ?? [],
              },
            },
            origin,
            signal,
          ),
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
  }, [draft, baseline, s, origin, retry]);
  const [current, prior] = maps;
  const now = current?.[layer],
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
  const problems = findings.filter((f) => f.status === "FAIL").length;
  function edit(p: Partial<Study>) {
    remember((old) => [...old.slice(-19), s]);
    set({ ...s, ...p });
    place(false);
    tell("");
    wait(true);
    show([]);
  }
  function add(points: Point2D[]) {
    const list = inventory ?? [];
    if (
      points.some((pt) =>
        list.some((p) => Math.hypot(p[0] - pt[0], p[1] - pt[1]) < 0.01),
      )
    ) {
      tell("There is already a marker here.");
      return;
    }
    edit({ [key]: [...list, ...points] });
    tell("Added to your draft. Review the updated result before saving.");
  }
  function select(k: Mode) {
    choose(k);
    place(false);
    tell("");
  }
  function overlay(m?: MapData): Overlay | undefined {
    if (faults || !m || !m[layer]) return;
    return {
      heat: m[layer],
      step: m.step,
      layer,
      lost: m === current ? lost : undefined,
      hints: m === current ? hints.map((h) => h.point) : [],
    };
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

  const remaining = Math.max(
    0,
    (now?.outside ?? 0) - hints.reduce((sum, h) => sum + h.gain, 0),
  );
  const count = (k: Mode) =>
    k === "faults"
      ? problems
      : k === "travel"
        ? null
        : current?.hints.filter(
            (h) => h.kind === (k === "ext" ? "extinguishers" : "heads"),
          ).length;
  return (
    <div className="plan-review">
      <div className="plan-modes" role="group" aria-label="Plan views">
        {(Object.keys(names) as Mode[]).map((k) => (
          <button key={k} aria-pressed={mode === k} onClick={() => select(k)}>
            {names[k]}
            {!!count(k) && (
              <b>
                {k === "faults" ? "" : "+"}
                {count(k)}
              </b>
            )}
          </button>
        ))}
      </div>
      {!faults && (
        <div className="plan-tip">
          {placing
            ? "Click the " +
              (ceiling ? "roof" : "floor") +
              " on the current plan to place " +
              (ceiling ? "a sprinkler." : "an extinguisher.")
            : ceiling
              ? "Sprinklers hang from the roof. The floor colors show the coverage below."
              : mode === "ext" && !inventory?.length
                ? "Gold markers show suggested locations. Preview them to see walking routes."
                : "Click a colored floor tile on the current plan to choose your start."}
        </div>
      )}
      <Suspense fallback={<p>Loading your plan…</p>}>
        <Viewer
          layout={draft}
          earlier={baseline}
          findings={faults ? findings : []}
          baseline={faults ? baselineFindings : []}
          focus={faults ? focus : ""}
          roof={ceiling}
          studyMode={!faults}
          overlayData={overlay(current)}
          previousData={overlay(prior)}
          onPlace={
            faults
              ? undefined
              : placing
                ? (pt) => add([pt])
                : !ceiling && (!equipment || inventory?.length)
                  ? (pt) => pick(pt)
                  : undefined
          }
        />
      </Suspense>
      {!faults && (
        <div className="plan-colors">
          {hints.length > 0 && (
            <span style={{ color: "#ffe086" }}>+ Proposed</span>
          )}
          <span style={{ color: "#69e5c3" }}>■ Covered</span>
          <span style={{ color: "#ffaf62" }}>■ Near limit</span>
          <span style={{ color: "#ff7777" }}>■ Beyond limit</span>
          <span style={{ color: "#c598ff" }}>
            ■ {ceiling ? "Uncovered" : "Unreachable"}
          </span>
          {then && <span style={{ color: "#ff80b9" }}>■ Lost in B</span>}
        </div>
      )}
      {side &&
        !faults &&
        createPortal(
          <section className="equipment-panel" aria-label="Plan guidance">
            <button className="back-faults" onClick={() => select("faults")}>
              ← Plan faults · {problems} flagged
            </button>
            <h2>{names[mode]}</h2>
            <p>
              {mode === "travel"
                ? "Follow the yellow arrows from Start to the nearest reachable exit."
                : ceiling
                  ? "These locations aim to cover the ceiling evenly within each room."
                  : "We look near walls, avoid door swings and favor spots more people can reach with a shorter walk."}
            </p>
            {error && (
              <div role="alert">
                {error} <button onClick={() => reload(retry + 1)}>Retry</button>
              </div>
            )}
            {priorError && <p>Earlier plan unavailable. {priorError}</p>}
            {loading && <p role="status">Checking the plan…</p>}
            {current && now && (
              <>
                {equipment && inventory == null && (
                  <p className="planning-note">
                    No {label} data supplied. Gold markers show possible
                    locations. Check what’s installed first.
                  </p>
                )}
                {equipment && hints.length > 0 && (
                  <section className="suggestions">
                    <h3>
                      {hints.length} suggested{" "}
                      {hints.length === 1 ? "location" : "locations"}
                    </h3>
                    <p>
                      {remaining === 0
                        ? "Try the layout to see whether it closes the gaps."
                        : remaining +
                          " sampled points may still be out of reach."}
                    </p>
                    <button
                      className="apply-layout"
                      onClick={() => add(hints.map((h) => h.point))}
                    >
                      {hints.length === 1
                        ? "Try this location"
                        : "Try all " + hints.length + " locations"}
                    </button>
                    <div className="placement-list">
                      {hints.map((h, i) => (
                        <button
                          key={i}
                          onClick={() => add([h.point])}
                          aria-label={
                            "Try location " +
                            (i + 1) +
                            " in " +
                            room(plan, h.space)
                          }
                        >
                          <b>+{i + 1}</b>
                          <span>
                            {room(plan, h.space)}
                            <small>
                              {h.point.map((x) => x.toFixed(2)).join(", ")} m ·{" "}
                              {h.gain} points
                            </small>
                          </span>
                          <em>Try</em>
                        </button>
                      ))}
                    </div>
                  </section>
                )}
                {equipment && hints.length === 0 && (
                  <strong className="inventory-state">
                    {!now.cells.length
                      ? "No areas selected"
                      : now.outside
                        ? "No further suitable point found. Check the layout."
                        : now.conflicts?.length
                          ? "Coverage reached. Check spacing below."
                          : "All sampled points covered"}
                  </strong>
                )}
                {(!equipment || inventory != null) && (
                  <div className="study-readout" aria-live="polite">
                    {prior && baseline && (
                      <p>A · {routeText(prior, baseline, layer)}</p>
                    )}
                    <strong>
                      {earlier ? "B · " : ""}
                      {routeText(current, draft, layer)}
                    </strong>
                    {!ceiling && (
                      <p>
                        {now.missing} unreachable floor points ·{" "}
                        {now.outside - (now.missing ?? 0)} beyond {now.limit} m
                      </p>
                    )}
                    {then && !!lost.size && (
                      <p className="loss">
                        {lost.size} points lost coverage in B
                      </p>
                    )}
                    {inventory != null &&
                      now.conflicts?.map((c) => (
                        <p key={c} className="loss">
                          {c}
                        </p>
                      ))}
                    {now.minimum != null && (
                      <p>
                        Count lower bound · {now.minimum} at {now.rating}A
                      </p>
                    )}
                    {!!current.missing_spaces.length && (
                      <p>
                        Missing walking area ·{" "}
                        {current.missing_spaces.join(", ")}
                      </p>
                    )}
                  </div>
                )}
                {!ceiling && (!equipment || !!inventory?.length) && (
                  <p>
                    {origin
                      ? "Using your start on the nearest clear tile."
                      : "Start is the farthest reachable floor tile on each plan."}{" "}
                    {origin && (
                      <button onClick={() => pick(null)}>
                        Use automatic start
                      </button>
                    )}
                  </p>
                )}
              </>
            )}
            <div className="plan-actions">
              {equipment && (
                <button
                  onClick={() => {
                    place(!placing);
                    tell("");
                  }}
                >
                  {placing ? "Cancel placement" : "Place manually"}
                </button>
              )}
              {history.length > 0 && (
                <button
                  onClick={() => {
                    set(history[history.length - 1]);
                    remember(history.slice(0, -1));
                    tell("");
                    place(false);
                  }}
                >
                  Undo
                </button>
              )}
            </div>
            {notice && <p role="status">{notice}</p>}
            {(history.length > 0 || mode === "travel") && (
              <button
                className="apply-layout"
                disabled={!current || busy || loading || !!error}
                onClick={() => onSave(draft)}
              >
                Save as new revision
              </button>
            )}
            <details className="plan-settings">
              <summary>Adjust limits and equipment</summary>
              <p>
                Distances are in metres. Walking checks assume 0.90 m clear
                width.
              </p>
              {mode === "travel" ? (
                <>
                  {num("travel", "Exit travel")}
                  {num("dead", "Terminal corridor")}
                  {current && (
                    <p>
                      Terminal corridor ·{" "}
                      {current.dead === null
                        ? "Needs clear corridor centerlines"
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
                </>
              ) : (
                <>
                  {earlier && (
                    <label>
                      <input
                        type="checkbox"
                        checked={mirror}
                        onChange={(e) => copy(e.target.checked)}
                      />
                      Use the current equipment in A too
                    </label>
                  )}
                  {inventory?.map(([x, y], i) => (
                    <button
                      key={i}
                      onClick={() =>
                        edit({ [key]: inventory.filter((_, j) => i !== j) })
                      }
                    >
                      Remove {ceiling ? "H" : "EXT"} {i + 1} · {x}, {y}
                    </button>
                  ))}
                  <button onClick={() => edit({ [key]: null })}>
                    Mark inventory unknown
                  </button>
                  <button onClick={() => edit({ [key]: [] })}>
                    Set to zero
                  </button>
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
                          <option value="moderate">
                            India · Class A moderate
                          </option>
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
                        Mark access points on the walking side. Verify hazard,
                        actual mounting, ratings and individual service areas
                        separately.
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
                </>
              )}
            </details>
            <p className="review-note">
              Planning estimate only. Confirm locations, hazards and system
              design with a fire protection engineer.
            </p>
          </section>,
          side,
        )}
    </div>
  );
}
