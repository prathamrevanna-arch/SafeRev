import type {
  AgnesRunResponse,
  ApprovalRecord,
  LayoutDocument,
  RuleFinding,
} from "../contracts/schema";
import { ConditionalPanel } from "./ConditionalPanel";
import { lazy, Suspense } from "react";
const PlanViewer = lazy(() => import("./PlanViewer"));
export function Delta({
  before,
  after,
}: {
  before: RuleFinding[];
  after: RuleFinding[];
}) {
  const rows = after.filter(
    (f) =>
      f.status === "FAIL" ||
      f.status === "INDETERMINATE" ||
      before.some(
        (b) => b.finding_key === f.finding_key && b.status === "FAIL",
      ),
  );
  return (
    <div>
      {rows.map((f) => {
        const b = before.find((b) => b.finding_key === f.finding_key);
        const status =
          f.status === "PASS"
            ? "Resolved"
            : f.status === "INDETERMINATE"
              ? "Incomplete"
              : b?.status !== "FAIL"
                ? "New failure"
                : f.measured_value != null &&
                    b.measured_value != null &&
                    f.measured_value < b.measured_value
                  ? "Worsened"
                  : "Remaining";
        return (
          <p key={f.finding_id}>
            {status} · {f.finding_key}{" "}
            {b?.measured_value != null && f.measured_value != null && (
              <span>
                {b.measured_value} → {f.measured_value} {f.unit}
              </span>
            )}
          </p>
        );
      })}
    </div>
  );
}

