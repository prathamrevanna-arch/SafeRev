import { lazy, Suspense, useEffect, useRef, useState } from "react";
import type {
  AgnesRunResponse,
  LayoutDocument,
  RepairMove,
  RepairPreview,
  RepairReport,
  SwingSide,
  LayoutElement,
} from "../contracts/schema";
import { api } from "./api";
import "./conditional.css";

const Viewer = lazy(() => import("./PlanViewer"));
type Props = {
  plan: LayoutDocument | null;
  run?: AgnesRunResponse;
  target?: string;
};
const sides: SwingSide[] = ["left", "right"];

function fromReview({ plan, run, target }: Props): RepairPreview | null {
  const key = target ?? run?.result?.verification.target_finding_key;
  if (!plan || !key?.startsWith("EXIT_OBSTRUCTION:")) return null;
  if (plan.elements.some((e) => e.type === "door" && e.properties.ifc_door_operation_issue))
    return null;
  const [, route_id, furniture_id] = key.split(":");
  const missing = plan.elements.filter(
    (e) => e.type === "door" && !e.properties.swing_side,
  );
  if (
    !missing.length ||
    !plan.elements.some((e) => e.id === route_id && e.type === "exit_route") ||
    !plan.elements.some(
      (e) =>
        e.id === furniture_id && e.type === "furniture" && e.properties.movable,
    )
  )
    return null;
  const moves: RepairMove[] = [];
  if (target) {
    // Probe both sides of the route. These translations are hypotheses only.
    const route = plan.elements.find((e) => e.id === route_id)!.geometry;
    const item = plan.elements.find((e) => e.id === furniture_id)!.geometry;
    if (route.kind === "point" || item.kind !== "polygon") return null;
    const path =
      route.kind === "polygon" ? route.coordinates[0] : route.coordinates;
    const extent = (points: number[][], axis: number) => {
      const values = points.map((p) => p[axis]);
      return Math.max(...values) - Math.min(...values);
    };
    const axis = extent(path, 0) >= extent(path, 1) ? 1 : 0;
    const distance = Math.min(
      100,
      Math.max(1, extent(item.coordinates[0], axis) + 0.5),
    );
    for (const sign of [1, -1]) {
      moves.push({
        id: "probe-" + sign,
        dx: axis ? 0 : sign * distance,
        dy: axis ? sign * distance : 0,
        angle_deg: 0,
      });
    }
  }
  for (const option of run ? [run.result, ...(run.alternatives ?? [])] : []) {
    const p = option?.proposal;
    if (
      !option ||
      option.verification.target_finding_key !== key ||
      p?.action !== "move_element" ||
      p.element_id !== furniture_id
    )
      continue;
    const dx = p.dx ?? 0,
      dy = p.dy ?? 0;
    const angle_deg = p.angle_deg ?? 0;
    if (
      angle_deg !== 0 &&
      angle_deg !== 90 &&
      angle_deg !== 180 &&
      angle_deg !== 270
    )
      continue;
    if (
      !moves.some(
        (m) => m.dx === dx && m.dy === dy && m.angle_deg === angle_deg,
      )
    )
      moves.push({ id: option.verification_id, dx, dy, angle_deg });
    if (moves.length === 3) break;
  }
  return moves.length
    ? {
        plan,
        route_id,
        furniture_id,
        moves,
        additional: [
          ...missing.slice(1).map((e) => ({
            door_id: e.id,
            field: "swing_side" as const,
            allowed_values: sides,
            confirmed: false,
            source: "drawing",
          })),
          ...plan.elements
            .filter((e) => e.type === "door" && !e.properties.hinge)
            .map((e) => ({
              door_id: e.id,
              field: "hinge" as const,
              allowed_values: ["start", "end"] as ("start" | "end")[],
              confirmed: false,
              source: "drawing",
            })),
        ],
        detail: {
          door_id: missing[0].id,
          field: "swing_side",
          allowed_values: sides,
          source: "drawing",
          confirmed: false,
        },
      }
    : null;
}

function drawing(
  req: RepairPreview,
  moved: LayoutElement,
  answers: Record<string, string>,
): LayoutDocument {
  return {
    ...req.plan,
    elements: req.plan.elements.map((e) => {
      if (e.type === "door") {
        const properties = { ...e.properties };
        for (const d of [req.detail, ...(req.additional ?? [])]) {
          if (d.door_id === e.id)
            Object.assign(properties, {
              [d.field]: answers[e.id + ":" + d.field],
            });
        }
        return { ...e, properties };
      }
      return e.id === req.furniture_id ? moved : e;
    }),
  };
}

