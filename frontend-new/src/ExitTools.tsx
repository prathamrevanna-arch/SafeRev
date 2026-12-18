import { useEffect, useState, useMemo } from "react";
import type {
  LayoutDocument,
  Point2D,
  ElementProperties,
} from "../contracts/schema";
import type { Overlay } from "./StudyPanel";
import { api } from "./api";
import "./egress.css";

const tools = {
  walk: "Walking routes",
  block: "Block an exit",
  doors: "Door swings",
  signs: "Exit signs",
};
type Tool = keyof typeof tools;
const toolHelp: Record<Tool, string> = {
  walk: "Trace a path to a marked exit.",
  block: "See what changes if an exit or floor area is blocked.",
  doors:
    "See where a 90° door swing overlaps an obstacle or narrows a corridor.",
  signs: "Find locations that cannot see an exit and preview sign positions.",
};
type Counts = Record<"open" | "lost" | "zone" | "prior", number>;
type Door = {
  id: string;
  unknown?: boolean;
  notes: string[];
  pinches: {
    id: string;
    original: number;
    remaining: number;
    point: Point2D;
  }[];
  hits: string[];
  arc: Point2D[];
  hinge?: Point2D;
  inward?: string;
  missing_count?: string;
  missing_spine?: string;
};
export type Report = (
  | {
      mode: "block";
      center: Point2D | null;
      radius: number;
      closed: string | null;
      rooms: Record<string, Counts>;
      sweep: { id: string; lost: number }[];
      route: Point2D[];
      to: string | null;
      before: number | null;
      after: number | null;
      start: string | null;
    }
  | {
      mode: "signs";
      direct: number;
      reachable: number;
      remaining: number;
      signs: {
        point: Point2D;
        to: Point2D;
        space: string;
        next: string;
        gain: number;
      }[];
    }
  | { mode: "doors"; doors: Door[] }
) & { cells?: [number, number, string][]; step?: number; unsampled?: string[] };
type Patch = Pick<ElementProperties, "hinge" | "swing_side">;
const flagged = (d: Door) =>
  d.hits.length + d.notes.length + d.pinches.length > 0;
