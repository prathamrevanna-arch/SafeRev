import { useState } from "react";
import type { LayoutDocument, ElementProperties } from "../contracts/schema";
export const defaults = {
  room: "",
  locked: [] as string[],
  access: 0.35,
  max_move: 10,
  zone: "",
  ask: true,
  objective: "",
};
export type Preferences = typeof defaults;
export function PlanDetails({
  plan,
  onSave,
  busy,
  prefs,
  set,
}: {
  plan: LayoutDocument;
  onSave: (plan: LayoutDocument) => void;
  busy: boolean;
  prefs: Preferences;
  set: (p: Preferences) => void;
}) {
  const [draft, update] = useState(plan),
    [spines, setSpines] = useState<Record<string, string>>({}),
    [error, warn] = useState("");
  const edit = (id: string, props: Partial<ElementProperties>) =>
    update((old) => ({
      ...old,
      elements: old.elements.map((e) =>
        e.id === id ? { ...e, properties: { ...e.properties, ...props } } : e,
      ),
    }));
  const spaces = draft.elements.filter((e) =>
    ["room", "corridor", "exit"].includes(e.type),
  );
  const pref = (patch: Partial<Preferences>) => set({ ...prefs, ...patch });
  function save() {
    try {
      const elements = draft.elements.map((e) =>
        e.id in spines
          ? {
              ...e,
              properties: {
                ...e.properties,
                spine: spines[e.id] ? JSON.parse(spines[e.id]) : null,
              },
            }
          : e,
      );
      if (
        elements.some(
          (e) => e.type === "door" && e.properties.connects?.some((v) => !v),
        )
      )
        throw Error("Complete both door references.");
      warn("");
      onSave({ ...draft, elements });
    } catch (e) {
      warn(String(e));
    }
  }
  return (
    <>
      <details className="sr-settings">
        <summary>
          Placement preferences · {prefs.room || "Any room"} · up to{" "}
          {prefs.max_move} m
        </summary>
        <div className="sr-options">
          <label>
            Allowed room
            <select
              value={prefs.room}
              onChange={(e) => pref({ room: e.target.value })}
            >
              <option value="">Any room</option>
              {spaces
                .filter((e) => e.type === "room")
                .map((e) => (
                  <option key={e.id}>{e.id}</option>
                ))}
            </select>
          </label>
          <label>
            Maximum move (m)
            <input
              type="number"
              min=".01"
              step=".1"
              value={prefs.max_move}
              onChange={(e) => pref({ max_move: +e.target.value })}
            />
          </label>
          <label>
            South access space (m)
            <input
              type="number"
              min="0"
              step=".05"
              value={prefs.access}
              onChange={(e) => pref({ access: +e.target.value })}
            />
          </label>
          <label>
            Keep clear (x1,y1,x2,y2)
            <input
              placeholder="Optional metres"
              value={prefs.zone}
              onChange={(e) => pref({ zone: e.target.value })}
            />
          </label>
          {draft.elements
            .filter((e) => e.properties.movable)
            .map((e) => (
              <label key={e.id}>
                <input
                  type="checkbox"
                  checked={prefs.locked.includes(e.id)}
                  onChange={(ev) =>
                    pref({
                      locked: ev.target.checked
                        ? [...prefs.locked, e.id]
                        : prefs.locked.filter((id) => id !== e.id),
                    })
                  }
                />
                Lock {e.id}
              </label>
            ))}
          <label>
            <input
              type="checkbox"
              checked={prefs.ask}
              onChange={(e) => pref({ ask: e.target.checked })}
            />
            Ask Agnes to choose among checked moves
          </label>
          <label>
            Optional preference for Agnes
            <input
              value={prefs.objective}
              onChange={(e) => pref({ objective: e.target.value })}
              placeholder="Prefer the east wall"
            />
          </label>
          <p>
            Search checks moves and quarter turns. Set the front face below
            (default south) and save before searching. Text preferences guide
            ranking only.
          </p>
        </div>
      </details>
      <details className="sr-settings">
        <summary>
          Plan details · door connections, walls, occupancy and movable objects
        </summary>
        {draft.elements.map(({ id, type, geometry, properties: p }) => (
          <div className="sr-options" key={id}>
            <b>{id}</b> {type}
            {type === "door" && (
              <>
                <label>
                  Hinge
                  <select
                    value={p.hinge ?? ""}
                    onChange={(e) =>
                      edit(id, {
                        hinge: (e.target.value ||
                          null) as ElementProperties["hinge"],
                      })
                    }
                  >
                    <option value="">Unknown</option>
                    <option value="start">Start</option>
                    <option value="end">End</option>
                  </select>
                </label>
                <label>
                  Swing from hinge
                  <select
                    value={p.swing_side ?? ""}
                    onChange={(e) =>
                      edit(id, {
                        swing_side: (e.target.value ||
                          null) as ElementProperties["swing_side"],
                      })
                    }
                  >
                    <option value="">Unknown</option>
                    <option value="left">Left</option>
                    <option value="right">Right</option>
                  </select>
                </label>
              </>
            )}
            {["furniture", "equipment"].includes(type) && (
              <label>
                Front face
                <select
                  value={p.front_face ?? "S"}
                  onChange={(e) =>
                    edit(id, {
                      front_face: e.target
                        .value as ElementProperties["front_face"],
                    })
                  }
                >
                  {["N", "E", "S", "W"].map((x) => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
              </label>
            )}
            {type === "door" &&
              [0, 1].map((i) => (
                <label key={i}>
                  {i ? "To" : "From"}
                  <select
                    value={p.connects?.[i] ?? ""}
                    onChange={(e) => {
                      const refs: [string, string] = [
                        ...(p.connects ?? ["", ""]),
                      ];
                      refs[i] = e.target.value;
                      edit(id, { connects: refs });
                    }}
                  >
                    <option value="">Unmapped</option>
                    {spaces.map((s) => (
                      <option key={s.id}>{s.id}</option>
                    ))}
                  </select>
                </label>
              ))}
            {type === "room" && (
              <>
                <label>
                  <input
                    type="checkbox"
                    checked={p.occupiable ?? true}
                    onChange={(e) => edit(id, { occupiable: e.target.checked })}
                  />
                  Occupiable
                </label>
                <label>
                  People
                  <input
                    type="number"
                    min="0"
                    value={p.occupancy_count ?? ""}
                    onChange={(e) =>
                      edit(id, {
                        occupancy_count: e.target.value
                          ? +e.target.value
                          : null,
                      })
                    }
                  />
                </label>
              </>
            )}
            {type === "wall" && geometry.kind === "linestring" && (
              <label>
                Thickness (m)
                <input
                  type="number"
                  min=".01"
                  step=".01"
                  value={p.thickness_m ?? 0.15}
                  onChange={(e) => edit(id, { thickness_m: +e.target.value })}
                />
              </label>
            )}
            {type === "wall" && geometry.kind === "polygon" && (
              <span>Width follows the imported footprint</span>
            )}
            {["furniture", "equipment"].includes(type) && (
              <label>
                <input
                  type="checkbox"
                  checked={p.movable ?? false}
                  onChange={(e) => edit(id, { movable: e.target.checked })}
                />
                Movable
              </label>
            )}
            {type === "corridor" && (
              <label>
                Spine (m)
                <input
                  value={spines[id] ?? (p.spine ? JSON.stringify(p.spine) : "")}
                  placeholder="[[0,1],[4,1]]"
                  onChange={(e) =>
                    setSpines({ ...spines, [id]: e.target.value })
                  }
                />
              </label>
            )}
          </div>
        ))}
        <button className="quiet-button" disabled={busy} onClick={save}>
          Save revision and check
        </button>
        {error && <p role="alert">{error}</p>}
      </details>
    </>
  );
}
