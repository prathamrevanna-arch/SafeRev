import { useState, lazy, Suspense, useRef } from "react";
import type { Study, LayoutDocument, Point2D } from "../contracts/schema";
import { api } from "./api";
const Viewer = lazy(() => import("./PlanViewer"));
type Layer = "travel" | "ext" | "sprinkler";
type Heat = {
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
const units = { heads: "Sprinklers", extinguishers: "Extinguishers" };
export default function StudyPanel({
  plan,
  earlier,
  onSave,
  busy,
}: {
  plan: LayoutDocument;
  earlier?: LayoutDocument;
  onSave: (d: LayoutDocument) => void;
  busy: boolean;
}) {
  const [mirror, copy] = useState(false);
  const [open, toggle] = useState(false);
  const [s, set] = useState<Study>({ ...initial, ...plan.study });
  const [layer, choose] = useState<Layer>("travel");
  const [maps, show] = useState<MapData[]>([]);
  const [loading, wait] = useState(false),
    [error, warn] = useState("");
  const [placing, place] = useState<keyof typeof units | null>(null);
  const serial = useRef(0);
  const baseline = earlier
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
  function edit(p: Partial<Study>) {
    serial.current++;
    set({ ...s, ...p });
    show([]);
    warn("");
    wait(false);
  }
  function add(key: keyof typeof units, pt: Point2D) {
    const points = s[key] ?? [];
    if (points.some((p) => Math.hypot(p[0] - pt[0], p[1] - pt[1]) < 0.01))
      return;
    edit({ [key]: [...points, pt] });
    place(null);
  }
  async function run() {
    const n = ++serial.current;
    wait(true);
    warn("");
    try {
      const current = await api.study({ ...plan, study: s });
      let previous = null;
      try {
        previous = baseline ? await api.study(baseline) : null;
      } catch (e) {
        if (n === serial.current)
          warn("Earlier study unavailable. " + String(e));
      }
      if (n === serial.current)
        show(previous ? [current, previous] : [current]);
    } catch (e) {
      if (n === serial.current) warn(String(e));
    } finally {
      if (n === serial.current) wait(false);
    }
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
  function overlay(m?: MapData): Overlay | undefined {
    if (!m || !m[layer]) return;
    return {
      heat: m[layer],
      lost: m === current ? lost : undefined,
      step: m.step,
      layer,
      hints: m.hints
        .filter((h) => layer === (h.kind === "heads" ? "sprinkler" : "ext"))
        .map((h) => h.point),
      dead: layer === "travel" ? m.dead : null,
    };
  }
  const current = maps[0],
    prior = maps[1];
  const now = current?.[layer],
    then = prior?.[layer];
  const good = new Set(
    then?.cells
      .filter((c) => c[2] !== null && c[2] <= then.limit)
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
  return (
    <details
      className="sr-settings study"
      onToggle={(e) => toggle(e.currentTarget.open)}
    >
      <summary>3D study · walking routes, extinguishers and sprinklers</summary>
      <p>
        Model a 0.90 m passage. The route follows connected sample points.
        Limits are illustrative unless a specific reference is selected.
      </p>
      <div className="sr-options">
        {num("travel", "Exit travel (m)")}
        {num("dead", "Terminal branch (m)")}
      </div>
      {(["extinguishers", "heads"] as const).map((k) => (
        <div className="sr-options" key={k}>
          <label>
            {units[k]}
            <select
              value={
                s[k] === null ? "unknown" : s[k]?.length ? "recorded" : "none"
              }
              onChange={(e) => {
                edit({ [k]: e.target.value === "unknown" ? null : [] });
                place(null);
                choose(k === "heads" ? "sprinkler" : "ext");
              }}
            >
              <option value="unknown">Unknown · skip</option>
              <option value="none">None recorded · evaluate</option>
              {!!s[k]?.length && (
                <option value="recorded">{s[k]?.length} recorded</option>
              )}
            </select>
          </label>
          {s[k] !== null && (
            <>
              <button
                onClick={() => {
                  place(placing === k ? null : k);
                  choose(k === "heads" ? "sprinkler" : "ext");
                }}
              >
                {placing === k ? "Cancel placement" : "Place in 3D"}
              </button>
              {s[k]?.map(([x, y], i) => (
                <button
                  key={i}
                  title="Remove point"
                  onClick={() => edit({ [k]: s[k]?.filter((_, j) => i !== j) })}
                >
                  {i + 1} · {x}, {y} ×
                </button>
              ))}
              {k === "extinguishers" ? (
                <>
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
        </div>
      ))}
      <div className="sr-options">
        <button disabled={loading} onClick={run}>
          {loading ? "Computing routes…" : "Run 3D study"}
        </button>
        <button
          disabled={!current || busy}
          onClick={() => onSave({ ...plan, study: s })}
        >
          Save study as revision
        </button>
        {(
          [
            ["travel", "Exit routes"],
            ["ext", "Extinguisher reach"],
            ["sprinkler", "Ceiling gaps"],
          ] as const
        ).map(([k, label]) => (
          <button
            key={k}
            disabled={
              k !== "travel" &&
              s[k === "ext" ? "extinguishers" : "heads"] === null
            }
            aria-pressed={layer === k}
            onClick={() => {
              choose(k);
              place(null);
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {error && <p role="alert">{error}</p>}
      {placing && (
        <p>Click inside the current plan to mark a point. Drag to orbit.</p>
      )}
      {earlier && (
        <div className="sr-options">
          <label>
            <input
              type="checkbox"
              checked={mirror}
              onChange={(e) => {
                copy(e.target.checked);
                edit({});
              }}
            />
            What if A had the same equipment as B?
          </label>
          <span>
            Both use the same limits. Unknown inventories are skipped.
          </span>
        </div>
      )}
      {open && (
        <Suspense fallback="Loading 3D…">
          <Viewer
            layout={{ ...plan, study: s }}
            earlier={baseline}
            findings={[]}
            overlayData={overlay(current)}
            previousData={overlay(prior)}
            onPlace={placing ? (pt) => add(placing, pt) : undefined}
          />
        </Suspense>
      )}
      {now && (
        <>
          <div className="sr-options">
            <b>
              {now.outside} of {now.cells.length} samples outside limit or
              unreachable
            </b>
            {then && (
              <span>
                Earlier · {then.outside} of {then.cells.length}
              </span>
            )}
            {now.maximum != null && (
              <span>Longest reachable path · {now.maximum.toFixed(2)} m</span>
            )}
            <span>Limit · {now.limit} m</span>
            {now.minimum != null && (
              <span>
                Count lower bound · {now.minimum} at {now.rating}A
              </span>
            )}
          </div>
          <p>
            Grid {current.step} m · Green within limit · Orange near limit · Red
            outside · Purple unreachable or unsprayed · Gold proposed
          </p>
          {then && (
            <p>
              Pink on B · {lost.size} previously covered sample locations now
              outside the limit or unreachable. Only shared coordinates are
              compared.
            </p>
          )}
          {layer === "travel" && (
            <p>
              Terminal branch ·{" "}
              {current.dead === null
                ? "Needs clear corridor spines and exit anchors"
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
          {current.missing_spaces.length > 0 && (
            <p>Incomplete walking area · {current.missing_spaces.join(", ")}</p>
          )}
          {now.conflicts?.map((c) => (
            <p key={c}>{c}</p>
          ))}
          <div className="sr-options">
            {current.hints
              .filter(
                (h) => layer === (h.kind === "heads" ? "sprinkler" : "ext"),
              )
              .map((h, i) => (
                <button key={i} onClick={() => add(h.kind, h.point)}>
                  Try addition {i + 1} · {h.point.join(", ")}
                </button>
              ))}
          </div>
        </>
      )}
    </details>
  );
}