function summary(r: Report) {
  if (r.mode === "doors")
    return (
      r.doors.filter(flagged).length +
      (r.doors.filter(flagged).length === 1
        ? " door flagged · "
        : " doors flagged · ") +
      r.doors.filter((d) => d.unknown).length +
      " unmodeled"
    );
  if (r.mode === "signs")
    return (
      r.reachable -
      r.direct +
      " of " +
      r.reachable +
      " reachable samples lack a direct view"
    );
  return (
    Object.values(r.rooms).reduce((a, b) => a + b.lost, 0) +
    " floor samples lose a route"
  );
}
export function useExitTools(
  active: boolean,
  plan: LayoutDocument,
  prior: LayoutDocument | undefined,
  save: (d: LayoutDocument) => void,
  busy: boolean,
) {
  const [tab, choose] = useState<Tool>("walk");
  const tool = active ? tab : "walk";
  const [center, place] = useState<Point2D | null>(null),
    [closed, close] = useState<string | null>(null);
  const [radius, setRadius] = useState(1),
    [reach, setReach] = useState(8),
    [threshold, setLimit] = useState("");
  const [patch, update] = useState<Record<string, Patch>>({});
  const [focus, highlight] = useState(""),
    [propose, setPropose] = useState(true);
  const [reports, set] = useState<(Report | string)[]>([]);
  const [retry, reload] = useState(0);
  const preview = useMemo(
    () =>
      tool === "doors" && Object.keys(patch).length
        ? {
            ...plan,
            elements: plan.elements.map((e) =>
              e.type === "door" && Object.hasOwn(patch, e.id)
                ? { ...e, properties: { ...e.properties, ...patch[e.id] } }
                : e,
            ),
          }
        : plan,
    [plan, patch, tool],
  );
  useEffect(() => {
    if (!active) choose("walk");
  }, [active]);
  useEffect(() => {
    set([]);
    if (tool === "walk") return;
    const ctrl = new AbortController();
    const timer = setTimeout(async () => {
      const run = async (doc: LayoutDocument) => {
        try {
          return await api.egress(
            {
              plan: doc,
              mode: tool,
              center,
              radius,
              closed,
              reach,
              threshold:
                tool === "doors" &&
                Number.isInteger(+threshold) &&
                +threshold >= 1 &&
                +threshold <= 100000
                  ? Number(threshold)
                  : null,
            },
            ctrl.signal,
          );
        } catch (e) {
          return e instanceof Error ? e.message : "Could not check this plan.";
        }
      };
      const rows = await Promise.all(
        (prior ? [preview, prior] : [preview]).map(run),
      );
      if (!ctrl.signal.aborted) set(rows);
    }, 130);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [tool, preview, prior, center, radius, closed, reach, threshold, retry]);
  const [result, a] = reports;
  const r =
    typeof result === "string" || result?.mode !== tool ? undefined : result;
  const name = (id: string) =>
    String(plan.elements.find((e) => e.id === id)?.properties.name || id);
  function overlay(index: number): Overlay | undefined {
    const res = reports[index];
    if (!res || typeof res === "string" || res.mode !== tool) return;
    const route = res.mode === "block" ? res.route : [];
    return {
      layer: "travel",
      step: res.step ?? 0.25,
      hints: [],
      scenario: res,
      showSigns: propose,
      door: focus,
      heat: {
        cells: [],
        limit: 0,
        outside: 0,
        route,
        origin: route[0],
        destination: res.mode === "block" ? res.to : null,
      },
    };
  }
  const selected =
    r?.mode === "doors"
      ? (r.doors.find((d) => d.id === focus) ?? r.doors[0])
      : undefined;
  const door = preview.elements.find((e) => e.id === selected?.id);
  const edit = (p: Patch) =>
    door && update({ ...patch, [door.id]: { ...patch[door.id], ...p } });
  const hint =
    tool === "block"
      ? "Click the floor to block an area. Drag to rotate."
      : tool === "doors"
        ? "Select a door to inspect its swing. Gold numbers mark the ends."
        : !propose
          ? "Red tiles have no direct view of a marked exit."
          : "Green arrows are proposed signs. Dashed lines point to the next marker.";
  const bar = active && (
    <div className="exit-tool-strip">
      <nav aria-label="Exit checks" className="exit-tools">
        {(Object.keys(tools) as Tool[]).map((k) => (
          <button key={k} onClick={() => choose(k)} aria-pressed={tool === k}>
            {tools[k]}
          </button>
        ))}
      </nav>
      <p>{toolHelp[tool]}</p>
    </div>
  );
  const panel = (
    <div className="exit-check">
      <span className="review-kicker">Exit route study</span>
      <h2>
        {tool === "block"
          ? "What if a route is blocked?"
          : tool === "doors"
            ? "Door clearance"
            : "Can people see an exit?"}
      </h2>
      {tool === "block" && (
        <>
          <p>
            Close one exit or click the plan to place a fire marker. The disk
            blocks walking paths in this preview only.
          </p>
          {center && (
            <label>
              Blocked radius <strong>{radius.toFixed(2)} m</strong>
              <input
                aria-label="Blocked radius"
                type="range"
                min=".25"
                max="5"
                step=".25"
                value={radius}
                onChange={(e) => setRadius(+e.target.value)}
              />
            </label>
          )}
          {center && (
            <button
              onClick={() => {
                place(null);
                close(null);
              }}
            >
              Clear fire marker
            </button>
          )}
        </>
      )}
      {tool === "signs" && (
        <>
          <p>
            Check which floor locations can see a marked exit and where an
            overhead arrow could help.
          </p>
          <label>
            Viewing range <strong>{reach} m</strong>
            <input
              aria-label="Viewing range"
              type="range"
              min="1"
              max="30"
              value={reach}
              onChange={(e) => setReach(+e.target.value)}
            />
          </label>
        </>
      )}
      {tool === "doors" && (
        <p>
          Preview how far a fully open door reaches and what it could overlap.
          The check uses a 90° swing; it is not a code compliance decision.
        </p>
      )}
      {tool === "doors" && (
        <>
          {" "}
          <label>
            Flag inward swings at this occupancy (people){" "}
            <input
              aria-label="Occupancy threshold"
              type="number"
              min={1}
              max={100000}
              placeholder="People"
              value={threshold}
              onChange={(e) => setLimit(e.target.value)}
            />
          </label>
          {threshold !== "" &&
            (!Number.isInteger(+threshold) ||
              +threshold < 1 ||
              +threshold > 100000) && (
              <p role="alert">Choose a whole number from 1 to 100,000.</p>
            )}
        </>
      )}
      {!reports.length && <p role="status">Checking the plan…</p>}
      {typeof result === "string" && (
        <p role="alert">
          {result} <button onClick={() => reload(retry + 1)}>Retry</button>
        </p>
      )}
      {a && (
        <div className="prior-check">
          A · {typeof a === "string" ? a : summary(a)}
          {typeof a !== "string" && a.mode === "block" && a.closed
            ? " with " + a.closed + " closed"
            : ""}
        </div>
      )}
      {r && (
        <div className="check-result" role="status">
          {prior ? "B · " : ""}
          {summary(r)}
        </div>
      )}
      {r?.mode === "block" && (
        <>
          <p>
            {r.closed
              ? r.closed + " closed. Each exit was tested separately."
              : "Fire marker at " +
                r.center?.map((v) => v.toFixed(2)).join(", ") +
                " m."}
          </p>
          <div className="exit-choices">
            {r.sweep.map((x) => (
              <button
                key={x.id}
                aria-pressed={r.closed === x.id}
                onClick={() => {
                  place(null);
                  close(x.id);
                }}
              >
                Close {x.id} · {x.lost} lost
              </button>
            ))}
          </div>
          {Object.entries(r.rooms).map(([k, v]) => (
            <div className="room-check" key={k}>
              <b>{name(k)}</b>
              <span>
                {v.lost > 0
                  ? v.open
                    ? v.lost + " lose access"
                    : "No route remains"
                  : v.open
                    ? "Route available"
                    : v.zone
                      ? "Inside blocked area"
                      : "Already cut off"}
              </span>
              <small>
                {v.open} reachable · {v.lost} newly cut off · {v.zone} within
                buffer · {v.prior} previously cut off
              </small>
            </div>
          ))}
          {r.to && r.start && (
            <p>
              {(r.after ?? 0) - (r.before ?? 0) > 0.005
                ? "Largest detour from " +
                  name(r.start) +
                  " to " +
                  r.to +
                  ". The walk changes from " +
                  r.before?.toFixed(2) +
                  " m to " +
                  r.after?.toFixed(2) +
                  " m."
                : "The yellow route from " +
                  name(r.start) +
                  " to " +
                  r.to +
                  " stays at " +
                  r.after?.toFixed(2) +
                  " m."}
            </p>
          )}
          <details>
            <summary>How the test works</summary>
            <p>
              Each colored tile is a sampled floor position. A fire marker also
              blocks paths within 0.45 m of its edge for walking clearance. The
              yellow route starts at the remaining sample with the largest
              increase in walking distance. This is a static obstruction test.
              It cannot predict smoke, fire spread or evacuation time.
            </p>
          </details>
        </>
      )}
      {r?.mode === "doors" && (
        <>
          {!r.doors.length && (
            <p>No doors mapped. Add door lines to the plan first.</p>
          )}
          {r.doors.map((d) => (
            <button
              className="door-row"
              key={d.id}
              aria-pressed={selected?.id === d.id}
              onClick={() => highlight(d.id)}
            >
              {name(d.id)}{" "}
              <span>
                {d.unknown
                  ? "Needs details"
                  : flagged(d)
                    ? "Review"
                    : d.missing_spine
                      ? "Width unknown"
                      : "No clash found"}
              </span>
            </button>
          ))}
          {selected && door && (
            <>
              <h3>{door.id}</h3>
              {door.geometry.kind !== "linestring" ||
              door.geometry.coordinates.length !== 2 ? (
                <p>Use a two-point door line to model this swing.</p>
              ) : (
                <>
                  <p className="door-read-guide">
                    The hinge is the fixed pivot. Match its number to the gold
                    markers on the plan. To choose the swing side, look from the
                    hinge toward the other end of the closed door.
                  </p>
                  <label>
                    Fixed end of the door (hinge)
                    <select
                      aria-label="Preview hinge"
                      aria-describedby="preview-hinge-help"
                      value={door.properties.hinge ?? ""}
                      onChange={(e) =>
                        edit({
                          hinge: (e.target.value || null) as Patch["hinge"],
                        })
                      }
                    >
                      <option value="">Unknown</option>
                      <option value="start">End 1</option>
                      <option value="end">End 2</option>
                    </select>
                  </label>
                  <small id="preview-hinge-help" className="review-field-hint">
                    End 1 is the first point of the imported door line; End 2 is
                    the last. Leave it unknown if you can’t confirm the fixed
                    end.
                  </small>
                  <label>
                    Side the door opens toward
                    <select
                      aria-label="Preview swing"
                      aria-describedby="preview-swing-help"
                      value={door.properties.swing_side ?? ""}
                      onChange={(e) =>
                        edit({
                          swing_side: (e.target.value ||
                            null) as Patch["swing_side"],
                        })
                      }
                    >
                      <option value="">Unknown</option>
                      <option value="left">Left</option>
                      <option value="right">Right</option>
                    </select>
                  </label>
                  <small id="preview-swing-help" className="review-field-hint">
                    The shaded arc is the space the door sweeps through as it
                    opens. Preview changes do not replace the saved plan.
                  </small>
                </>
              )}
              {!!selected.hits.length && (
                <p className="clash">
                  Swing overlaps {selected.hits.map(name).join(", ")}.
                </p>
              )}
              {selected.pinches.map((p) => (
                <p className="clash" key={p.id}>
                  {name(p.id)} narrows from {p.original.toFixed(2)} m to{" "}
                  {p.remaining.toFixed(2)} m with the swing area reserved.
                </p>
              ))}
              {selected.missing_spine && (
                <p>Add a corridor centerline to measure the remaining width.</p>
              )}
              {selected.inward && <p>Opens into {name(selected.inward)}.</p>}
              {selected.notes.map((n) => (
                <p className="clash" key={n}>
                  {n}
                </p>
              ))}
              {selected.missing_count && (
                <p>
                  Enter the room occupancy in Plan details to check your
                  threshold.
                </p>
              )}
            </>
          )}
          {Object.keys(patch).length > 0 && (
            <>
              <p>
                Preview only. Saving also includes your current equipment edits.
              </p>
              <button disabled={busy} onClick={() => update({})}>
                Reset door edits
              </button>
              <button
                className="apply-layout"
                disabled={busy}
                onClick={() => save(preview)}
              >
                Save as new revision
              </button>
            </>
          )}
          <p>
            Uses supplied room counts and your threshold. Missing hinge or swing
            details are never guessed.
          </p>
        </>
      )}
      {r?.mode === "signs" && (
        <>
          <p>
            {r.direct} samples see a marked exit directly.{" "}
            {(r.cells?.length ?? 0) - r.reachable} have no walking route and are
            excluded.
          </p>
          {!!r.signs.length && (
            <>
              <button
                className="apply-layout"
                onClick={() => setPropose(!propose)}
              >
                {propose ? "Show without signs" : "Show suggested signs"}
              </button>
              <h3>
                {r.signs.length} suggested ·{" "}
                {propose ? r.remaining : r.reachable - r.direct} samples still
                blind
              </h3>
              {r.signs.map((s, i) => (
                <div key={i} className="room-check">
                  <b>
                    Sign {i + 1} · {name(s.space)}
                  </b>
                  <span>Toward {s.next}</span>
                  <small>
                    {s.point.join(", ")} m · {s.gain} additional samples
                  </small>
                </div>
              ))}
            </>
          )}
          {!r.signs.length && r.remaining > 0 && (
            <p>
              Could not link a sign to an exit at this range. Check the layout.
            </p>
          )}
          <details>
            <summary>How signs are chosen</summary>
            <p>
              Each arrow points to a visible marker closer by walking distance
              to an exit. We favor the largest new visible area at each step,
              testing up to 16 signs. This can miss a smaller solution. Walls,
              closed boundaries and objects block sight. Mapped openings are
              treated as open. The model ignores height, lighting, smoke and
              sign legibility. Arrows are sight lines, not walking paths.
            </p>
          </details>
        </>
      )}
      {!!r?.unsampled?.length && (
        <p>Missing floor samples in {r.unsampled.map(name).join(", ")}.</p>
      )}
      <p className="review-note">
        Planning preview only. Confirm marked exits, site conditions and
        applicable requirements with a qualified reviewer.
      </p>
    </div>
  );
  return {
    active: tool !== "walk",
    panel,
    bar,
    preview,
    place:
      tool === "block"
        ? (p: Point2D) => {
            place(p);
            close(null);
          }
        : undefined,
    overlay,
    hint,
    legend:
      tool === "block"
        ? "Green = reachable · Red = newly cut off · Orange = blocked · Gray = already cut off"
        : tool === "doors"
          ? "Red = conflict · Blue = modeled swing · Gold = selected door"
          : "Green = direct view · Blue = sign link · Red = blind · Gray = no route",
  };
}
