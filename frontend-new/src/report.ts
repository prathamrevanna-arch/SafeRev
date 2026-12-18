import type {
  RuleFinding,
  ProfileVersion,
  AgnesRunResponse,
} from "../contracts/schema";
import type { StoredLayout, Comparison } from "./api";
interface ReportRevision {
  diff_id: string;
  layout_a_version_id: string;
  layout_b_version_id: string;
  changes: Comparison["changes"];
  impact_trace?: Comparison["impact_trace"];
  created_at: string;
}
interface ReportAgnesRun extends AgnesRunResponse {
  created_at?: string;
}
export function exportReport(
  reportData: Record<string, unknown>,
  savedLayouts: StoredLayout[],
  profiles: ProfileVersion[],
) {
  const projectName =
    typeof reportData.name === "string" ? reportData.name : "SafeRev project";
  const reportFindings = Array.isArray(reportData.findings)
    ? (reportData.findings as RuleFinding[])
    : [];
  const reportRevisions = Array.isArray(reportData.revision_comparisons)
    ? (reportData.revision_comparisons as ReportRevision[])
    : [];
  const reportAgnesRuns = Array.isArray(reportData.agnes_runs)
    ? (reportData.agnes_runs as ReportAgnesRun[])
    : [];
  const approvals = Array.isArray(reportData.approvals)
    ? (reportData.approvals as Array<{
        decision: string;
        adopted_id?: string;
        reviewer_note: string;
        decided_at: string;
      }>)
    : [];
  const profileName =
    profiles.find(
      (item) => item.profile_version_id === reportData.profile_version_id,
    )?.name ?? "Selected review profile";
  const failCount = reportFindings.filter(
    (item) => item.status === "FAIL",
  ).length;
  const pendingCount = reportFindings.filter(
    (item) => item.status === "INDETERMINATE",
  ).length;
  const lines = [
    `SAFEREV PROJECT HISTORY — ${projectName}`,
    "",
    `Report prepared: ${new Date().toLocaleString()}`,
    `Checks used: ${profileName}`,
    "",
    "Selected version " + reportData.selected_version_id,
    "SUMMARY",
    `${savedLayouts.length} saved plan version(s), ${reportRevisions.length} revision comparison(s), and ${reportFindings.length} recorded finding(s).`,
    `${failCount} finding(s) need attention; ${pendingCount} need more information.`,
    "",
    "SAVED PLAN VERSIONS",
  ];
  if (savedLayouts.length) {
    for (const saved of savedLayouts)
      lines.push(
        `- Plan ${saved.version_label}, saved ${new Date(saved.created_at).toLocaleString()} (reference ${saved.layout_version_id.slice(0, 8)}).`,
      );
  } else lines.push("No plan versions have been saved to this project.");
  lines.push("", "CHECK RESULTS");
  if (reportFindings.length) {
    for (const finding of reportFindings) {
      const state =
        finding.status === "FAIL"
          ? "Needs attention"
          : finding.status === "INDETERMINATE"
            ? "Needs information"
            : "Passed";
      const severity = String(finding.severity ?? "").toLowerCase();
      const checkName = finding.rule_id.toLowerCase().replaceAll("_", " ");
      lines.push(
        `${state} — ${checkName}${severity ? ` (${severity} priority)` : ""}.`,
      );
      lines.push(finding.explanation);
      if (
        finding.measured_value !== null &&
        finding.measured_value !== undefined
      ) {
        lines.push(
          `Measured ${finding.measured_value} ${finding.unit}${finding.required_value !== null && finding.required_value !== undefined ? `; the check requires ${finding.required_value} ${finding.unit}` : ""}.`,
        );
      }
      if (finding.affected_elements.length)
        lines.push(
          `Plan elements involved: ${finding.affected_elements.join(", ")}.`,
        );
      lines.push(`Reference: ${finding.finding_key}.`);
      lines.push("");
    }
  } else lines.push("No findings have been recorded yet.", "");
  lines.push("PLAN CHANGES");
  if (reportRevisions.length) {
    for (const revision of reportRevisions) {
      const changes = revision.changes.filter(
        (change) => change.status !== "UNCHANGED",
      );
      lines.push(
        `Comparison saved ${new Date(revision.created_at).toLocaleString()}.`,
      );
      lines.push(
        `Compared earlier plan ${revision.layout_a_version_id.slice(0, 8)} with newer plan ${revision.layout_b_version_id.slice(0, 8)}. ${changes.length} recorded change(s).`,
      );
      if (changes.length) {
        for (const change of changes)
          lines.push(
            `- ${change.status.toLowerCase()}: ${change.element_type} ${change.before_element_id ?? change.after_element_id ?? "plan element"}. ${change.reason}`,
          );
      } else lines.push("No differences were reported between these versions.");
      const impacts = revision.impact_trace?.potentially_affected_rules ?? [];
      if (impacts.length)
        lines.push(
          `Checks that may be affected: ${impacts.map((impact) => `${impact.rule_id.toLowerCase().replaceAll("_", " ")} (${impact.reasons.join("; ")})`).join("; ")}.`,
        );
      lines.push("");
    }
  } else lines.push("No revision comparisons have been saved.", "");
  lines.push("AGNES SUGGESTIONS AND VERIFICATION");
  if (reportAgnesRuns.length) {
    for (const run of reportAgnesRuns) {
      const proposal = run.result?.proposal;
      const verificationResult = run.result?.verification;
      lines.push(
        `${run.seeded_demo ? "Curated verification walkthrough (scripted example)" : "Agnes assistant run"} — ${run.created_at ? new Date(run.created_at).toLocaleString() : "date not recorded"}.`,
      );
      lines.push(`What the review asked Agnes to do: ${run.objective}`);
      if (proposal)
        lines.push(
          `Suggested change: ${proposal.action.replaceAll("_", " ")} for ${proposal.element_id}. ${proposal.reason ?? "No explanation was returned."}`,
        );
      else
        lines.push(
          `No candidate was produced. ${run.stop_reason ?? "The service did not return a proposal."}`,
        );
      if (verificationResult)
        lines.push(
          `Verification result: ${verificationResult.status.replaceAll("_", " ")}. ${verificationResult.summary}`,
        );
      if (run.stop_reason) lines.push(`Run note: ${run.stop_reason}`);
      if (run.seeded_demo)
        lines.push(
          "This is a curated example to demonstrate regression checking; it is not output from a live AI model.",
        );
      if (run.attempts.length)
        lines.push(
          `Agnes checked ${run.attempts.length} candidate edit(s) within this single request:`,
        );
      for (const attempt of run.attempts)
        lines.push(
          `- Candidate check ${attempt.attempt_number}: ${attempt.status.toLowerCase()}${attempt.feedback ? `. ${attempt.feedback}` : ""}`,
        );
      lines.push(
        "See reviewer decisions and adopted version references below.",
        "",
      );
    }
  } else lines.push("No Agnes runs have been recorded for this project.", "");
  lines.push("REVIEWER DECISIONS");
  if (approvals.length)
    for (const approval of approvals)
      lines.push(
        `- ${approval.decision.toLowerCase()} on ${new Date(approval.decided_at).toLocaleString()}: ${approval.reviewer_note} ${approval.adopted_id || "Decision only"}`,
      );
  else lines.push("No reviewer decision has been recorded.");
  lines.push(
    "",
    "ABOUT THESE RESULTS",
    "This report records the checks and project activity saved by SafeRev. These illustrative checks are not a fire-code certification and do not determine that a plan is safe.",
  );
  const url = URL.createObjectURL(
    new Blob([lines.join("\r\n")], { type: "text/plain;charset=utf-8" }),
  );
  const link = document.createElement("a");
  const slug =
    projectName
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "") || "project";
  link.href = url;
  link.download = `saferev-${slug}-history.txt`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function saveJSON(filename: string, value: unknown) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(
    new Blob([JSON.stringify(value, null, 2)], { type: "application/json" }),
  );
  link.download = filename;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}
