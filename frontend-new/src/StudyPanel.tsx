import { useExitTools, type Report } from "./ExitTools";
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
type CeilingRoom = {
  id: string;
  heads: number;
  outside: number;
  total: number;
};
type Heat = {
  components?: number;
  tested?: number;
  rooms?: CeilingRoom[];
  projected?: { outside: number; conflicts: string[]; rooms: CeilingRoom[] };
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
    areas?: string[];
    longest?: number;
  }[];
};
export type Overlay = {
  scenario?: Report;
  showSigns?: boolean;
  door?: string;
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
const modeHelp: Record<Mode, string> = {
  faults: "Review flagged issues and check proposed repairs.",
  travel: "Trace walking paths or test blocked exits, door swings and signs.",
  ext: "Check walking access to extinguishers and try new locations.",
  sprinkler: "See estimated ceiling coverage and try new head locations.",
};
const modeShort: Record<Mode, string> = {
  faults: "Find and fix issues",
  travel: "Paths, doors and signs",
  ext: "Walking access",
  sprinkler: "Ceiling coverage",
};
const limitHelp = {
  distance: "Maximum walking distance to an extinguisher in this study.",
  travel: "Maximum walking distance to a marked exit in this study.",
  dead: "Maximum length used to flag a dead-end corridor.",
  area: "Maximum ceiling area assigned to one sprinkler in this estimate.",
  radius: "Maximum reach along each ceiling grid axis.",
  minimum: "Closest two sprinkler heads can be in this estimate.",
  span: "Farthest apart neighboring heads can be before they count as separate groups.",
  offset: "Minimum distance from a sprinkler head to a wall.",
  wall_limit: "Maximum perpendicular distance from an end sprinkler to a wall.",
} as const;
type Props = {
  mode: Mode;
  choose: (mode: Mode) => void;
  plan: LayoutDocument;
  earlier?: LayoutDocument;
  side: HTMLDivElement | null;
  findings: RuleFinding[];
  baselineFindings?: RuleFinding[];
  focus: string;
  onDraft: (d: LayoutDocument | null) => void;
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
  onDraft,
  busy,
}: Props) {
  const [s, set] = useState<Study>({ ...initial, ...plan.study });

  const [mirror, copy] = useState(false);
  const [origin, pick] = useState<Point2D | null>(null);
  const [placing, place] = useState(false);
  const [retry, reload] = useState(0);
  const toolPicker = useRef<HTMLDetailsElement>(null);
  function closeToolPicker(focus = false) {
    const picker = toolPicker.current;
    if (!picker?.open) return;
    picker.open = false;
    if (focus) picker.querySelector("summary")?.focus();
  }
  useEffect(() => {
    const dismiss = (event: PointerEvent) => {
      if (
        event.target instanceof Node &&
        !toolPicker.current?.contains(event.target)
      ) {
        closeToolPicker();
      }
    };
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, []);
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
  useEffect(() => {
    onDraft(history.length ? draft : null);
    return () => onDraft(null);
  }, [draft, history.length, onDraft]);
  const checks = useExitTools(
    mode === "travel",
    history.length ? draft : plan,
    baseline,
    onSave,
    busy,
  );
  const exits = plan.elements.filter((e) => e.type === "exit");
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
    if (busy) return;
    remember((old) => [...old.slice(-19), s]);
    set({ ...s, ...p });
    place(false);
    tell("");
    wait(true);
    show([]);
  }
  function add(points: Point2D[]) {
    if (busy) return;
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
    tell("Added to draft. Save to keep these changes.");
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
      <label className="review-limit">
        <span>{label}</span>
        <input
          type="number"
          min={key === "offset" ? 0 : 0.01}
          step=".05"
          value={s[key]}
          onChange={(e) => edit({ [key]: +e.target.value })}
        />
        <small>{limitHelp[key]}</small>
      </label>
    );
  }

  const remaining =
    now?.projected?.outside ??
    Math.max(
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
      <div className="stage-tool-row">
        <div className="stage-active-tool">
          <b>{names[mode]}</b>
          <p>{modeHelp[mode]}</p>
        </div>
        <details
          ref={toolPicker}
          className="stage-tool-picker"
          onKeyDown={(event) => {
            if (event.key === "Escape" && toolPicker.current?.open) {
              event.stopPropagation();
              closeToolPicker(true);
            }
          }}
        >
          <summary>
            Switch tool <span aria-hidden="true">⌄</span>
          </summary>
          <div className="stage-tool-menu" role="group" aria-label="Plan views">
            {(
              [
                { title: "Plan review", modes: ["faults", "travel"] },
                { title: "Equipment studies", modes: ["ext", "sprinkler"] },
              ] as { title: string; modes: Mode[] }[]
            ).map((group) => (
              <div className="stage-menu-group" key={group.title}>
                <p className="review-kicker">{group.title}</p>
                {group.modes.map((k) => (
                  <button
                    key={k}
                    type="button"
                    aria-pressed={mode === k}
                    onClick={() => {
                      closeToolPicker(true);
                      select(k);
                    }}
                  >
                    <span>
                      <b>{names[k]}</b>
                      <small>{modeShort[k]}</small>
                    </span>
                    {mode === k ? (
                      <span aria-hidden="true">✓</span>
                    ) : (
                      !!count(k) && (
                        <span className="stage-tool-count">
                          {k === "faults" ? "" : "+"}
                          {count(k)}
                        </span>
                      )
                    )}
                  </button>
                ))}
              </div>
            ))}
          </div>
        </details>
      </div>
      {checks.bar}
      {checks.active ? (
        <div className="plan-tip">
          <b>On the plan</b> {checks.hint}
        </div>
      ) : (
        !faults && (
          <div className="plan-tip">
            <b>On the plan</b>{" "}
            {placing
              ? "Click the " +
                (ceiling ? "roof" : "floor") +
                " on the current plan to place " +
                (ceiling ? "a sprinkler." : "an extinguisher.")
              : ceiling
                ? "Gold markers are suggestions. Floor colors show coverage from the sprinklers you have placed."
                : mode === "ext" && !inventory?.length
                  ? "Gold markers are suggestions. Add a location to see walking routes."
                  : "Click a colored floor tile on the current plan to choose your start."}
          </div>
        )
      )}
      <Suspense fallback={<p>Loading your plan…</p>}>
        <Viewer
          layout={checks.active ? checks.preview : draft}
          earlier={baseline}
          findings={faults ? findings : []}
          baseline={faults ? baselineFindings : []}
          focus={faults ? focus : ""}
          roof={ceiling}
          studyMode={!faults}
          overlayData={checks.active ? checks.overlay(0) : overlay(current)}
          previousData={checks.active ? checks.overlay(1) : overlay(prior)}
          onPlace={
            checks.active
              ? checks.place
              : faults
                ? undefined
                : placing
                  ? (pt) => add([pt])
                  : !ceiling && (!equipment || inventory?.length)
                    ? (pt) => pick(pt)
                    : undefined
          }
        />
      </Suspense>
      {checks.active ? (
        <div className="plan-colors">{checks.legend}</div>
      ) : (
        !faults && (
          <div className="plan-colors">
            {hints.length > 0 && (
              <span style={{ color: "#ffe086" }}>+ Proposed</span>
            )}
            {(!equipment || !!inventory?.length || !!then?.points?.length) && (
              <>
                <span style={{ color: "#69e5c3" }}>■ Covered</span>
                <span style={{ color: "#ffaf62" }}>■ Near limit</span>
                <span style={{ color: "#ff7777" }}>■ Beyond limit</span>
                <span style={{ color: "#c598ff" }}>
                  ■ {ceiling ? "Uncovered" : "Unreachable"}
                </span>
                {!!lost.size && (
                  <span style={{ color: "#ff80b9" }}>■ Lost in B</span>
                )}
              </>
            )}
          </div>
        )
      )}
      {side &&
        !faults &&
        createPortal(
          <section className="equipment-panel" aria-label="Plan guidance">
            <button className="back-faults" onClick={() => select("faults")}>
              ← Plan faults
            </button>
            {checks.active ? (
              checks.panel
            ) : (
              <>
                <span className="review-kicker">Results & controls</span>
                <h2>{names[mode]}</h2>
                <p>
                  {mode === "travel"
                    ? exits.length
                      ? "Routes end at exits marked in your plan. Confirm each one leads outside."
                      : "No exit is marked. Add an exit to the plan or map the exit layer before checking routes."
                    : ceiling
                      ? "Try the suggested layout or place a sprinkler on the roof. Existing sprinklers stay in place."
                      : "Choose a spot or try the full layout. Agnes will keep access to the units you add clear."}
                </p>
                {mode === "travel" && !!exits.length && (
                  <section className="exit-list">
                    {exits.map((e) => {
                      const pt =
                        e.geometry.kind === "point"
                          ? e.geometry.coordinates
                          : null;
                      const door =
                        pt &&
                        plan.elements.find((d) => {
                          if (
                            d.type !== "door" ||
                            d.geometry.kind !== "linestring"
                          )
                            return false;
                          const a = d.geometry.coordinates[0],
                            b =
                              d.geometry.coordinates[
                                d.geometry.coordinates.length - 1
                              ];
                          return (
                            Math.hypot(
                              (a[0] + b[0]) / 2 - pt[0],
                              (a[1] + b[1]) / 2 - pt[1],
                            ) < 1e-6
                          );
                        });
                      return (
                        <div key={e.id}>
                          <b>{e.id}</b> {pt && "(" + pt.join(", ") + " m)"}
                          <p>
                            {e.source_ref?.layer
                              ? "Mapped from layer " + e.source_ref.layer
                              : "Marked as an exit in the uploaded plan."}{" "}
                            {door?.properties.connects &&
                              "This door connects " +
                                door.properties.connects
                                  .map((id) => room(plan, id))
                                  .join(" and ") +
                                ". Check this marker before relying on the route."}
                          </p>
                        </div>
                      );
                    })}
                  </section>
                )}
                {error && (
                  <div role="alert">
                    {error}{" "}
                    <button onClick={() => reload(retry + 1)}>Retry</button>
                  </div>
                )}
                {priorError && <p>Earlier plan unavailable. {priorError}</p>}
                {loading && <p role="status">Checking the plan…</p>}
                {current && now && (
                  <>
                    {equipment && inventory == null && (
                      <p className="planning-note">
                        No {label} data supplied. Check what is installed before
                        using these suggestions.
                      </p>
                    )}
                    {equipment && now.cells.length > 0 && (
                      <div className="coverage-summary">
                        <div>
                          <span>
                            {inventory == null
                              ? "Assuming none installed"
                              : history.length
                                ? "Your draft"
                                : "Saved plan"}
                          </span>
                          <b>
                            {now.cells.length - now.outside} /{" "}
                            {now.cells.length}
                          </b>
                        </div>
                        {!!hints.length && (
                          <div>
                            <span>With all suggestions</span>
                            <b>
                              {now.cells.length - remaining} /{" "}
                              {now.cells.length}
                            </b>
                          </div>
                        )}
                        <small>
                          {ceiling
                            ? "Ceiling samples within reach"
                            : "Floor samples within " +
                              now.limit +
                              " m walking distance"}
                        </small>
                      </div>
                    )}
                    {mode === "ext" && !!hints.length && (
                      <>
                        <p>
                          {(now.components ?? 0) > 1
                            ? "The floor splits into " +
                              now.components +
                              " areas with no clear walk between them at 0.90 m width. Each needs separate access."
                            : "These locations reach the most additional floor samples at each step."}
                        </p>
                        <details className="method">
                          <summary>How were these spots chosen?</summary>
                          <p>
                            We tested {now.tested ?? "available"} locations near
                            room and corridor edges on a {current.step} m grid.
                            We skip door swings and points within 1 m of doors
                            and exits.
                          </p>
                          <p>
                            For each spot we find the shortest walks around
                            obstacles. We choose the spot reaching the most new
                            samples within {now.limit} m. Ties favor the
                            shortest worst walk, then the shortest total walk.
                            We repeat for the remaining gaps. These are
                            estimates from a limited search.
                          </p>
                        </details>
                      </>
                    )}
                    {ceiling && now.rooms && now.rooms.length > 0 && (
                      <details className="method">
                        <summary>Coverage by room</summary>
                        {now.rooms.map((row) => {
                          const after = now.projected?.rooms.find(
                            (x) => x.id === row.id,
                          );
                          return (
                            <p key={row.id}>
                              <b>{room(plan, row.id)}</b> &middot; {row.heads}{" "}
                              in place{" "}
                              {after &&
                                " + " +
                                  (after.heads - row.heads) +
                                  " suggested"}
                              <br />
                              {row.outside} uncovered samples{" "}
                              {after &&
                                " → " + after.outside + " with suggestions"}
                            </p>
                          );
                        })}
                        <p>
                          We check a {current.step} m grid using a {s.radius} m
                          axis reach, a {s.wall_limit} m wall limit and {s.area}{" "}
                          m² per sprinkler. Walls block coverage. Existing heads
                          stay fixed.
                        </p>
                      </details>
                    )}
                    {!!now.projected?.conflicts.length && (
                      <details className="method" open>
                        <summary>
                          Still needs attention after adding locations
                        </summary>
                        {now.projected.conflicts.map((c, i) => (
                          <p key={i}>{c}</p>
                        ))}
                      </details>
                    )}
                    {equipment && hints.length > 0 && (
                      <section className="suggestions">
                        <h3>
                          {hints.length} suggested{" "}
                          {hints.length === 1 ? "location" : "locations"}
                        </h3>
                        {remaining > 0 && (
                          <p>
                            {remaining} samples still out of reach. Check the
                            layout or adjust the limits.
                          </p>
                        )}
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
                                  {h.point.map((x) => x.toFixed(2)).join(", ")}{" "}
                                  m ·{" "}
                                  {ceiling
                                    ? h.gain + " ceiling samples"
                                    : h.gain
                                      ? h.gain + " new floor samples"
                                      : "Minimum unit count"}
                                </small>
                                <small>
                                  {h.areas &&
                                    "Serves " +
                                      h.areas
                                        .map((id) => room(plan, id))
                                        .join(" and ")}
                                  {h.longest != null &&
                                    " · Longest walk " +
                                      h.longest.toFixed(2) +
                                      " m"}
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
                            ? "Some samples remain out of reach. Adjust the layout or check the limits."
                            : now.conflicts?.length
                              ? "Coverage reached. Check spacing below."
                              : "All sampled points covered"}
                      </strong>
                    )}
                    {(!equipment ||
                      (inventory != null &&
                        (!ceiling ||
                          earlier ||
                          !!now.conflicts?.length ||
                          !!current.missing_spaces.length))) && (
                      <div className="study-readout" aria-live="polite">
                        {prior && baseline && (
                          <p>A · {routeText(prior, baseline, layer)}</p>
                        )}
                        {(!ceiling || earlier) && (
                          <strong>
                            {earlier ? "B · " : ""}
                            {routeText(current, draft, layer)}
                          </strong>
                        )}
                        {!ceiling && (
                          <p>
                            {now.missing} unreachable floor points ·{" "}
                            {now.outside - (now.missing ?? 0)} beyond{" "}
                            {now.limit} m
                          </p>
                        )}
                        {then && !!lost.size && (
                          <p className="loss">
                            {lost.size} points lost coverage in B
                          </p>
                        )}
                        {inventory != null && !!now.conflicts?.length && (
                          <details className="method" open={!hints.length}>
                            <summary>
                              Current spacing and coverage notes (
                              {now.conflicts.length})
                            </summary>
                            {now.conflicts.map((c, i) => (
                              <p key={i}>{c}</p>
                            ))}
                          </details>
                        )}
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
                {!error && notice && <p role="status">{notice}</p>}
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
                  <summary>
                    {mode === "travel"
                      ? "Route assumptions"
                      : "Equipment settings and limits"}
                  </summary>
                  <p>
                    Distances are in metres. Walking checks assume 0.90 m clear
                    width.
                  </p>
                  {mode === "travel" ? (
                    <>
                      {num("travel", "Walking distance limit (m)")}
                      {num("dead", "Dead-end corridor limit (m)")}
                      {current && (
                        <p>
                          Longest dead-end corridor found ·{" "}
                          {current.dead === null
                            ? "Add corridor centerlines to measure this"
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
                        Mark equipment count unknown
                      </button>
                      <button onClick={() => edit({ [key]: [] })}>
                        Record no equipment
                      </button>
                      {key === "extinguishers" ? (
                        <>
                          {" "}
                          <label>
                            Travel reference
                            <select
                              value={s.preset}
                              onChange={(e) =>
                                edit({
                                  preset: e.target.value as Study["preset"],
                                })
                              }
                            >
                              <option value="custom">Custom</option>
                              <option value="light">
                                India · Class A light
                              </option>
                              <option value="moderate">
                                India · Class A moderate
                              </option>
                              <option value="high">India · Class A high</option>
                              <option value="us-a">
                                US workplace · Class A
                              </option>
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
                            Mark access points on the walking side. Verify
                            hazard, actual mounting, ratings and individual
                            service areas separately.
                          </p>
                        </>
                      ) : (
                        <>
                          {num("radius", "Axis reach (m)")}
                          {num("area", "Area per head (m²)")}
                          {num("minimum", "Minimum spacing (m)")}
                          {num("span", "Maximum spacing (m)")}
                          {num("offset", "Minimum distance from wall (m)")}
                          {num("wall_limit", "Coverage distance at walls (m)")}
                          <p>
                            Ceiling line-of-sight estimate. No hydraulic or code
                            determination. Choose the spaces to check.
                          </p>
                          {plan.elements
                            .filter((e) =>
                              ["room", "corridor"].includes(e.type),
                            )
                            .map((e) => (
                              <label key={e.id}>
                                <input
                                  type="checkbox"
                                  checked={!s.exclude.includes(e.id)}
                                  onChange={(ev) =>
                                    edit({
                                      exclude: !ev.target.checked
                                        ? [...s.exclude, e.id]
                                        : s.exclude.filter((id) => id !== e.id),
                                    })
                                  }
                                />
                                Include {room(plan, e.id)}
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
              </>
            )}
          </section>,
          side,
        )}
    </div>
  );
}
