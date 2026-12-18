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
const groups = [
  {
    key: "doors",
    title: "Doors and connections",
    types: ["door"],
    help: "Tell SafeRev which spaces meet at each door and how the door opens.",
  },
  {
    key: "rooms",
    title: "Rooms and occupancy",
    types: ["room"],
    help: "Mark which rooms people can occupy and enter a headcount if known.",
  },
  {
    key: "corridors",
    title: "Corridor walking lines",
    types: ["corridor"],
    help: "Describe the path through a corridor so SafeRev knows where to sample width.",
  },
  {
    key: "walls",
    title: "Wall thickness",
    types: ["wall"],
    help: "Set the thickness of line walls. Polygon walls use their drawn outline.",
  },
  {
    key: "objects",
    title: "Furniture and equipment",
    types: ["furniture", "equipment"],
    help: "Choose which objects may move and which side needs access.",
  },
];
const fieldHelp = (copy: string) => (
  <small className="review-field-hint">{copy}</small>
);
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
  const [selected, select] = useState<Record<string, string>>({});
  const [edited, setEdited] = useState<string[]>([]);
  const touch = (id: string) =>
    setEdited((old) => (old.includes(id) ? old : [...old, id]));
  const edit = (id: string, props: Partial<ElementProperties>) => {
    touch(id);
    update((old) => ({
      ...old,
      elements: old.elements.map((e) =>
        e.id === id ? { ...e, properties: { ...e.properties, ...props } } : e,
      ),
    }));
  };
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
          <span>Placement preferences</span>
          <small>
            {prefs.room || "Any room"} · Up to {prefs.max_move} m
          </small>
        </summary>
        <p className="details-intro">
          Set limits for repair suggestions. These preferences do not change the
          saved plan.
        </p>
        <div className="sr-options settings-fields">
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
            {fieldHelp(
              "The farthest an object can move from its current position.",
            )}
          </label>
          <label>
            Clear space in front (m)
            <input
              type="number"
              min="0"
              step=".05"
              value={prefs.access}
              onChange={(e) => pref({ access: +e.target.value })}
            />
            {fieldHelp(
              "The space to leave open in front of the object. Set its front side under Furniture and equipment.",
            )}
          </label>
          <label>
            Keep-clear rectangle
            <input
              placeholder="Optional metres"
              value={prefs.zone}
              onChange={(e) => pref({ zone: e.target.value })}
            />
            {fieldHelp(
              "Optional: enter two opposite corners as x1, y1, x2, y2 in metres.",
            )}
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
            SafeRev checks proposed moves and 90° turns. Agnes can rank the
            checked options; a text preference cannot override the limits above.
          </p>
        </div>
      </details>
      <details className="sr-settings">
        <summary>
          <span>Plan details</span>
          <small>Doors, rooms, corridors, walls and objects</small>
        </summary>
        <p className="details-intro">
          Correct missing or incorrect plan information here. Pick an element by
          its ID on the drawing. Your edits become a new revision only when you
          save.
        </p>
        <div className="element-groups">
          {groups.map(({ key, title, types, help }) => {
            const elements = draft.elements.filter((el) =>
              types.includes(el.type),
            );
            if (!elements.length) return null;
            const element =
              elements.find((el) => el.id === selected[key]) ?? elements[0];
            const { id, type, geometry, properties: p } = element;
            return (
              <details className="element-group" key={key}>
                <summary>
                  <span>{title}</span>
                  <small>{elements.length}</small>
                </summary>
                <p className="details-intro">{help}</p>
                <div className="sr-options settings-fields">
                  <label>
                    Select element
                    <select
                      value={id}
                      onChange={(e) =>
                        select({ ...selected, [key]: e.target.value })
                      }
                    >
                      {elements.map((el) => (
                        <option value={el.id} key={el.id}>
                          {el.id}
                          {edited.includes(el.id) ? " · edited" : ""}
                        </option>
                      ))}
                    </select>
                  </label>
                  {type === "door" && (
                    <>
                      <label>
                        Fixed end of the door (hinge)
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
                          <option value="start">End 1 · first point</option>
                          <option value="end">End 2 · last point</option>
                        </select>
                        {fieldHelp(
                          "The hinge is the end that stays fixed. Open Exit routes → Door swings to see Ends 1 and 2 on the 3D plan.",
                        )}
                      </label>
                      <label>
                        Side the door opens toward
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
                        {fieldHelp(
                          "Look from the hinge toward the other end of the closed door, then choose left or right. Leave unknown if you can’t tell.",
                        )}
                      </label>
                    </>
                  )}
                  {["furniture", "equipment"].includes(type) && (
                    <label>
                      Side that needs access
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
                          <option value={x} key={x}>
                            {
                              { N: "North", E: "East", S: "South", W: "West" }[
                                x
                              ]
                            }
                          </option>
                        ))}
                      </select>
                      {fieldHelp(
                        "Choose the side people stand on to use or open this object. Repair suggestions keep that side clear.",
                      )}
                    </label>
                  )}
                  {type === "door" &&
                    [0, 1].map((i) => (
                      <label key={i}>
                        {i ? "Space on the other side" : "Space on one side"}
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
                          onChange={(e) =>
                            edit(id, { occupiable: e.target.checked })
                          }
                        />
                        People can occupy this room
                      </label>
                      <label>
                        Expected people (optional)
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
                        onChange={(e) =>
                          edit(id, { thickness_m: +e.target.value })
                        }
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
                        onChange={(e) =>
                          edit(id, { movable: e.target.checked })
                        }
                      />
                      Can move during a repair
                    </label>
                  )}
                  {type === "corridor" && (
                    <label>
                      Walking centerline (metres)
                      <input
                        value={
                          spines[id] ?? (p.spine ? JSON.stringify(p.spine) : "")
                        }
                        placeholder="[[0,1],[4,1]]"
                        onChange={(e) => {
                          touch(id);
                          setSpines({ ...spines, [id]: e.target.value });
                        }}
                      />
                      {fieldHelp(
                        "Enter points along the middle of the walking path in order, for example [[0,1],[4,1]]. SafeRev measures clear width across this line.",
                      )}
                    </label>
                  )}
                </div>
              </details>
            );
          })}
        </div>
        <div className="details-save">
          <button className="quiet-button" disabled={busy} onClick={save}>
            Save revision and check
          </button>
          <span>
            {edited.length
              ? edited.length +
                (edited.length === 1 ? " element edited" : " elements edited")
              : "Edits here do not replace earlier versions."}
          </span>
        </div>
        {error && <p role="alert">{error}</p>}
      </details>
    </>
  );
}