export function ConditionalPanel(props: Props) {
  const [report, setReport] = useState<RepairReport>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState("");
  const [caseIndex, setCaseIndex] = useState(0);
  const [source, setSource] = useState<string>();
  const [changed, setChanged] = useState(false);
  const abort = useRef<AbortController | null>(null);
  useEffect(() => () => abort.current?.abort(), []);
  const current = fromReview(props);
  const blockedDoor = props.plan?.elements.find(
    (e) => e.type === "door" && e.properties.ifc_door_operation_issue,
  );
  const snapshot = JSON.stringify(current);
  async function preview(
    input: RepairPreview | { example: "D2" | "joint" },
    editing = false,
    evidenceId?: string,
  ) {
    if (!editing && !evidenceId)
      setSource("example" in input ? undefined : snapshot);
    setChanged(editing);
    abort.current?.abort();
    const controller = new AbortController();
    abort.current = controller;
    setBusy(true);
    setError("");
    setReport(undefined);
    setSelected("");
    try {
      const next = await api.conditional(
        input,
        controller.signal,
        evidenceId ? report?.fingerprint : undefined,
      );
      if (!controller.signal.aborted) {
        setReport(next);
        if (
          evidenceId &&
          !next.stale &&
          next.candidates.some(
            (c) => c.move.id === evidenceId && c.status !== "NOT_VERIFIED",
          )
        )
          setSelected(evidenceId);
        setChanged(false);
      }
    } catch (e) {
      if (!controller.signal.aborted)
        setError(e instanceof Error ? e.message : "Preview unavailable.");
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  const stale =
    changed || report?.stale || (source !== undefined && source !== snapshot);
  const req = report?.request;
  const details = req ? [req.detail, ...(req.additional ?? [])] : [];
  const detail =
    details.find((d) => d.door_id + ":" + d.field === report?.next_field) ??
    details[0];
  const describe = (answers: Record<string, string>) =>
    Object.entries(answers)
      .map(
        ([k, v]) =>
          k.replace(":swing_side", "").replace(":hinge", " hinge") + " " + v,
      )
      .join(", ");
  function answer(d: typeof detail, value?: string) {
    if (!req || stale) return;
    const updated = {
      ...d,
      confirmed: !!value,
      source: value ? "reviewer" : "unresolved",
      allowed_values: value
        ? [value]
        : d.field === "hinge"
          ? ["start", "end"]
          : sides,
    };
    preview(
      {
        ...req,
        detail: req.detail === d ? updated : req.detail,
        additional: req.additional?.map((x) => (x === d ? updated : x)),
      } as RepairPreview,
      true,
    );
  }
  const active = report?.candidates.find((c) => c.move.id === selected);
  if (props.target && blockedDoor)
    return (
      <section className="conditional">
        <p role="status">
          Door {blockedDoor.id} has an unsupported or conflicting IFC operation.
          Check the source model before using hinged-door repair preview.
        </p>
      </section>
    );
  if (props.target && !current) return null;
  const Container = props.target ? "section" : "details";
  return (
    <Container className="conditional">
      {!props.target && <summary>Check repairs with missing details</summary>}
      {blockedDoor && (
        <p>Door {blockedDoor.id} has an unsupported or conflicting IFC operation. Check the source model before using hinged-door repair preview.</p>
      )}
      {current && (
        <b>
          Unknown swings ·{" "}
          {[current.detail, ...(current.additional ?? [])]
            .filter((d) => d.field === "swing_side")
            .map((d) => d.door_id)
            .join(", ")}
        </b>
      )}
      <p>
        {props.target && "Test two moves across the exit path. "}Preview only.
        No approval or code certification.
      </p>
      <div className="cr-actions">
        {current ? (
          <button disabled={busy} onClick={() => preview(current)}>
            Check Unknown Doors
          </button>
        ) : (
          <span>
            Current review needs a furniture move off an exit route and at least
            one missing swing.
          </span>
        )}
        {!props.target && (
          <>
            <button disabled={busy} onClick={() => preview({ example: "D2" })}>
              Try D2 example
            </button>
            <button
              disabled={busy}
              onClick={() => preview({ example: "joint" })}
            >
              Try two doors
            </button>
          </>
        )}
      </div>
      {stale && (
        <p role="alert">
          Stale evidence. Preview blocked until the updated inputs are verified.
        </p>
      )}
      {busy && <p role="status">Comparing door swings…</p>}
      {error && <p role="alert">{error}</p>}
      {!stale && report && req && detail && (
        <>
          <p>
            <b>
              {req.plan.layout_version_id === "conditional-example"
                ? "Example plan"
                : "Current plan"}{" "}
              · {req.furniture_id}
            </b>{" "}
            / {req.route_id}
          </p>
          {details.map((d) => (
            <p key={d.door_id + d.field}>
              Door {d.door_id} ·{" "}
              {d.confirmed
                ? "Confirmed " +
                  d.allowed_values[0] +
                  (d.field === "hinge" ? " hinge" : " swing")
                : d.field === "hinge"
                  ? "Missing hinge"
                  : "Missing swing direction"}
              {d.confirmed && (
                <button onClick={() => answer(d)}>
                  Reset {d.door_id} {d.field === "hinge" ? "hinge" : "swing"}
                </button>
              )}
            </p>
          ))}
          {report.next_field && (
            <p>
              <b>{report.question}</b> ·{" "}
              {detail.field === "hinge"
                ? "Which endpoint is hinged?"
                : "Which way does it swing from the hinge?"}
            </p>
          )}
          {(report.next_field || detail.confirmed) && (
            <div className="cr-actions">
              {(detail.field === "hinge" ? ["start", "end"] : sides).map(
                (v) => (
                  <button key={v} onClick={() => answer(detail, v)}>
                    {v[0].toUpperCase() + v.slice(1)}
                  </button>
                ),
              )}
              <button onClick={() => answer(detail)}>I don't know</button>
            </div>
          )}
          <small>
            {report.compute.whole_checks > 0 && (
              <>
                {report.compute.whole_checks} inspections run,{" "}
                {report.compute.reused_checks} reused
                <br />
              </>
            )}
            {report.profile_id} · {report.checks.join(" · ")}
          </small>
          {report.candidates.map((c, index) => {
            const label =
              req.plan.layout_version_id === "conditional-example"
                ? c.move.id
                : "Move " + (index + 1);
            const passes = c.cases.filter((t) => t.passed).length;
            return (
              <div key={c.move.id} className="cr-move">
                <b>{label}</b>
                <small className="cr-shift">
                  Δx {c.move.dx.toFixed(2)} m · Δy {c.move.dy.toFixed(2)} m{" "}
                  {c.move.angle_deg ? " · " + c.move.angle_deg + "°" : ""}
                </small>
                <strong data-status={c.status}>
                  {c.status.replaceAll("_", " ")}
                </strong>
                <span>
                  {c.status === "NOT_VERIFIED"
                    ? c.cases.length +
                      " of " +
                      details.reduce((n, d) => n * d.allowed_values.length, 1) +
                      " cases tested"
                    : passes + "/" + c.cases.length + " cases passed"}{" "}
                  · {c.cases.length ? report.checks.length : 0} checks per
                  tested case
                </span>
                {c.interacting.length > 0 && (
                  <small>
                    Interacting details ·{" "}
                    {c.interacting
                      .map((k) =>
                        k
                          .replace(":swing_side", " swing")
                          .replace(":hinge", " hinge"),
                      )
                      .join(" and ")}
                    . One answer alone may leave this move undecided.
                  </small>
                )}
                {Object.entries(c.contrasts).map(([k, [a, b]]) => (
                  <small key={k}>
                    Pass · {describe(c.cases[a].answers)}
                    <br />
                    Fail · {describe(c.cases[b].answers)}
                  </small>
                ))}
                {c.status !== "NOT_VERIFIED" && c.cases.length > 0 && (
                  <button
                    aria-expanded={selected === c.move.id}
                    onClick={() => {
                      if (selected === c.move.id) setSelected("");
                      else preview(req, false, c.move.id);
                      setCaseIndex(0);
                    }}
                  >
                    Evidence · {label}
                  </button>
                )}
                {c.reason && <small>{c.reason}</small>}
              </div>
            );
          })}
          {active && (
            <section className="cr-evidence" aria-label="Paired evidence">
              <h4>
                {req.plan.layout_version_id === "conditional-example"
                  ? active.move.id
                  : "Move " + (report.candidates.indexOf(active) + 1)}{" "}
                · {detail.door_id} highlighted in blue
              </h4>
              <div className="cr-actions">
                {active.cases.map((t, i) => (
                  <button
                    key={i}
                    aria-pressed={caseIndex === i}
                    onClick={() => setCaseIndex(i)}
                  >
                    <b>
                      {details.length === 1
                        ? t.swing_side + " swing"
                        : describe(t.answers)}{" "}
                      · {t.passed ? "Pass" : "Fail"}
                    </b>
                    <span>
                      Before · {t.before.failed.join(", ") || "No failed rules"}
                    </span>
                    <span>
                      After ·{" "}
                      {t.after.failed.join(", ") || "Exit route target cleared"}
                    </span>
                    <span>{t.reasons.join(" · ") || "No new conflicts"}</span>
                  </button>
                ))}
              </div>
              <Suspense fallback="Opening 3D drawing…">
                <Viewer
                  layout={drawing(
                    req,
                    active.cases[caseIndex].moved,
                    active.cases[caseIndex].answers,
                  )}
                  findings={[]}
                  focus={detail.door_id}
                  candidate
                />
              </Suspense>
            </section>
          )}
        </>
      )}
    </Container>
  );
}