type Props = {
  agnesResult: AgnesRunResponse;
  approvalRecord: ApprovalRecord | null;
  layout: LayoutDocument | null;
  focus: string;
  highlight: (value: string) => void;
  busy: boolean;
  reviewerNote: string;
  setReviewerNote: (value: string) => void;
  overrideConfirmed: boolean;
  setOverrideConfirmed: (value: boolean) => void;
  setAgnesResult: (value: AgnesRunResponse | null) => void;
  decide: (value: "APPROVED" | "REJECTED") => Promise<void>;
};
export function CandidatePanel({
  agnesResult,
  approvalRecord,
  layout,
  focus,
  highlight,
  busy,
  reviewerNote,
  setReviewerNote,
  overrideConfirmed,
  setOverrideConfirmed,
  setAgnesResult,
  decide,
}: Props) {
  const reviewing = busy || !!approvalRecord || agnesResult.state === "RUNNING";
  const verification = agnesResult.result?.verification;
  const requiresOverride = Boolean(
    verification && verification.status !== "RESOLVED",
  );
  const agnesBeforeFindings = agnesResult.result?.before_findings ?? [];
  const agnesAfterFindings = agnesResult.result?.after_findings ?? [];
  return (
    <Suspense fallback={<p>Opening candidate…</p>}>
      <section
        id="agnes-candidate"
        className="agnes-result agnes-candidate-panel"
        aria-labelledby="agnes-candidate-title"
      >
        <div className="agnes-candidate-heading">
          <div>
            <p className="eyebrow">AGNES / VERIFIED WORKING COPY</p>
            <h2 id="agnes-candidate-title">Proposal and review</h2>
          </div>
          <span
            className={
              verification?.status === "RESOLVED"
                ? "result-badge result-good"
                : verification
                  ? "result-badge result-attention"
                  : "result-badge result-pending"
            }
          >
            {verification?.status ?? "NO VERIFIED CANDIDATE"}
          </span>
        </div>
        <small>
          {agnesResult.seeded_demo
            ? "CURATED VERIFICATION WALKTHROUGH · NOT A LIVE AI RESPONSE"
            : `REPAIR REVIEW${agnesResult.model ? " · " + agnesResult.model : ""}`}{" "}
          · SEPARATE COPY
        </small>
        <p className="candidate-copy-label">
          Compare the saved plan with the proposed copy. Check what changed
          before applying a repair. Applying it saves a new revision.
        </p>
        <div
          className="sr-options"
          role={agnesResult.alternatives?.length ? "group" : undefined}
          aria-label={
            agnesResult.alternatives?.length
              ? "Checked repair options"
              : undefined
          }
        >
          {agnesResult.alternatives?.map((c, i) => (
            <button
              key={c.verification_id}
              disabled={reviewing}
              aria-pressed={verification?.verification_id === c.verification_id}
              onClick={() => {
                setReviewerNote("");
                setAgnesResult({ ...agnesResult, result: c });
                highlight("");
              }}
            >
              Option {i + 1} · {c.proposal?.reason}
            </button>
          ))}
        </div>
        <ConditionalPanel
          key={agnesResult.run_id + ":" + agnesResult.result?.verification_id + ":" + layout?.layout_version_id}
          plan={layout}
          run={agnesResult}
        />
        <h3>
          {verification?.status === "RESOLVED"
            ? "Target resolved on the candidate"
            : verification
              ? "Reviewer attention needed"
              : "No verified candidate"}
        </h3>
        <p>
          {verification?.summary ??
            agnesResult.stop_reason ??
            "Agnes did not return a verified candidate."}
        </p>
        {agnesResult.stop_reason && (
          <p className="agnes-stop-reason">
            Run status: {agnesResult.stop_reason}
          </p>
        )}
        {agnesResult.result?.proposal && (
          <div className="proposal-summary">
            <b>Suggested action</b>
            <p>
              {agnesResult.result.proposal.action.replaceAll("_", " ")} ·{" "}
              {agnesResult.result.proposal.element_id}
            </p>
            <small>
              {agnesResult.result.proposal.reason ??
                "No explanation was returned."}
            </small>
          </div>
        )}
        <div className="agnes-delta">
          <div>
            <b>Before</b>
            <span>
              {
                agnesBeforeFindings.filter((item) => item.status === "FAIL")
                  .length
              }{" "}
              failing checks
            </span>
            <small>{agnesBeforeFindings.length} findings</small>
          </div>
          <div>
            <b>After checking the proposal</b>
            <span>
              {
                agnesAfterFindings.filter((item) => item.status === "FAIL")
                  .length
              }{" "}
              failing checks
            </span>
            <small>{agnesAfterFindings.length} findings</small>
          </div>
        </div>
        {agnesResult.result?.working_copy && (
          <>
            <p className="candidate-copy-label">
              Proposed working copy · original plan unchanged
            </p>
            <PlanViewer
              key={verification?.verification_id}
              layout={agnesResult.result.working_copy}
              earlier={layout ?? undefined}
              baseline={agnesBeforeFindings}
              findings={agnesAfterFindings}
              focus={focus}
              candidate
            />
            <p>
              Overall ·{" "}
              {agnesResult.result.after_assessment?.outcome.replaceAll(
                "_",
                " ",
              )}
            </p>
            <Delta before={agnesBeforeFindings} after={agnesAfterFindings} />
            {verification?.worsened_findings?.map((w) => (
              <p key={w.key}>
                Worsened · {w.key} · {w.before} → {w.after} {w.unit}
              </p>
            ))}
            <details>
              <summary>
                All candidate findings ({agnesAfterFindings.length})
              </summary>
              {agnesAfterFindings.map((item) => (
                <p key={item.finding_id}>
                  <button
                    className="sr-link"
                    onClick={() => highlight(item.finding_key)}
                  >
                    {item.status} · {item.finding_key}
                  </button>{" "}
                  {item.explanation}
                </p>
              ))}
            </details>
          </>
        )}
        {agnesResult.attempts.length > 0 && (
          <details className="attempt-history">
            <summary>
              Candidate checks · {agnesResult.attempts.length} within this Agnes
              request
            </summary>
            <p className="attempt-history-note">
              Agnes may verify several candidate edits during one request. These
              checks are part of this run, not separate requests from you.
            </p>
            <div className="attempt-history-list">
              {agnesResult.attempts.map((attempt) => (
                <article className="attempt-row" key={attempt.attempt_number}>
                  <b>
                    Candidate check {attempt.attempt_number} ·{" "}
                    {attempt.status.replaceAll("_", " ").replaceAll("-", " ")}
                  </b>
                  <p>
                    {attempt.feedback ?? "No additional feedback returned."}
                  </p>
                </article>
              ))}
            </div>
          </details>
        )}
        {verification?.verification_id && (
          <div className="review-decision">
            <label htmlFor="reviewer-note">
              Reviewer note
              <textarea
                id="reviewer-note"
                value={reviewerNote}
                onChange={(event) => setReviewerNote(event.target.value)}
                maxLength={1000}
                rows={2}
                placeholder="Why are you approving or rejecting this proposal?"
                disabled={reviewing}
              />
            </label>
            {requiresOverride && (
              <div className="override-box">
                <p>
                  This proposal did not resolve all checks. An override records
                  a note only. It cannot apply this proposal.
                </p>
                <label>
                  <input
                    type="checkbox"
                    checked={overrideConfirmed}
                    onChange={(event) =>
                      setOverrideConfirmed(event.target.checked)
                    }
                    disabled={reviewing}
                  />{" "}
                  I reviewed the remaining findings and want to record an
                  override.
                </label>
              </div>
            )}
            <div className="decision-buttons">
              <button
                onClick={() => void decide("APPROVED")}
                disabled={
                  reviewing ||
                  !reviewerNote.trim() ||
                  (requiresOverride && !overrideConfirmed)
                }
              >
                {requiresOverride
                  ? "Record override only"
                  : "Approve and apply"}
              </button>
              <button
                onClick={() => void decide("REJECTED")}
                disabled={reviewing || !reviewerNote.trim()}
              >
                Reject candidate
              </button>
            </div>
          </div>
        )}
        {approvalRecord && (
          <p className="approval-record" role="status">
            Decision saved: {approvalRecord.decision} ·{" "}
            {approvalRecord.decided_at}. {approvalRecord.reviewer_note}
          </p>
        )}
        <div className="sr-options">
          <button
            disabled={busy}
            onClick={() => {
              setAgnesResult(null);
              highlight("");
              document
                .querySelector(".plan-panel")
                ?.scrollIntoView({ block: "center" });
            }}
          >
            Return to saved plan
          </button>
          <span>
            {agnesResult.cost_status ?? "Cost unconfirmed"} ·{" "}
            {agnesResult.usage.total_tokens ?? "Unknown"} tokens
          </span>
        </div>
      </section>
    </Suspense>
  );
}
