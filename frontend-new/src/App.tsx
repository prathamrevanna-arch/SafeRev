import { IfcUpload, prepareIfc } from "./IfcUpload";
import { ConditionalPanel } from "./ConditionalPanel";
import { useRanking } from "./useRanking";
import { CandidatePanel, Delta } from "./CandidatePanel";
import { DxfLayerMapper, mappedDxfLayers } from "./DxfLayerMapper";
import { exportReport, saveJSON } from "./report";
import { useEffect, useRef, useState } from "react";
import type {
  AgnesRunResponse,
  ApprovalRecord,
  DemoScenario,
  LayoutDocument,
  ProfileVersion,
  RuleFinding,
} from "../contracts/schema";
import {
  api,
  ApiError,
  parseLayout,
  type Assessment,
  type Comparison,
  type DxfInspection,
  type ProjectListRecord,
  type ProjectRecord,
  type SavedLayout,
  type StoredLayout,
} from "./api";
import StudyPanel, { type Mode } from "./StudyPanel";
import "./review-guide.css";
import "./review-stage.css";

import { PlanDetails, defaults } from "./PlanDetails";
import SprinklerCanvas from "./SprinklerCanvas";

const storySections = [
  "top",
  "what-it-does",
  "how-it-works",
  "who-benefits",
  "start",
] as const;
type WorkspacePage =
  "projects" | "create" | "opening" | "review" | "add-plans" | "history";
type NoticeKind = "info" | "success" | "error";
type Progress = (message: string) => void;
interface StagedDxf {
  inspection: DxfInspection;
}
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
interface ReviewBundle {
  projectId: string;
  profileId: string;
  savedA: SavedLayout | null;
  savedB: SavedLayout;
  layoutB: LayoutDocument;
  warnings: string[];
  scenarioId?: string;
}

function ReviewBoundary() {
  return (
    <main className="runtime-error">
      <p className="micro-label">SAFEREV / REVIEW DESK</p>
      <h1>The page could not finish loading.</h1>
      <p>
        Refresh the page. Your saved review data remains in the review service.
      </p>
      <button onClick={() => window.location.reload()}>REFRESH PAGE</button>
    </main>
  );
}

export default function App() {
  const [planView, chooseView] = useState<Mode>("faults");
  const [guidance, setGuidance] = useState<HTMLDivElement | null>(null);
  const [focus, highlight] = useState("");
  function goToReviewPart(id: "review-viewport" | "review-results") {
    const target = document.getElementById(id);
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({ block: "start" });
  }
  const [prefs, setPrefs] = useState(defaults);
  const generation = useRef(0);
  const proposalRequest = useRef<AbortController | null>(null);
  const [menu, setMenu] = useState(false);
  const [panelTab, setPanelTab] = useState<"findings" | "changes" | "activity">(
    "findings",
  );
  const [screen, setScreen] = useState<"home" | "workspace">("home");
  const [workspacePage, setWorkspacePage] = useState<WorkspacePage>("projects");
  const [activeSection, setActiveSection] = useState(0);
  const [projectQuery, setProjectQuery] = useState("");
  const [profiles, setProfiles] = useState<ProfileVersion[]>([]);
  const [projects, setProjects] = useState<ProjectListRecord[]>([]);
  const [savedLayouts, setSavedLayouts] = useState<StoredLayout[]>([]);
  const [selectedAId, setSelectedAId] = useState("");
  const [selectedBId, setSelectedBId] = useState("");
  const [selectedSingleId, setSelectedSingleId] = useState("");
  const [newProjectName, setNewProjectName] = useState("New plan review");
  const [existingFindings, setExistingFindings] = useState<RuleFinding[]>([]);
  const [scenarios, setScenarios] = useState<DemoScenario[]>([]);
  const [scenarioId, setScenarioId] = useState("");
  const [profileId, setProfileId] = useState("");
  const [mode, setMode] = useState<"single" | "compare">("single");
  const [sourceMode, setSourceMode] = useState<"json" | "dxf">("json");
  const [singleFile, setSingleFile] = useState<File | null>(null);
  const [fileA, setFileA] = useState<File | null>(null);
  const [fileB, setFileB] = useState<File | null>(null);
  const [dxfAFile, setDxfAFile] = useState<File | null>(null);
  const [dxfBFile, setDxfBFile] = useState<File | null>(null);
  const [dxfA, setDxfA] = useState<StagedDxf | null>(null);
  const [dxfB, setDxfB] = useState<StagedDxf | null>(null);
  const [dxfProjectId, setDxfProjectId] = useState("");
  const [layerMapA, setLayerMapA] = useState<Record<string, string>>({});
  const [layerMapB, setLayerMapB] = useState<Record<string, string>>({});
  const [unitScaleA, setUnitScaleA] = useState("");
  const [unitScaleB, setUnitScaleB] = useState("");
  const [assessment, setAssessment] = useState<Assessment | null>(null);
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [layout, setLayout] = useState<LayoutDocument | null>(null);
  const [projectId, setProjectId] = useState("");
  const [projectRecord, setProjectRecord] = useState<ProjectRecord | null>(
    null,
  );
  const [loadedScenarioId, setLoadedScenarioId] = useState<string | null>(null);
  const [agnesResult, setAgnesResult] = useState<AgnesRunResponse | null>(null);
  const [approvalRecord, setApprovalRecord] = useState<ApprovalRecord | null>(
    null,
  );
  const [reviewerNote, setReviewerNote] = useState("");
  const [overrideConfirmed, setOverrideConfirmed] = useState(false);
  const [reportData, setReportData] = useState<Record<string, unknown> | null>(
    null,
  );
  const [reviewWarnings, setReviewWarnings] = useState<string[]>([]);
  const [notice, setNotice] = useState("");
  const [noticeKind, setNoticeKind] = useState<NoticeKind>("info");
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState("");
  const [connectionBusy, setConnectionBusy] = useState(false);
  const [apiReady, setApiReady] = useState<boolean | null>(null);
  const noticeRef = useRef<HTMLDivElement>(null);
  const findings = (assessment?.findings ?? existingFindings)
    .filter((f) => f.layout_version_id === layout?.layout_version_id)
    .sort((a, b) => Number(b.status === "FAIL") - Number(a.status === "FAIL"));
  const earlier =
    mode === "compare"
      ? savedLayouts.find((x) => x.layout_version_id === selectedAId)?.layout
      : undefined;
  useEffect(() => {
    highlight("");
    chooseView("faults");
    setPrefs(defaults);
  }, [layout?.layout_version_id]);
  function clearReview() {
    generation.current++;
    highlight("");
    setExistingFindings([]);
    setAssessment(null);
    setComparison(null);
    setAgnesResult(null);
    setApprovalRecord(null);
    setLoadedScenarioId(null);
    setReviewerNote("");
    setOverrideConfirmed(false);
  }
  async function activate(id: string) {
    clearReview();
    const serial = generation.current;
    const [saved, current, report, project] = await Promise.all([
      api.layouts(projectId),
      api.findings(projectId, id),
      api.report(projectId, id),
      api.project(projectId),
    ]);
    if (serial !== generation.current) return;
    const item = saved.layouts.find((x) => x.layout_version_id === id);
    if (!item) throw new Error("Saved revision is missing");
    setLayout(item.layout);
    setExistingFindings(current.findings);
    setSavedLayouts(saved.layouts);
    setProjectRecord(project);
    setReportData(report);
    setSelectedSingleId(id);
    setReviewWarnings(item.warnings);
    if (item.version_label === "B") setSelectedBId(id);
    else {
      setMode("single");
      setSelectedAId(id);
    }
    setPanelTab("findings");
  }
  const [draftPlan, setDraftPlan] = useState<LayoutDocument | null>(null);
  const pending =
    draftPlan && draftPlan.layout_version_id === layout?.layout_version_id
      ? draftPlan
      : null;
  useEffect(() => {
    if (pending) {
      proposalRequest.current?.abort();
      setNotice("");
      setAgnesResult(null);
      setApprovalRecord(null);
      setOverrideConfirmed(false);
      setReviewerNote("");
    }
  }, [pending]);

  async function saveChecked(draft: LayoutDocument) {
    const requestId = generation.current;
    if (draft.study) await api.study(draft);
    if (requestId !== generation.current) return;
    const item = await api.upload(
      projectId,
      draft.version_label === "A" ? "A" : "B",
      draft,
    );
    const checked = await api.check(
      projectId,
      item.layout_version_id,
      profileId,
    );
    if (requestId !== generation.current) return;
    await activate(item.layout_version_id);
    if (generation.current !== requestId + 1) return;
    setAssessment(checked);
    return { id: item.layout_version_id, checked };
  }
  async function saveDetails(draft: LayoutDocument) {
    setBusy(true);
    try {
      if (
        await saveChecked(pending ? { ...draft, study: pending.study } : draft)
      )
        showMessage("Saved and checked a new revision.", "success");
    } catch (err) {
      showError(err, "Could not save the revision.");
    } finally {
      setBusy(false);
    }
  }
  const failCount = findings.filter(
    (finding) => finding.status === "FAIL",
  ).length;
  const indeterminateCount = findings.filter(
    (finding) => finding.status === "INDETERMINATE",
  ).length;
  const findingTitle = (finding: RuleFinding) => {
    const subject = finding.finding_key.split(":")[1];
    const name = layout?.elements.find((e) => e.id === subject)?.properties
      .name;
    const area = typeof name === "string" ? name : subject;
    const titles: Record<string, string> = {
      R01: "Drawing scale",
      R02: "Shape check · " + area,
      EXIT_REACHABILITY: "Can everyone reach an exit from " + area + "?",
      CORRIDOR_CLEARANCE: "Clear walking width · " + area,
      EXIT_OBSTRUCTION: "Keep the exit path clear",
      EXT: "Can everyone reach an extinguisher?",
      HEADS: "Sprinkler coverage",
      R05: "Walking distance to an exit",
      R06: "Dead-end corridors",
    };
    return titles[finding.rule_id] ?? finding.rule_id;
  };
  const headingStatus =
    assessment?.outcome === "INVALID_INPUT_BLOCKED"
      ? "Input could not be assessed"
      : failCount
        ? failCount +
          (failCount === 1 ? " issue to review" : " issues to review")
        : assessment?.status === "INDETERMINATE" || indeterminateCount
          ? "Needs reviewer input"
          : assessment?.outcome === "NO_VIOLATIONS_IN_EVALUATED_CHECKS"
            ? "No violations in evaluated checks"
            : assessment || findings.length
              ? "No issues flagged"
              : "Waiting for a plan";
  const availableScenarios = scenarios.filter(
    (scenario) =>
      scenario.supported_flow ===
      (mode === "single" ? "single_plan" : "ab_revision"),
  );
  const currentScenario = scenarios.find(
    (scenario) => scenario.scenario_id === scenarioId,
  );
  const verification = agnesResult?.result?.verification;
  const requiresOverride = Boolean(
    verification && verification.status !== "RESOLVED",
  );

  const showError = (error: unknown, fallback: string) => {
    setNotice(error instanceof Error ? error.message : fallback);
    setNoticeKind("error");
  };
  const showMessage = (message: string, kind: NoticeKind = "info") => {
    setNotice(message);
    setNoticeKind(kind);
  };
  const resetResults = () => {
    setAssessment(null);
    setComparison(null);
    setLayout(null);
    setExistingFindings([]);
    setLoadedScenarioId(null);
    setAgnesResult(null);
    setApprovalRecord(null);
    setReviewerNote("");
    setOverrideConfirmed(false);
    setReportData(null);
    setReviewWarnings([]);
  };
  const resetDxfStage = () => {
    setDxfA(null);
    setDxfB(null);
    setDxfProjectId("");
    setLayerMapA({});
    setLayerMapB({});
    setUnitScaleA("");
    setUnitScaleB("");
  };

  useEffect(() => {
    if (notice && noticeKind === "error") noticeRef.current?.focus();
  }, [notice, noticeKind]);

  const loadConnection = async () => {
    setConnectionBusy(true);
    try {
      const nextProfiles = await api.profiles();
      const [health, nextScenarios, nextProjects] = await Promise.all([
        api.health(),
        api.scenarios(),
        api.projects(),
      ]);
      if (health.status !== "ok")
        throw new ApiError(
          "The review service did not report a healthy status.",
        );
      setProfiles(nextProfiles);
      setScenarios(nextScenarios);
      setProjects(nextProjects);
      setApiReady(true);
      setProfileId((current) =>
        nextProfiles.some((profile) => profile.profile_version_id === current)
          ? current
          : (nextProfiles[0]?.profile_version_id ?? ""),
      );
      setScenarioId((current) =>
        nextScenarios.some(
          (scenario) =>
            scenario.scenario_id === current &&
            scenario.supported_flow ===
              (mode === "single" ? "single_plan" : "ab_revision"),
        )
          ? current
          : (nextScenarios.find(
              (scenario) =>
                scenario.supported_flow ===
                (mode === "single" ? "single_plan" : "ab_revision"),
            )?.scenario_id ?? ""),
      );
      setNotice("");
      setNoticeKind("info");
    } catch (error) {
      setApiReady(false);
      showError(
        error,
        "The review service is unavailable. Check the backend and try again.",
      );
    } finally {
      setConnectionBusy(false);
    }
  };

  useEffect(() => {
    void loadConnection();
  }, []);

  useEffect(() => {
    if (window.location.hash) {
      window.history.replaceState(
        null,
        "",
        window.location.pathname + window.location.search,
      );
      window.scrollTo({ top: 0, behavior: "auto" });
    }
  }, []);

  useEffect(() => {
    if (screen !== "home") return;
    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((entry) => entry.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
        if (visible)
          setActiveSection(
            storySections.indexOf(
              visible.target.id as (typeof storySections)[number],
            ),
          );
      },
      { rootMargin: "-38% 0px -38% 0px", threshold: [0, 0.25, 0.55, 0.8] },
    );
    storySections.forEach((id) => {
      const section = document.getElementById(id);
      if (section) observer.observe(section);
    });
    return () => observer.disconnect();
  }, [screen]);

  const navigate = (next: "home" | "workspace") => {
    setMenu(false);
    setScreen(next);
    if (next === "workspace") setWorkspacePage("projects");
    window.history.replaceState(
      null,
      "",
      window.location.pathname + window.location.search,
    );
    window.scrollTo({ top: 0, behavior: "auto" });
  };

  const jumpToSection = (id: string) => {
    setMenu(false);
    document.getElementById(id)?.scrollIntoView({
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
        ? "auto"
        : "smooth",
    });
  };

  const reloadProjects = async () => {
    const next = await api.projects();
    setProjects(next);
    return next;
  };

  const openProject = async (id: string) => {
    if (!id) {
      clearReview();
      setProjectId("");
      setProjectRecord(null);
      setSavedLayouts([]);
      resetResults();
      setWorkspacePage("projects");
      return;
    }
    setWorkspacePage("opening");
    const serial = ++generation.current;
    setBusy(true);
    setProgress("Opening saved project and its plan history…");
    setNotice("");
    try {
      const [project, saved, report] = await Promise.all([
        api.project(id),
        api.layouts(id),
        api.report(id),
      ]);
      if (serial !== generation.current) return;
      const latestA = [...saved.layouts]
        .reverse()
        .find((item) => item.version_label === "A");
      const latestB = [...saved.layouts]
        .reverse()
        .find((item) => item.version_label === "B");
      const initialLayout = latestB ?? latestA;
      resetResults();
      resetDxfStage();
      setSingleFile(null);
      setFileA(null);
      setFileB(null);
      setDxfAFile(null);
      setDxfBFile(null);
      setProjectId(id);
      setProjectRecord(project);
      setSavedLayouts(saved.layouts);
      setSelectedAId(latestA?.layout_version_id ?? "");
      setSelectedBId(latestB?.layout_version_id ?? "");
      setSelectedSingleId(initialLayout?.layout_version_id ?? "");
      setLayout(initialLayout?.layout ?? null);
      setReportData(report);
      setExistingFindings(
        initialLayout
          ? (await api.findings(id, initialLayout.layout_version_id)).findings
          : [],
      );
      if (project.profile_version_id) setProfileId(project.profile_version_id);
      if (latestA && latestB) setMode("compare");
      else setMode("single");
      setScreen("workspace");
      setWorkspacePage("review");
      window.scrollTo({ top: 0, behavior: "auto" });
      showMessage(
        saved.layouts.length
          ? "Project opened. Choose a plan or revision pair, then run its checks."
          : "Project opened. Add a plan file to begin.",
        "success",
      );
    } catch (error) {
      setWorkspacePage("projects");
      showError(error, "Could not open this project.");
    } finally {
      setBusy(false);
      setProgress("");
    }
  };

  const createProject = async () => {
    if (!newProjectName.trim()) {
      showError(
        new ApiError("Enter a name for this project."),
        "Enter a project name.",
      );
      return;
    }
    if (!profileId) {
      showError(
        new ApiError("Choose a review profile first."),
        "Choose a review profile.",
      );
      return;
    }
    setWorkspacePage("opening");
    setBusy(true);
    setProgress("Creating your project…");
    setNotice("");
    try {
      const created = await api.createProject(newProjectName.trim(), profileId);
      await reloadProjects();
      await openProject(created.project_id);
      setNewProjectName("");
      showMessage(
        "Project created. Add plan A and/or plan B, then run a review.",
        "success",
      );
    } catch (error) {
      setWorkspacePage("create");
      showError(error, "Could not create this project.");
    } finally {
      setBusy(false);
      setProgress("");
    }
  };

  const runSavedReview = async () => {
    if (!projectId || !profileId) {
      showError(
        new ApiError("Open a project and select its review profile first."),
        "Open a project first.",
      );
      return;
    }
    const targetA = savedLayouts.find(
      (item) =>
        item.layout_version_id === selectedAId && item.version_label === "A",
    );
    const targetB = savedLayouts.find(
      (item) =>
        item.layout_version_id === selectedBId && item.version_label === "B",
    );
    const targetSingle = savedLayouts.find(
      (item) => item.layout_version_id === selectedSingleId,
    );
    if (mode === "compare" && (!targetA || !targetB)) {
      showError(
        new ApiError("Choose a saved plan A and plan B before comparing."),
        "Choose both plan versions.",
      );
      return;
    }
    if (mode === "single" && !targetSingle) {
      showError(
        new ApiError("Choose a saved plan version before running checks."),
        "Choose a saved plan.",
      );
      return;
    }
    const serial = ++generation.current;
    setBusy(true);
    setProgress(
      mode === "compare"
        ? "Comparing revisions and checking plan B…"
        : "Running enabled checks on the selected plan…",
    );
    setNotice("");
    setAgnesResult(null);
    setApprovalRecord(null);
    setReviewerNote("");
    setOverrideConfirmed(false);
    try {
      let nextAssessment: Assessment;
      if (mode === "compare" && targetA && targetB) {
        const diff = await api.compare(
          projectId,
          targetA.layout_version_id,
          targetB.layout_version_id,
          profileId,
        );
        if (serial !== generation.current) return;
        setComparison(diff);
        nextAssessment = diff.assessment;
        setLayout(targetB.layout);
      } else if (targetSingle) {
        setComparison(null);
        nextAssessment = await api.check(
          projectId,
          targetSingle.layout_version_id,
          profileId,
        );
        if (serial !== generation.current) return;
        setLayout(targetSingle.layout);
      } else {
        throw new ApiError("Select valid saved plan versions and try again.");
      }
      setProgress("Loading saved findings and project activity…");
      const [report, project, layouts] = await Promise.all([
        api.report(projectId, nextAssessment.layout_version_id),
        api.project(projectId),
        api.layouts(projectId),
      ]);
      if (serial !== generation.current) return;
      const actualFindings = nextAssessment.findings;
      setAssessment({ ...nextAssessment, findings: actualFindings });
      setExistingFindings(actualFindings);
      setProjectRecord(project);
      setSavedLayouts(layouts.layouts);
      setReportData(report);
      await reloadProjects();
      setNotice("");
    } catch (error) {
      showError(error, "The saved plan review did not complete.");
    } finally {
      setBusy(false);
      setProgress("");
    }
  };

  const changeMode = (nextMode: "single" | "compare") => {
    if (nextMode === mode) return;
    clearReview();
    setLayout(
      savedLayouts.find(
        (it) =>
          it.layout_version_id ===
          (nextMode === "single" ? selectedSingleId : selectedBId),
      )?.layout ?? null,
    );
    setMode(nextMode);
    const flow = nextMode === "single" ? "single_plan" : "ab_revision";
    const first = scenarios.find(
      (scenario) => scenario.supported_flow === flow,
    );
    if (first) setScenarioId(first.scenario_id);
    resetDxfStage();
    setAssessment(null);
    setComparison(null);
    setAgnesResult(null);
    setNotice("");
    setNoticeKind("info");
  };

  const changeSource = (nextSource: "json" | "dxf") => {
    if (nextSource === sourceMode) return;
    setSourceMode(nextSource);
    setSingleFile(null);
    setFileA(null);
    setFileB(null);
    setDxfAFile(null);
    setDxfBFile(null);
    resetDxfStage();
    setAssessment(null);
    setComparison(null);
    setAgnesResult(null);
    setNotice("");
    setNoticeKind("info");
  };

  const runReview = async (
    prepare: (setStep: Progress) => Promise<ReviewBundle>,
  ) => {
    setBusy(true);
    setProgress("Preparing plan review…");
    setNotice("");
    setNoticeKind("info");
    resetResults();
    try {
      const bundle = await prepare(setProgress);
      setProgress("Confirming the saved project and plan versions…");
      const savedProject = await api.project(bundle.projectId);
      if (
        savedProject.profile_version_id &&
        savedProject.profile_version_id !== bundle.profileId
      ) {
        throw new ApiError(
          "The saved project profile does not match the selected review profile.",
        );
      }
      if (
        savedProject.layout_b_version_id &&
        savedProject.layout_b_version_id !== bundle.savedB.layout_version_id
      ) {
        throw new ApiError(
          "The backend returned a different saved plan B version. Review stopped before assessment.",
        );
      }
      if (
        bundle.savedA &&
        savedProject.layout_a_version_id &&
        savedProject.layout_a_version_id !== bundle.savedA.layout_version_id
      ) {
        throw new ApiError(
          "The backend returned a different saved plan A version. Review stopped before comparison.",
        );
      }
      setProjectId(bundle.projectId);
      setProfileId(bundle.profileId);
      setLoadedScenarioId(bundle.scenarioId ?? null);
      setProjectRecord(savedProject);
      setReviewWarnings([
        ...new Set([...bundle.warnings, ...(bundle.layoutB.warnings ?? [])]),
      ]);
      if (bundle.savedA) {
        setProgress("Comparing plan A with plan B and checking plan B…");
        const result = await api.compareSavedLayouts(
          bundle.savedA.layout_version_id,
          bundle.savedB.layout_version_id,
          bundle.profileId,
        );
        setProgress("Loading the findings saved with that comparison…");
        const currentFindings = result.assessment.findings;
        setComparison(result);
        setAssessment({ ...result.assessment, findings: currentFindings });
      } else {
        setProgress("Running enabled checks on the saved plan…");
        const result = await api.check(
          bundle.projectId,
          bundle.savedB.layout_version_id,
          bundle.profileId,
        );
        setProgress("Loading the findings saved with that assessment…");
        setAssessment({ ...result, findings: result.findings });
      }
      setLayout({
        ...bundle.layoutB,
        layout_version_id: bundle.savedB.layout_version_id,
        version_label: "B",
      });
      setScreen("workspace");
      setWorkspacePage("review");
      window.scrollTo({ top: 0, behavior: "auto" });
      setSelectedSingleId(bundle.savedB.layout_version_id);
      setSelectedBId(bundle.savedB.layout_version_id);
      if (bundle.savedA) setSelectedAId(bundle.savedA.layout_version_id);
      const [latestLayouts, latestReport, latestProjects] = await Promise.all([
        api.layouts(bundle.projectId),
        api.report(bundle.projectId),
        reloadProjects(),
      ]);
      setSavedLayouts(latestLayouts.layouts);
      setReportData(latestReport);
      setProjects(latestProjects);
      setNotice("");
    } catch (error) {
      showError(
        error,
        "The plan review did not complete. Check the selected files and try again.",
      );
    } finally {
      setBusy(false);
      setProgress("");
    }
  };

  const loadSample = () =>
    runReview(async (setStep) => {
      if (!scenarioId) throw new ApiError("Choose a sample scenario first.");
      const selected = scenarios.find(
        (scenario) => scenario.scenario_id === scenarioId,
      );
      if (!selected)
        throw new ApiError(
          "That sample scenario is no longer available. Reload the service data.",
        );
      if (
        selected.supported_flow !==
        (mode === "single" ? "single_plan" : "ab_revision")
      ) {
        throw new ApiError(
          "This sample does not support the selected review mode. Choose a matching sample.",
        );
      }
      setStep("Loading the selected sample from the backend…");
      const sample = await api.scenario(scenarioId);
      if (mode === "compare" && !sample.layout_a)
        throw new ApiError(
          "This sample has no earlier plan A. Choose a sample that supports A/B comparison.",
        );
      setStep("Creating a project for " + sample.title + "…");
      const project = await api.createProject(
        "SafeRev sample — " + sample.title,
        sample.profile_version_id,
      );
      let savedA: SavedLayout | null = null;
      const warnings: string[] = [];
      if (sample.layout_a) {
        setStep("Saving earlier plan A…");
        savedA = await api.upload(project.project_id, "A", sample.layout_a);
        warnings.push(...savedA.warnings);
      }
      setStep("Saving current plan B…");
      const savedB = await api.upload(project.project_id, "B", sample.layout_b);
      warnings.push(...savedB.warnings);
      return {
        projectId: project.project_id,
        profileId: sample.profile_version_id,
        savedA,
        savedB,
        layoutB: sample.layout_b,
        warnings,
        scenarioId,
      };
    });

  const loadJsonFiles = () =>
    runReview(async (setStep) => {
      let parsedA: LayoutDocument | null = null;
      let parsedB: LayoutDocument;
      if (mode === "compare") {
        if (!fileA || !fileB)
          throw new ApiError(
            "Choose both the earlier plan A and current plan B JSON files.",
          );
        setStep("Reading plan A and plan B JSON files…");
        [parsedA, parsedB] = await Promise.all([
          parseLayout(fileA, "A"),
          parseLayout(fileB, "B"),
        ]);
      } else {
        if (!singleFile)
          throw new ApiError("Choose a SafeRev plan JSON file first.");
        setStep("Reading the current plan JSON file…");
        parsedB = await parseLayout(singleFile, "B");
      }
      if (!profileId)
        throw new ApiError(
          "The backend has not provided a review profile yet.",
        );
      if (!projectId)
        throw new ApiError("Create or open a project before adding plans.");
      if (
        projectRecord?.profile_version_id &&
        projectRecord.profile_version_id !== profileId
      )
        throw new ApiError(
          "This project uses a different review profile. Open a new project to change profiles.",
        );
      setStep("Saving plan versions to the selected project…");
      let savedA: SavedLayout | null = null;
      const warnings: string[] = [];
      if (parsedA) {
        setStep("Saving earlier plan A…");
        savedA = await api.upload(projectId, "A", parsedA);
        warnings.push(...savedA.warnings);
      }
      setStep("Saving current plan B…");
      const savedB = await api.upload(projectId, "B", parsedB);
      warnings.push(...savedB.warnings);
      return {
        projectId,
        profileId,
        savedA,
        savedB,
        layoutB: parsedB,
        warnings,
      };
    });

  const inspectDxfFiles = async () => {
    if (!apiReady) {
      showError(
        new ApiError("Connect to the review service before inspecting a DXF."),
        "The review service is unavailable.",
      );
      return;
    }
    if (!profileId) {
      showError(
        new ApiError("The backend has not provided a review profile yet."),
        "Choose a review profile.",
      );
      return;
    }
    if (mode === "single" && !dxfBFile) {
      showError(
        new ApiError("Choose the current plan B DXF file first."),
        "Choose a DXF file.",
      );
      return;
    }
    if (mode === "compare" && (!dxfAFile || !dxfBFile)) {
      showError(
        new ApiError(
          "Choose both the earlier plan A and current plan B DXF files.",
        ),
        "Choose both DXF files.",
      );
      return;
    }
    if (!projectId) {
      showError(
        new ApiError("Create or open a project before inspecting a DXF."),
        "Open a project first.",
      );
      return;
    }
    if (
      projectRecord?.profile_version_id &&
      projectRecord.profile_version_id !== profileId
    ) {
      showError(
        new ApiError("This project uses a different review profile."),
        "Open a project with the selected profile.",
      );
      return;
    }
    setBusy(true);
    setProgress("Inspecting drawing layers in the selected project…");
    setNotice("");
    setNoticeKind("info");
    setDxfA(null);
    setDxfB(null);
    setLayerMapA({});
    setLayerMapB({});
    try {
      setDxfProjectId(projectId);
      if (mode === "compare" && dxfAFile) {
        setProgress("Inspecting earlier plan A…");
        const inspectionA = await api.inspectDxf(projectId, dxfAFile);
        setDxfA({ inspection: inspectionA });
        setLayerMapA(
          Object.fromEntries(
            inspectionA.layers.map((layer) => [layer.name, ""]),
          ),
        );
      }
      if (dxfBFile) {
        setProgress("Inspecting current plan B…");
        const inspectionB = await api.inspectDxf(projectId, dxfBFile);
        setDxfB({ inspection: inspectionB });
        setLayerMapB(
          Object.fromEntries(
            inspectionB.layers.map((layer) => [layer.name, ""]),
          ),
        );
      }
      showMessage(
        "Inspection is ready. Map each supported layer and confirm the drawing scale before import.",
        "success",
      );
    } catch (error) {
      setDxfA(null);
      setDxfB(null);
      setDxfProjectId("");
      showError(
        error,
        "The DXF file could not be inspected. Choose another file or try again.",
      );
    } finally {
      setBusy(false);
      setProgress("");
    }
  };

  const importDxfReview = () =>
    runReview(async (setStep) => {
      if (!dxfProjectId || !dxfB)
        throw new ApiError(
          "Inspect the current plan B DXF before importing it.",
        );
      if (mode === "compare" && !dxfA)
        throw new ApiError(
          "Inspect the earlier plan A DXF before importing it.",
        );
      if (!profileId)
        throw new ApiError("Choose a review profile before importing the DXF.");
      const validate = (
        stage: StagedDxf,
        mapping: Record<string, string>,
        scaleText: string,
        label: string,
      ) => {
        const missing = stage.inspection.layers.filter(
          (layer) => layer.requires_mapping && !mapping[layer.name],
        );
        if (missing.length)
          throw new ApiError(
            label +
              " still has unmapped layers: " +
              missing.map((layer) => layer.name).join(", ") +
              ".",
          );
        const scale = scaleText.trim()
          ? Number(scaleText)
          : (stage.inspection.meters_per_unit ?? undefined);
        if (scale !== undefined && (!Number.isFinite(scale) || scale <= 0))
          throw new ApiError(
            label + " needs a positive scale in meters per drawing unit.",
          );
        if (scale === undefined)
          throw new ApiError(
            label +
              " has unknown units. Enter its scale in meters per drawing unit.",
          );
        return { layerMap: mappedDxfLayers(stage, mapping), scale };
      };
      const aConfig =
        mode === "compare" && dxfA
          ? validate(dxfA, layerMapA, unitScaleA, "Plan A")
          : null;
      const bConfig = validate(dxfB, layerMapB, unitScaleB, "Plan B");
      const warnings: string[] = [...dxfB.inspection.warnings];
      try {
        let importedA: Awaited<ReturnType<typeof api.importDxf>> | null = null;
        if (dxfA && aConfig) {
          setStep("Importing mapped plan A geometry…");
          importedA = await api.importDxf(
            dxfProjectId,
            dxfA.inspection.temp_file_id,
            "A",
            aConfig.layerMap,
            aConfig.scale,
          );
          warnings.push(...dxfA.inspection.warnings, ...importedA.warnings);
        }
        setStep("Importing mapped plan B geometry…");
        const importedB = await api.importDxf(
          dxfProjectId,
          dxfB.inspection.temp_file_id,
          "B",
          bConfig.layerMap,
          bConfig.scale,
        );
        warnings.push(...importedB.warnings);
        const savedA: SavedLayout | null = importedA
          ? {
              layout_version_id: importedA.layout_version_id,
              version_label: "A",
              warnings: importedA.warnings,
            }
          : null;
        const savedB: SavedLayout = {
          layout_version_id: importedB.layout_version_id,
          version_label: "B",
          warnings: importedB.warnings,
        };
        return {
          projectId: dxfProjectId,
          profileId,
          savedA,
          savedB,
          layoutB: importedB.layout,
          warnings,
        };
      } catch (error) {
        setDxfA(null);
        setDxfB(null);
        setDxfProjectId("");
        throw new ApiError(
          "The staged DXF import did not finish. Inspect the file or files again, then retry. " +
            (error instanceof Error ? error.message : ""),
          error instanceof ApiError ? error.status : 0,
        );
      }
    });

  const askAgnes = async (finding: RuleFinding) => {
    if (!layout || finding.status !== "FAIL" || !profileId) return;
    setBusy(true);
    setProgress(
      "Agnes is preparing a candidate and the backend is verifying it…",
    );
    setNotice("");
    setNoticeKind("info");
    setAgnesResult(null);
    setApprovalRecord(null);
    setReviewerNote("");
    setOverrideConfirmed(false);
    try {
      const controller = new AbortController();
      proposalRequest.current = controller;

      const box = prefs.zone.split(",").map(Number);
      if (
        prefs.zone &&
        (box.length !== 4 ||
          !box.every(Number.isFinite) ||
          box[0] >= box[2] ||
          box[1] >= box[3])
      )
        throw new ApiError("Enter an ordered rectangle x1,y1,x2,y2.");
      let planId = layout.layout_version_id;
      if (pending) {
        setProgress("Saving equipment and checking the updated plan...");
        const saved = await saveChecked(pending);
        if (!saved || controller.signal.aborted) return;
        planId = saved.id;
        if (
          !saved.checked.findings.some(
            (row) =>
              row.finding_key === finding.finding_key && row.status === "FAIL",
          )
        ) {
          showMessage(
            "Saved the updated plan. This issue is no longer flagged.",
          );
          return;
        }
        setProgress("Checking placements against your updated plan...");
      }
      const serial = generation.current;
      const body = {
        preferences: {
          room: prefs.room || null,
          locked: prefs.locked,
          max_move: prefs.max_move,
          access: prefs.access,
          excluded: prefs.zone ? [box] : [],
        },
        ask_provider: prefs.ask,
        layout_version_id: planId,
        target_finding_key: finding.finding_key,
        objective:
          prefs.objective ||
          "Suggest a practical change that addresses this issue without creating another failing check.",
        profile_version_id: profileId,
        ...(loadedScenarioId === "scn-10-regression"
          ? { demo_seed: "scn-10-regression" as const }
          : {}),
      };
      const response = await api.agnes(body, controller.signal);
      const report = await api.report(projectId, planId);
      if (serial !== generation.current || controller.signal.aborted) return;
      setAgnesResult(response);
      setReportData(report);
      setPanelTab("findings");
      setProgress("");
    } catch (error) {
      if (proposalRequest.current?.signal.aborted)
        showMessage(
          "Stopped waiting. The server may finish this request in Activity.",
        );
      else showError(error, "Agnes could not prepare a verified proposal.");
    } finally {
      setBusy(false);
      setProgress("");
    }
  };

  useRanking(
    projectId,
    layout?.layout_version_id,
    agnesResult,
    setAgnesResult,
    setReportData,
  );

  const decide = async (decision: "APPROVED" | "REJECTED") => {
    const verificationId = verification?.verification_id;
    if (!verificationId) return;
    if (!reviewerNote.trim()) {
      showError(
        new ApiError(
          "Add a short reviewer note before recording this decision.",
        ),
        "Add a reviewer note.",
      );
      return;
    }
    if (decision === "APPROVED" && requiresOverride && !overrideConfirmed) {
      showError(
        new ApiError(
          "Confirm the override checkbox before approving a proposal that did not resolve all checks.",
        ),
        "Confirm the override before approving.",
      );
      return;
    }
    setBusy(true);
    setProgress("Recording the human review decision…");
    setNotice("");
    setNoticeKind("info");
    try {
      const record = await api.approve(
        verificationId,
        decision,
        reviewerNote.trim(),
      );
      if (record.adopted_id) {
        await activate(record.adopted_id);
        showMessage(
          "Applied to a new version. Remaining findings are shown for the accepted plan.",
          "success",
        );
        document
          .querySelector(".plan-panel")
          ?.scrollIntoView({ block: "center" });
        return;
      }
      setApprovalRecord(record);
      setReportData(await api.report(projectId, layout?.layout_version_id));
      showMessage(
        "Decision recorded by the backend: " + record.decision + ".",
        "success",
      );
    } catch (error) {
      showError(error, "The review decision could not be recorded.");
    } finally {
      setBusy(false);
      setProgress("");
    }
  };

  const downloadReport = async (proof = false) => {
    try {
      const [data, saved] = await Promise.all([
        api.report(projectId, layout?.layout_version_id),
        api.layouts(projectId),
      ]);
      setReportData({ ...data });
      const fields = ["agnes_runs", "approvals", "revision_comparisons"];
      for (
        let offset = 20;
        fields.some((k) => (data[k] as unknown[]).length === offset);
        offset += 20
      ) {
        const page = await api.report(
          projectId,
          layout?.layout_version_id,
          offset,
        );
        for (const k of fields)
          data[k] = [...(data[k] as unknown[]), ...(page[k] as unknown[])];
      }
      if (proof)
        saveJSON("SafeRev-review.json", {
          format: "SafeRev evidence v1",
          current: layout?.layout_version_id,
          earlier: earlier?.layout_version_id,
          profiles,
          revisions: saved.layouts,
          history: data,
        });
      else exportReport(data, saved.layouts, profiles);
    } catch (e) {
      showError(e, "Could not refresh project history.");
    }
  };
  const updateMap = (side: "A" | "B", name: string, value: string) => {
    const update = side === "A" ? setLayerMapA : setLayerMapB;
    update((current) => ({ ...current, [name]: value }));
  };

  const savedAOptions = savedLayouts.filter(
    (item) => item.version_label === "A",
  );
  const savedBOptions = savedLayouts.filter(
    (item) => item.version_label === "B",
  );
  const revisionHistory = Array.isArray(reportData?.revision_comparisons)
    ? (reportData.revision_comparisons as ReportRevision[])
    : [];
  const agnesHistory = Array.isArray(reportData?.agnes_runs)
    ? (reportData.agnes_runs as ReportAgnesRun[])
    : [];
  const matchingProjects = projects.filter((project) =>
    project.name.toLowerCase().includes(projectQuery.trim().toLowerCase()),
  );
  const visibleProjects = projectQuery.trim()
    ? matchingProjects
    : matchingProjects.slice(0, 8);

  const showSavedVersion = async (id: string) => {
    clearReview();
    const serial = generation.current;
    setSelectedSingleId(id);
    const selected = savedLayouts.find((item) => item.layout_version_id === id);
    setLayout(selected?.layout ?? null);
    setAssessment(null);
    setComparison(null);
    setAgnesResult(null);
    setExistingFindings([]);
    if (!id || !projectId) return;
    try {
      const rows = await api.findings(projectId, id);
      if (generation.current === serial) setExistingFindings(rows.findings);
    } catch (error) {
      showError(error, "Could not load findings for this plan version.");
    }
  };

  const chooseRevisionPair = async (aId: string, bId: string) => {
    clearReview();
    const serial = generation.current;
    setMode("compare");
    setSelectedAId(aId);
    setSelectedBId(bId);
    const selected = savedLayouts.find(
      (item) => item.layout_version_id === bId,
    );
    setLayout(selected?.layout ?? null);
    setAssessment(null);
    setComparison(null);
    setAgnesResult(null);
    setExistingFindings([]);
    if (projectId) {
      try {
        const rows = await api.findings(projectId, bId);
        if (generation.current === serial) setExistingFindings(rows.findings);
      } catch (error) {
        showError(error, "Could not load findings for this plan version.");
      }
    }
    setPanelTab("changes");
  };

  const agnesPanel = agnesResult && (
    <CandidatePanel
      {...{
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
      }}
    />
  );
  return (
    <>
      {screen === "home" ? (
        <>
          <SprinklerCanvas />
          <a className="skip-link" href="#top">
            Skip to content
          </a>
          <div className="corner corner-tl">S</div>
          <div className="corner corner-tr">R</div>
          <header className="app-nav story-nav">
            <button
              className="brand-mark"
              onClick={() => navigate("home")}
              aria-label="SafeRev home"
            >
              <span>&gt;&lt;</span>
              <b>SAFEREV</b>
            </button>
            <nav className="story-progress" aria-label="Page sections">
              {storySections.map((id, index) => (
                <button
                  key={id}
                  className={activeSection === index ? "progress-active" : ""}
                  aria-label={`Go to section ${index + 1}`}
                  aria-current={
                    activeSection === index ? "location" : undefined
                  }
                  onClick={() => jumpToSection(id)}
                >
                  <i />
                  {String(index + 1).padStart(2, "0")}
                </button>
              ))}
            </nav>
            <div className="story-nav-actions">
              <span
                className={apiReady ? "connection connected" : "connection"}
              >
                <i aria-hidden="true" />{" "}
                {apiReady
                  ? "Service connected"
                  : apiReady === false
                    ? "Service unavailable"
                    : "Connecting"}
              </span>
              <button
                className="menu-button"
                aria-expanded={menu}
                aria-controls="explore-menu"
                onClick={() => setMenu((current) => !current)}
              >
                Explore <span>{menu ? "−" : "+"}</span>
              </button>
            </div>
          </header>
          {menu && (
            <aside
              className="explore-menu"
              id="explore-menu"
              aria-label="Explore SafeRev"
            >
              <div className="menu-intro">
                <b>What do you need to do?</b>
                <p>
                  Start a review, create a project, or return to your saved
                  projects.
                </p>
              </div>
              <button onClick={() => navigate("workspace")}>
                Choose or open a project <span>↗</span>
              </button>
              <button
                onClick={() => {
                  setMenu(false);
                  setScreen("workspace");
                  setWorkspacePage("create");
                  window.history.replaceState(
                    null,
                    "",
                    window.location.pathname + window.location.search,
                  );
                  window.scrollTo({ top: 0, behavior: "auto" });
                }}
              >
                Create a new project <span>+</span>
              </button>
            </aside>
          )}
          <main className="story-screen">
            <section
              className="story-section story-hero"
              id="top"
              aria-labelledby="hero-title"
            >
              <div className="story-index">
                <span>SEC-00 / OVERVIEW</span>
                <span>FIRE PLAN REVISION REVIEW</span>
              </div>
              <div className="hero-content">
                <p className="eyebrow">PLANS CHANGE. REVIEWS SHOULD KEEP UP.</p>
                <h1 id="hero-title">
                  SAFEREV<span>.</span>
                </h1>
                <p className="hero-brand-line">Plan revisions, understood.</p>
                <p>
                  See what changed, which checks it affects, and what needs a
                  person to decide.
                </p>
                <div className="hero-scroll-hint">
                  <span className="scroll-line" />
                  Scroll to explore
                </div>
              </div>
              <div className="hero-side-note">
                <span>AGNES / AI PLAN ASSISTANT</span>
                <b>
                  Propose.
                  <br />
                  Verify.
                  <br />
                  Review.
                </b>
                <small>Humans stay in control of every decision.</small>
              </div>
            </section>
            <section
              className="story-section"
              id="what-it-does"
              aria-labelledby="what-title"
            >
              <div className="story-index">
                <span>SEC-01 / THE IDEA</span>
                <span>01</span>
              </div>
              <div className="story-split">
                <div>
                  <p className="eyebrow">WHAT SAFEREV DOES</p>
                  <h2 id="what-title">
                    A clearer view
                    <br />
                    of every revision.
                  </h2>
                </div>
                <div className="story-body">
                  <p className="story-lede">
                    Review one plan or compare an earlier plan with its
                    revision.
                  </p>
                  <p>
                    SafeRev checks saved geometry against the selected review
                    profile and brings measurements, evidence and detected
                    changes into one workspace.
                  </p>
                  <div className="story-facts">
                    <div>
                      <b>01</b>
                      <span>Save versions</span>
                    </div>
                    <div>
                      <b>02</b>
                      <span>Run checks</span>
                    </div>
                    <div>
                      <b>03</b>
                      <span>Trace changes</span>
                    </div>
                  </div>
                </div>
              </div>
            </section>
            <section
              className="story-section agnes-story"
              id="how-it-works"
              aria-labelledby="agnes-story-title"
            >
              <div className="story-index">
                <span>SEC-02 / THE ASSISTANT</span>
                <span>02</span>
              </div>
              <div className="agnes-story-grid">
                <div className="agnes-orbit-art" aria-hidden="true">
                  <span className="orbit-ring ring-a" />
                  <span className="orbit-ring ring-b" />
                  <span className="orbit-ring ring-c" />
                  <span className="agnes-core">A</span>
                  <span className="orbit-point point-a">01</span>
                  <span className="orbit-point point-b">02</span>
                </div>
                <div className="agnes-story-copy">
                  <p className="eyebrow">AI PLAN ASSISTANT / HUMAN REVIEW</p>
                  <h2 id="agnes-story-title">Meet Agnes.</h2>
                  <p className="story-lede">
                    Agnes is the working partner at the centre of a review.
                  </p>
                  <p>
                    Agnes proposes a possible change on a separate working copy.
                    SafeRev verifies that candidate against the configured
                    checks and shows what changed. A person reviews the evidence
                    and records any decision.
                  </p>
                  <ol className="agnes-steps">
                    <li>
                      <b>01</b> Agnes proposes an edit
                    </li>
                    <li>
                      <b>02</b> The service verifies the copy
                    </li>
                    <li>
                      <b>03</b> A reviewer decides
                    </li>
                  </ol>
                </div>
              </div>
            </section>
            <section
              className="story-section"
              id="who-benefits"
              aria-labelledby="who-title"
            >
              <div className="story-index">
                <span>SEC-03 / WHO IT HELPS</span>
                <span>03</span>
              </div>
              <div className="story-split">
                <div>
                  <p className="eyebrow">FOR FIRE-SAFETY ENGINEERS</p>
                  <h2 id="who-title">
                    Review with
                    <br />
                    the full picture.
                  </h2>
                </div>
                <div className="story-body">
                  <p className="story-lede">
                    SafeRev helps fire-safety engineers assess plan revisions
                    with measured findings and a clear record before sign-off.
                  </p>
                  <div className="audience-list">
                    <div>
                      <b>Review revisions</b>
                      <span>
                        Compare saved plan versions and see what changed.
                      </span>
                    </div>
                    <div>
                      <b>Trace each issue</b>
                      <span>
                        Inspect the measurements and evidence behind findings.
                      </span>
                    </div>
                    <div>
                      <b>Check proposed edits</b>
                      <span>
                        Verify Agnes’s working-copy suggestions before a person
                        decides.
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            </section>
            <section
              className="story-section story-start"
              id="start"
              aria-labelledby="start-title"
            >
              <div className="story-index">
                <span>SEC-04 / GET STARTED</span>
                <span>04</span>
              </div>
              <div className="start-content">
                <p className="eyebrow">YOUR PLAN. YOUR REVIEW.</p>
                <h2 id="start-title">
                  Start with one
                  <br />
                  clear next step.
                </h2>
                <p>
                  Create a project or open a saved one. Add a plan, choose
                  single-plan review or an A/B comparison, then inspect the
                  results.
                </p>
                <button
                  className="primary-button"
                  onClick={() => navigate("workspace")}
                >
                  Choose or create a project <span>↗</span>
                </button>
              </div>
              <div className="start-mark" aria-hidden="true">
                SR<span>→</span>
              </div>
            </section>
          </main>
        </>
      ) : (
        <>
          <a className="skip-link" href="#workspace-content">
            Skip to workspace
          </a>
          <header className="app-nav workspace-nav">
            <button
              className="brand-mark"
              onClick={() => navigate("home")}
              aria-label="Return to SafeRev overview"
            >
              <span>&gt;&lt;</span>
              <b>SAFEREV</b>
            </button>
            <div className="workspace-nav-title">
              {projectRecord?.name ?? "Review workspace"}
            </div>
            <nav aria-label="Workspace navigation">
              <button
                onClick={() => setWorkspacePage("projects")}
                className={
                  workspacePage === "projects" || workspacePage === "create"
                    ? "nav-active"
                    : ""
                }
              >
                Projects
              </button>
              <button
                onClick={() => setWorkspacePage("review")}
                className={workspacePage === "review" ? "nav-active" : ""}
                disabled={!projectId}
              >
                Review
              </button>
              <button
                onClick={() => setWorkspacePage("add-plans")}
                className={workspacePage === "add-plans" ? "nav-active" : ""}
                disabled={!projectId}
              >
                Add plans
              </button>
              <button
                onClick={() => setWorkspacePage("history")}
                className={workspacePage === "history" ? "nav-active" : ""}
                disabled={!projectId}
              >
                Activity
              </button>
            </nav>
            <span className={apiReady ? "connection connected" : "connection"}>
              <i aria-hidden="true" />{" "}
              {apiReady
                ? "Connected"
                : apiReady === false
                  ? "Offline"
                  : "Connecting"}
            </span>
          </header>
          <main
            className={`workspace-page workspace-${workspacePage}`}
            id="workspace-content"
          >
            {workspacePage === "projects" && (
              <section className="projects-page page-enter">
                <div className="page-heading">
                  <p className="eyebrow">SAFEREV / PROJECTS</p>
                  <h1>Choose a review.</h1>
                  <p>
                    Open a saved project or start a new one. Your plans and
                    review history stay together.
                  </p>
                </div>
                <div className="projects-actions">
                  <button
                    className="primary-button"
                    onClick={() => {
                      setNotice("");
                      setWorkspacePage("create");
                    }}
                  >
                    Create a new project <span>+</span>
                  </button>

                  <label className="project-search">
                    <span>Find a saved project</span>
                    <input
                      type="search"
                      value={projectQuery}
                      onChange={(event) => setProjectQuery(event.target.value)}
                      placeholder="Search project names"
                    />
                  </label>
                  <button
                    className="quiet-button"
                    onClick={() => void loadConnection()}
                    disabled={connectionBusy}
                  >
                    {connectionBusy ? "Refreshing…" : "Refresh projects"}
                  </button>
                </div>
                <div className="project-list" aria-live="polite">
                  {visibleProjects.map((project) => (
                    <button
                      className="project-row"
                      key={project.project_id}
                      onClick={() => void openProject(project.project_id)}
                      disabled={busy}
                    >
                      <span className="project-row-main">
                        <b>{project.name}</b>
                        <small>
                          {project.layout_a_version_id ||
                          project.layout_b_version_id
                            ? "Plans saved"
                            : "No plans yet"}{" "}
                          · Updated{" "}
                          {new Date(project.created_at).toLocaleDateString()}
                        </small>
                      </span>
                      <span className="project-row-arrow">
                        Open <b>↗</b>
                      </span>
                    </button>
                  ))}
                  {visibleProjects.length === 0 && (
                    <div className="panel-empty">
                      <b>
                        {apiReady
                          ? "No matching projects"
                          : "Waiting for the review service"}
                      </b>
                      <p>
                        {apiReady
                          ? "Try another search or create a project."
                          : "Reconnect to load saved projects."}
                      </p>
                    </div>
                  )}
                </div>
                {projects.length > visibleProjects.length &&
                  !projectQuery.trim() && (
                    <p className="field-help">
                      Showing the 8 most recent projects. Search to find an
                      older one.
                    </p>
                  )}
              </section>
            )}
            {workspacePage === "create" && (
              <section className="create-page page-enter">
                <button
                  className="back-link"
                  onClick={() => setWorkspacePage("projects")}
                >
                  ← All projects
                </button>
                <div className="create-page-grid">
                  <div className="page-heading">
                    <p className="eyebrow">SAFEREV / NEW PROJECT</p>
                    <h1>A place for this review.</h1>
                    <p>
                      Name the project and choose its review profile. You can
                      add a plan in the next step.
                    </p>
                  </div>
                  <div className="create-form">
                    <label htmlFor="new-project-name">Project name</label>
                    <input
                      id="new-project-name"
                      value={newProjectName}
                      onChange={(event) =>
                        setNewProjectName(event.target.value)
                      }
                      maxLength={120}
                      placeholder="For example, North wing revision"
                    />
                    <label htmlFor="profile">Review profile</label>
                    <select
                      id="profile"
                      value={profileId}
                      onChange={(event) => setProfileId(event.target.value)}
                      disabled={!apiReady || !profiles.length}
                    >
                      {profiles.map((profile) => (
                        <option
                          key={profile.profile_version_id}
                          value={profile.profile_version_id}
                        >
                          {profile.name}
                        </option>
                      ))}
                    </select>
                    <p className="field-help">
                      A profile supplies the checks and requirements used by the
                      review service.
                    </p>
                    <button
                      className="primary-button"
                      onClick={() => void createProject()}
                      disabled={
                        !apiReady ||
                        busy ||
                        !newProjectName.trim() ||
                        !profileId
                      }
                    >
                      {busy ? "Creating project…" : "Create and continue"}
                      <span>↗</span>
                    </button>
                  </div>
                </div>
              </section>
            )}
            {workspacePage === "opening" && (
              <section className="opening-page page-enter" role="status">
                <div className="opening-indicator">
                  <span />
                  <span />
                  <span />
                </div>
                <p className="eyebrow">SAFEREV / WORKING</p>
                <h1>{progress || "Opening your review…"}</h1>
                <p>Loading saved plans and activity.</p>
              </section>
            )}
            {workspacePage === "review" && (
              <section className="review-page page-enter">
                <div className="review-page-head">
                  <div>
                    <p className="eyebrow">SAFEREV / REVIEW</p>
                    <h1>{projectRecord?.name ?? "Plan review"}</h1>
                    <p>
                      {layout
                        ? `${layout.elements.length} plan elements · ${layout.units}`
                        : "Add a saved plan to see its geometry and findings."}
                    </p>
                  </div>
                  <div className="review-head-actions">
                    {reportData && (
                      <button
                        className="quiet-button"
                        onClick={() => downloadReport()}
                      >
                        Download project history ↓
                      </button>
                    )}
                    <button
                      className="quiet-button"
                      onClick={() => setWorkspacePage("projects")}
                    >
                      Switch project
                    </button>
                  </div>
                </div>
                {!projectId && (
                  <div className="review-empty">
                    <p>Select a saved project or create a new one to start.</p>
                    <button
                      className="primary-button"
                      onClick={() => setWorkspacePage("projects")}
                    >
                      Choose project <span>↗</span>
                    </button>
                  </div>
                )}
                <div className="workspace-grid review-stage-layout">
                  <section
                    className="plan-panel review-stage"
                    id="review-viewport"
                    tabIndex={-1}
                    aria-label="3D plan drawing"
                  >
                    {layout && (
                      <div className="review-stage-head">
                        <div>
                          <span className="review-kicker">Workspace</span>
                          <h2>3D plan</h2>
                        </div>
                        <button
                          type="button"
                          className="quiet-button"
                          onClick={() => goToReviewPart("review-results")}
                        >
                          {planView === "faults" ? "Results" : "Tool results"} ↓
                        </button>
                      </div>
                    )}
                    <details className="review-version-picker">
                      <summary>
                        <span>Plan versions</span>
                        <small>
                          {mode === "compare"
                            ? "A / B comparison"
                            : "Single plan"}
                        </small>
                      </summary>
                      <div className="review-controls">
                        <fieldset className="review-mode">
                          <legend>Review type</legend>
                          <div className="mode-switch">
                            <button
                              type="button"
                              className={mode === "single" ? "chosen" : ""}
                              aria-pressed={mode === "single"}
                              disabled={busy}
                              onClick={() => changeMode("single")}
                            >
                              Single plan
                            </button>
                            <button
                              type="button"
                              className={mode === "compare" ? "chosen" : ""}
                              aria-pressed={mode === "compare"}
                              disabled={busy}
                              onClick={() => changeMode("compare")}
                            >
                              A / B revision
                            </button>
                          </div>
                        </fieldset>
                        <div className="version-selectors">
                          {mode === "compare" ? (
                            <>
                              <label>
                                Earlier plan A
                                <select
                                  disabled={busy}
                                  value={selectedAId}
                                  onChange={(event) => {
                                    clearReview();
                                    setSelectedAId(event.target.value);
                                    setAssessment(null);
                                    setComparison(null);
                                  }}
                                >
                                  {savedAOptions.map((item) => (
                                    <option
                                      key={item.layout_version_id}
                                      value={item.layout_version_id}
                                    >
                                      {new Date(
                                        item.created_at,
                                      ).toLocaleString()}
                                    </option>
                                  ))}
                                </select>
                              </label>
                              <label>
                                Current plan B
                                <select
                                  disabled={busy}
                                  value={selectedBId}
                                  onChange={(event) => {
                                    clearReview();
                                    setSelectedBId(event.target.value);
                                    const item = savedLayouts.find(
                                      (saved) =>
                                        saved.layout_version_id ===
                                        event.target.value,
                                    );
                                    setLayout(item?.layout ?? null);
                                    setAssessment(null);
                                    setComparison(null);
                                  }}
                                >
                                  {savedBOptions.map((item) => (
                                    <option
                                      key={item.layout_version_id}
                                      value={item.layout_version_id}
                                    >
                                      {new Date(
                                        item.created_at,
                                      ).toLocaleString()}
                                    </option>
                                  ))}
                                </select>
                              </label>
                            </>
                          ) : (
                            <label>
                              Plan version
                              <select
                                disabled={busy}
                                value={selectedSingleId}
                                onChange={(event) =>
                                  void showSavedVersion(event.target.value)
                                }
                              >
                                {savedLayouts.map((item) => (
                                  <option
                                    key={item.layout_version_id}
                                    value={item.layout_version_id}
                                  >
                                    Plan {item.version_label} ·{" "}
                                    {new Date(item.created_at).toLocaleString()}
                                  </option>
                                ))}
                              </select>
                            </label>
                          )}
                        </div>
                      </div>
                    </details>
                    <div className="plan-canvas">
                      {layout ? (
                        <StudyPanel
                          key={
                            layout.layout_version_id +
                            "-" +
                            earlier?.layout_version_id
                          }
                          plan={layout}
                          earlier={earlier}
                          baselineFindings={comparison?.baseline?.findings}
                          side={guidance}
                          mode={planView}
                          choose={chooseView}
                          findings={findings}
                          focus={focus}
                          busy={busy}
                          onDraft={setDraftPlan}
                          onSave={saveDetails}
                        />
                      ) : (
                        <div className="empty-plan">
                          <span>⌖</span>
                          <b>
                            {projectId
                              ? "Add a plan to this project"
                              : "Choose a project"}
                          </b>
                          <p>
                            The selected plan drawing will appear here, with
                            findings alongside it.
                          </p>
                          <button
                            className="quiet-button"
                            onClick={() =>
                              projectId
                                ? setWorkspacePage("add-plans")
                                : setWorkspacePage("projects")
                            }
                          >
                            {projectId ? "Add a plan" : "Choose project"} ↗
                          </button>
                        </div>
                      )}
                    </div>
                    {planView === "faults" && (
                      <div className="plan-actions">
                        <button
                          className="primary-button"
                          onClick={() =>
                            pending
                              ? void saveDetails(pending)
                              : void runSavedReview()
                          }
                          disabled={
                            !apiReady ||
                            busy ||
                            !projectId ||
                            !savedLayouts.length
                          }
                        >
                          {busy
                            ? "Reviewing…"
                            : pending
                              ? "Save changes and run checks"
                              : mode === "compare"
                                ? "Compare plans and run checks"
                                : "Run plan checks"}
                          <span>↗</span>
                        </button>
                        <button
                          className="quiet-button"
                          onClick={() => setWorkspacePage("add-plans")}
                          disabled={!projectId}
                        >
                          Add plan
                        </button>
                      </div>
                    )}
                    {reviewWarnings.length > 0 && (
                      <details className="review-warnings">
                        <summary>
                          Import notes · {reviewWarnings.length}
                        </summary>
                        <ul>
                          {reviewWarnings.map((warning, index) => (
                            <li key={index}>{warning}</li>
                          ))}
                        </ul>
                      </details>
                    )}
                  </section>
                  <aside
                    className="findings-panel review-results"
                    id="review-results"
                    tabIndex={-1}
                    aria-label="Review findings and changes"
                  >
                    <div className="review-results-nav">
                      <button
                        type="button"
                        className="quiet-button"
                        onClick={() => goToReviewPart("review-viewport")}
                      >
                        ↑ Back to the 3D plan
                      </button>
                      {layout && (
                        <button
                          type="button"
                          className="quiet-button"
                          onClick={() =>
                            document
                              .getElementById("plan-inputs-title")
                              ?.focus()
                          }
                        >
                          Plan inputs ↓
                        </button>
                      )}
                    </div>
                    <div ref={setGuidance} className="guidance-slot" />
                    <div className="findings-summary">
                      <span className="review-kicker">Saved plan results</span>
                      <h2>
                        {findings.length || assessment
                          ? headingStatus
                          : "Ready for review"}
                      </h2>
                      {pending ? (
                        <p className="draft-warning">
                          Unsaved changes. These results are for the saved plan.
                          Asking Agnes saves and checks a new revision first.
                        </p>
                      ) : (
                        <p>
                          {findings.length
                            ? failCount
                              ? "Choose Locate in 3D to highlight an issue."
                              : "See the individual checks below."
                            : "Run plan checks to see results."}
                          {!!indeterminateCount &&
                            " More information needed for " +
                              indeterminateCount +
                              " checks."}
                        </p>
                      )}
                      {layout && (
                        <button
                          className="exit-source"
                          onClick={() => {
                            chooseView("travel");
                            goToReviewPart("review-viewport");
                          }}
                        >
                          How were exits identified?
                        </button>
                      )}
                    </div>
                    <div
                      className="panel-tabs"
                      role="tablist"
                      aria-label="Review result panels"
                    >
                      <button
                        role="tab"
                        aria-selected={panelTab === "findings"}
                        onClick={() => setPanelTab("findings")}
                      >
                        Findings
                      </button>
                      <button
                        role="tab"
                        aria-selected={panelTab === "changes"}
                        onClick={() => setPanelTab("changes")}
                      >
                        Changes
                      </button>
                      <button
                        role="tab"
                        aria-selected={panelTab === "activity"}
                        onClick={() => setPanelTab("activity")}
                      >
                        Activity
                      </button>
                    </div>
                    <div className="panel-content" role="tabpanel">
                      {panelTab === "findings" && (
                        <>
                          {findings.length ? (
                            <>
                              {["issues", "other"].map((group) => {
                                const subset = findings.filter(
                                  (row) =>
                                    (row.status === "PASS") ===
                                    (group === "other"),
                                );
                                if (!subset.length) return null;
                                const cards = subset.map((finding) => (
                                  <article
                                    className="finding-card"
                                    key={finding.finding_id}
                                  >
                                    <div className="finding-card-top">
                                      <span
                                        className={
                                          "finding-state state-" +
                                          finding.status.toLowerCase()
                                        }
                                      >
                                        {finding.status}
                                      </span>
                                      <span>{finding.severity}</span>
                                    </div>
                                    <b>{findingTitle(finding)}</b>
                                    <p>
                                      {finding.status !== "FAIL"
                                        ? finding.explanation
                                        : finding.rule_id ===
                                            "EXIT_REACHABILITY"
                                          ? "Part of this room has no clear path to a marked exit. Check the doors and any furniture in the way."
                                          : finding.rule_id ===
                                                "CORRIDOR_CLEARANCE" &&
                                              finding.measured_value != null &&
                                              finding.required_value != null
                                            ? "The narrowest gap is " +
                                              Number(
                                                finding.measured_value.toFixed(
                                                  2,
                                                ),
                                              ) +
                                              " m. This check needs " +
                                              finding.required_value +
                                              " m."
                                            : finding.rule_id === "HEADS"
                                              ? "The saved sprinkler layout has gaps or spacing issues. Open Sprinklers for a room breakdown."
                                              : finding.rule_id ===
                                                  "EXIT_OBSTRUCTION"
                                                ? "An object is in the clear space around a marked exit."
                                                : finding.explanation}
                                    </p>
                                    {["EXT", "HEADS", "R05", "R06"].includes(
                                      finding.rule_id,
                                    ) ? (
                                      <button
                                        className="sr-link"
                                        onClick={() => {
                                          chooseView(
                                            finding.rule_id === "EXT"
                                              ? "ext"
                                              : finding.rule_id === "HEADS"
                                                ? "sprinkler"
                                                : "travel",
                                          );
                                          goToReviewPart("review-viewport");
                                        }}
                                      >
                                        Show{" "}
                                        {finding.rule_id === "EXT"
                                          ? "extinguisher locations"
                                          : finding.rule_id === "HEADS"
                                            ? "sprinkler locations"
                                            : "exit routes"}
                                      </button>
                                    ) : (
                                      <button
                                        className="sr-link"
                                        onClick={() => {
                                          highlight(
                                            focus === finding.finding_key
                                              ? ""
                                              : finding.finding_key,
                                          );
                                          goToReviewPart("review-viewport");
                                        }}
                                      >
                                        {focus === finding.finding_key
                                          ? "Show all"
                                          : "Locate in 3D"}
                                      </button>
                                    )}
                                    <details className="finding-evidence">
                                      <summary>
                                        Evidence ·{" "}
                                        {finding.affected_elements.length}{" "}
                                        elements
                                      </summary>
                                      <p>
                                        {finding.affected_elements.join(", ") ||
                                          "No affected element IDs were returned."}
                                      </p>
                                      <p>{finding.explanation}</p>
                                      {finding.measured_value !== null && (
                                        <small>
                                          Measured{" "}
                                          {Number(
                                            finding.measured_value.toFixed(4),
                                          )}{" "}
                                          {finding.unit}
                                          {finding.required_value !== null
                                            ? ` · required ${finding.required_value} ${finding.unit}`
                                            : ""}
                                        </small>
                                      )}
                                      <pre>
                                        {JSON.stringify(
                                          {
                                            check: finding.finding_key,
                                            geometry: finding.evidence_geometry,
                                            metrics: finding.evidence_metrics,
                                          },
                                          null,
                                          2,
                                        )}
                                      </pre>
                                    </details>
                                    {!pending && finding.status === "FAIL" && finding.rule_id === "EXIT_OBSTRUCTION" && (
                                      <ConditionalPanel plan={layout} target={finding.finding_key} />
                                    )}
                                    {finding.status === "FAIL" &&
                                      !["EXT", "HEADS", "R05", "R06"].includes(
                                        finding.rule_id,
                                      ) &&
                                      (!agnesResult?.result ||
                                        !!approvalRecord) && (
                                        <button
                                          className="agnes-link"
                                          onClick={() => void askAgnes(finding)}
                                          disabled={busy || !apiReady}
                                        >
                                          {pending
                                            ? prefs.ask
                                              ? "Save changes and ask Agnes"
                                              : "Save and find checked placements"
                                            : prefs.ask
                                              ? "Ask Agnes about this finding"
                                              : "Find checked placements"}
                                        </button>
                                      )}
                                  </article>
                                ));
                                return group === "other" ? (
                                  <details
                                    className="passed-checks"
                                    key={group}
                                  >
                                    <summary>
                                      Passed checks ({subset.length})
                                    </summary>
                                    <div className="review-card-grid">
                                      {cards}
                                    </div>
                                  </details>
                                ) : (
                                  <div className="review-card-grid" key={group}>
                                    {cards}
                                  </div>
                                );
                              })}
                            </>
                          ) : (
                            <div className="panel-empty">
                              <b>No findings to show yet</b>
                              <p>
                                Run checks on the selected saved plan to see
                                results from the service.
                              </p>
                            </div>
                          )}
                          {agnesResult && (
                            <div className="agnes-inline-note" role="status">
                              <span>
                                Review the repair search below the drawing.
                              </span>
                              <button
                                type="button"
                                onClick={() =>
                                  document
                                    .getElementById("agnes-candidate")
                                    ?.scrollIntoView({
                                      behavior: window.matchMedia(
                                        "(prefers-reduced-motion: reduce)",
                                      ).matches
                                        ? "auto"
                                        : "smooth",
                                      block: "start",
                                    })
                                }
                              >
                                View Agnes result ↓
                              </button>
                            </div>
                          )}
                        </>
                      )}
                      {panelTab === "changes" && (
                        <div className="change-panel">
                          {comparison ? (
                            <>
                              <Delta
                                before={comparison.baseline?.findings ?? []}
                                after={comparison.assessment.findings}
                              />
                              <div className="change-overview">
                                <b>
                                  {
                                    comparison.changes.filter(
                                      (x) =>
                                        x.status !== "UNCHANGED" &&
                                        x.status !== "UNCERTAIN",
                                    ).length
                                  }{" "}
                                  changes ·{" "}
                                  {
                                    comparison.changes.filter(
                                      (x) => x.status === "UNCERTAIN",
                                    ).length
                                  }{" "}
                                  uncertain
                                </b>
                                <span>
                                  {
                                    comparison.changes.filter(
                                      (item) => item.status === "ADDED",
                                    ).length
                                  }{" "}
                                  added ·{" "}
                                  {
                                    comparison.changes.filter(
                                      (item) => item.status === "REMOVED",
                                    ).length
                                  }{" "}
                                  removed ·{" "}
                                  {
                                    comparison.changes.filter(
                                      (item) =>
                                        item.status === "MODIFIED" ||
                                        item.status === "RELOCATED",
                                    ).length
                                  }{" "}
                                  changed
                                </span>
                              </div>
                              {comparison.changes
                                .filter((item) => item.status !== "UNCHANGED")
                                .map((change, index) => (
                                  <article
                                    className="change-card"
                                    key={`${change.status}-${index}`}
                                  >
                                    <span>{change.status.toLowerCase()}</span>
                                    <b>
                                      {change.element_type} ·{" "}
                                      {change.before_element_id ??
                                        change.after_element_id ??
                                        "Plan element"}
                                    </b>
                                    <p>{change.reason}</p>
                                    <button
                                      className="sr-link"
                                      onClick={() => {
                                        highlight(
                                          change.after_element_id ??
                                            change.before_element_id ??
                                            "",
                                        );
                                        goToReviewPart("review-viewport");
                                      }}
                                    >
                                      Locate change
                                    </button>
                                  </article>
                                ))}
                              <p className="scope-note">
                                {comparison.impact_trace.full_evaluation_note}
                              </p>
                            </>
                          ) : revisionHistory.length ? (
                            revisionHistory
                              .slice()
                              .reverse()
                              .map((item) => (
                                <article
                                  className="history-card"
                                  key={item.diff_id}
                                >
                                  <div>
                                    <b>Plan A → Plan B</b>
                                    <small>
                                      {new Date(
                                        item.created_at,
                                      ).toLocaleString()}
                                    </small>
                                  </div>
                                  <p>
                                    {
                                      item.changes.filter(
                                        (change) =>
                                          change.status !== "UNCHANGED",
                                      ).length
                                    }{" "}
                                    recorded changes ·{" "}
                                    {item.layout_a_version_id.slice(0, 8)} →{" "}
                                    {item.layout_b_version_id.slice(0, 8)}
                                  </p>
                                  <button
                                    className="quiet-button"
                                    disabled={busy}
                                    onClick={() =>
                                      void chooseRevisionPair(
                                        item.layout_a_version_id,
                                        item.layout_b_version_id,
                                      )
                                    }
                                  >
                                    Open comparison
                                  </button>
                                </article>
                              ))
                          ) : (
                            <div className="panel-empty">
                              <b>No revision comparison yet</b>
                              <p>
                                Choose plan A and plan B, then run a comparison.
                              </p>
                            </div>
                          )}
                        </div>
                      )}
                      {panelTab === "activity" && (
                        <div className="activity-panel">
                          {agnesHistory
                            .slice()
                            .reverse()
                            .map((run, index) => (
                              <article
                                className="history-card"
                                key={run.run_id ?? index}
                              >
                                <b>Agnes run</b>
                                <small>
                                  {run.created_at
                                    ? new Date(run.created_at).toLocaleString()
                                    : "Saved in project history"}
                                </small>
                                <pre>{JSON.stringify(run, null, 2)}</pre>
                              </article>
                            ))}
                          {revisionHistory
                            .slice()
                            .reverse()
                            .map((item) => (
                              <button
                                className="activity-row"
                                key={item.diff_id}
                                disabled={busy}
                                onClick={() =>
                                  void chooseRevisionPair(
                                    item.layout_a_version_id,
                                    item.layout_b_version_id,
                                  )
                                }
                              >
                                <span className="activity-dot" />
                                <span>
                                  <b>Revision comparison</b>
                                  <small>
                                    {new Date(item.created_at).toLocaleString()}{" "}
                                    ·{" "}
                                    {
                                      item.changes.filter(
                                        (change) =>
                                          change.status !== "UNCHANGED",
                                      ).length
                                    }{" "}
                                    changes
                                  </small>
                                </span>
                                <span>↗</span>
                              </button>
                            ))}
                          {!agnesHistory.length && !revisionHistory.length && (
                            <div className="panel-empty">
                              <b>No activity saved yet</b>
                              <p>
                                Agnes runs and revision comparisons will appear
                                here.
                              </p>
                            </div>
                          )}
                          {reportData && (
                            <button
                              className="quiet-button panel-download"
                              onClick={() => downloadReport()}
                            >
                              Download project history
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                    {progress && (
                      <p
                        className="operation-status"
                        role="status"
                        aria-live="polite"
                      >
                        <span className="status-pulse" aria-hidden="true" />
                        {progress}
                      </p>
                    )}
                    {notice && (
                      <div
                        ref={noticeRef}
                        className={"notice notice-" + noticeKind}
                        role={noticeKind === "error" ? "alert" : "status"}
                        tabIndex={noticeKind === "error" ? -1 : undefined}
                      >
                        {notice}
                      </div>
                    )}
                    {!apiReady && (
                      <div className="connection-recovery">
                        <p>
                          {apiReady === false
                            ? "The review service is unavailable. Start the backend, then retry."
                            : "Connecting to the review service…"}
                        </p>
                        {apiReady === false && (
                          <button
                            type="button"
                            onClick={() => void loadConnection()}
                            disabled={connectionBusy}
                          >
                            Retry connection
                          </button>
                        )}
                      </div>
                    )}
                    <p className="scope-note workspace-scope">
                      Illustrative checks only. SafeRev does not certify code
                      compliance or determine that a plan is safe.
                    </p>
                  </aside>
                </div>
                {busy && progress.startsWith("Agnes") && (
                  <button
                    className="quiet-button"
                    onClick={() => proposalRequest.current?.abort()}
                  >
                    Stop waiting
                  </button>
                )}
                {layout && (
                  <section
                    className="review-inputs"
                    aria-labelledby="plan-inputs-title"
                  >
                    <header>
                      <span className="review-kicker">Optional setup</span>
                      <h2 id="plan-inputs-title" tabIndex={-1}>
                        Plan inputs and repair settings
                      </h2>
                      <p>
                        Use these when the imported plan is missing information,
                        or when you want to constrain a repair.
                      </p>
                    </header>
                    <PlanDetails
                      key={layout.layout_version_id}
                      plan={layout}
                      onSave={saveDetails}
                      prefs={prefs}
                      set={setPrefs}
                      busy={busy}
                    />
                    <details className="sr-settings review-downloads">
                      <summary>
                        <span>Export a copy</span>
                        <small>Plan and review evidence</small>
                      </summary>
                      <p className="details-intro">
                        The plan file can be uploaded again. The evidence report
                        records what SafeRev checked. Demo storage can reset.
                      </p>
                      <div className="sr-options">
                        <button
                          onClick={() => saveJSON("SafeRev-plan.json", layout)}
                        >
                          Download reusable plan
                        </button>
                        <button onClick={() => downloadReport(true)}>
                          Download review evidence
                        </button>
                      </div>
                    </details>
                  </section>
                )}
                {agnesPanel}
              </section>
            )}
            {workspacePage === "add-plans" && (
              <section className="add-plans-page page-enter">
                <button
                  className="back-link"
                  onClick={() => setWorkspacePage("review")}
                >
                  ← Back to review
                </button>
                <div className="page-heading">
                  <p className="eyebrow">SAFEREV / ADD PLANS</p>
                  <h1>Bring in a plan.</h1>

                  <p>
                    Choose JSON or DXF, or import a single IFC floor directly
                    (SI units, up to 4 MiB). IFC needs no layer mapping.
                  </p>
                </div>
                <section className="add-plans-card">
                  <fieldset className="review-mode">
                    <legend>Review type</legend>
                    <div className="mode-switch">
                      <button
                        type="button"
                        className={mode === "single" ? "chosen" : ""}
                        aria-pressed={mode === "single"}
                        disabled={busy}
                        onClick={() => changeMode("single")}
                      >
                        Single plan
                      </button>
                      <button
                        type="button"
                        className={mode === "compare" ? "chosen" : ""}
                        aria-pressed={mode === "compare"}
                        disabled={busy}
                        onClick={() => changeMode("compare")}
                      >
                        A / B revision
                      </button>
                    </div>
                  </fieldset>
                  <div className="source-select">
                    <span>File format</span>
                    <div
                      className="mode-switch format-switch"
                      role="group"
                      aria-label="Plan file format"
                    >
                      <button
                        type="button"
                        className={sourceMode === "json" ? "chosen" : ""}
                        aria-pressed={sourceMode === "json"}
                        onClick={() => changeSource("json")}
                      >
                        SafeRev JSON
                      </button>
                      <button
                        type="button"
                        className={sourceMode === "dxf" ? "chosen" : ""}
                        aria-pressed={sourceMode === "dxf"}
                        onClick={() => changeSource("dxf")}
                      >
                        CAD DXF
                      </button>
                      {mode === "single" && (
                        <IfcUpload
                          disabled={busy || !apiReady || !projectId || !profileId}
                          onFile={(file) => void runReview(() => prepareIfc(projectId, profileId, file))}
                        />
                      )}
                    </div>
                  </div>
                  <p className="upload-format-guide">
                    <b>{sourceMode === "json" ? "SafeRev JSON" : "CAD DXF"}:</b>{" "}
                    {sourceMode === "json"
                      ? "Use a plan exported from SafeRev or a JSON file that follows its layout schema. Other JSON files won’t work."
                      : "Upload a CAD floor drawing, then match its layers to walls, doors and other plan elements. Check the drawing scale before you review it."}
                  </p>
                  {sourceMode === "json" ? (
                    <>
                      <div className="upload-area">
                        {mode === "single" ? (
                          <label className="file-control">
                            Plan file (.json)
                            <input
                              type="file"
                              accept="application/json,.json"
                              onChange={(event) => {
                                setSingleFile(event.target.files?.[0] ?? null);
                                setNotice("");
                              }}
                            />
                            <span>
                              {singleFile?.name ?? "Choose a plan file"}
                            </span>
                          </label>
                        ) : (
                          <>
                            <label className="file-control">
                              Earlier plan A (.json)
                              <input
                                type="file"
                                accept="application/json,.json"
                                onChange={(event) =>
                                  setFileA(event.target.files?.[0] ?? null)
                                }
                              />
                              <span>{fileA?.name ?? "Choose plan A"}</span>
                            </label>
                            <label className="file-control">
                              Current plan B (.json)
                              <input
                                type="file"
                                accept="application/json,.json"
                                onChange={(event) =>
                                  setFileB(event.target.files?.[0] ?? null)
                                }
                              />
                              <span>{fileB?.name ?? "Choose plan B"}</span>
                            </label>
                          </>
                        )}
                      </div>
                      <button
                        className="primary-button"
                        onClick={() => void loadJsonFiles()}
                        disabled={!apiReady || busy || !projectId}
                      >
                        {busy
                          ? "Saving and reviewing…"
                          : "Save plans and run review"}
                        <span>↗</span>
                      </button>
                    </>
                  ) : (
                    <>
                      <div className="upload-area">
                        {mode === "single" ? (
                          <label className="file-control">
                            Plan file (.dxf)
                            <input
                              type="file"
                              accept=".dxf,application/dxf,application/octet-stream"
                              onChange={(event) => {
                                setDxfBFile(event.target.files?.[0] ?? null);
                                setDxfB(null);
                                setLayerMapB({});
                              }}
                            />
                            <span>{dxfBFile?.name ?? "Choose a DXF file"}</span>
                          </label>
                        ) : (
                          <>
                            <label className="file-control">
                              Earlier plan A (.dxf)
                              <input
                                type="file"
                                accept=".dxf,application/dxf,application/octet-stream"
                                onChange={(event) => {
                                  setDxfAFile(event.target.files?.[0] ?? null);
                                  setDxfA(null);
                                  setLayerMapA({});
                                }}
                              />
                              <span>{dxfAFile?.name ?? "Choose plan A"}</span>
                            </label>
                            <label className="file-control">
                              Current plan B (.dxf)
                              <input
                                type="file"
                                accept=".dxf,application/dxf,application/octet-stream"
                                onChange={(event) => {
                                  setDxfBFile(event.target.files?.[0] ?? null);
                                  setDxfB(null);
                                  setLayerMapB({});
                                }}
                              />
                              <span>{dxfBFile?.name ?? "Choose plan B"}</span>
                            </label>
                          </>
                        )}
                      </div>
                      <button
                        className="secondary-button"
                        onClick={() => void inspectDxfFiles()}
                        disabled={!apiReady || busy || !projectId}
                      >
                        {busy ? "Inspecting…" : "Inspect DXF layers"}
                      </button>
                      {mode === "compare" && dxfA && (
                        <DxfLayerMapper
                          label="Plan A"
                          staged={dxfA}
                          mapping={layerMapA}
                          onMapping={(name, value) =>
                            updateMap("A", name, value)
                          }
                          unitScale={unitScaleA}
                          onUnitScale={setUnitScaleA}
                          disabled={busy}
                        />
                      )}
                      {dxfB && (
                        <DxfLayerMapper
                          label="Plan B"
                          staged={dxfB}
                          mapping={layerMapB}
                          onMapping={(name, value) =>
                            updateMap("B", name, value)
                          }
                          unitScale={unitScaleB}
                          onUnitScale={setUnitScaleB}
                          disabled={busy}
                        />
                      )}
                      {(dxfB || (mode === "compare" && dxfA)) && (
                        <button
                          className="primary-button"
                          onClick={() => void importDxfReview()}
                          disabled={busy || !apiReady}
                        >
                          {busy ? "Importing…" : "Import plans and run review"}
                          <span>↗</span>
                        </button>
                      )}
                    </>
                  )}
                  <div className="sample-loader">
                    <label htmlFor="scenario">Choose a backend sample</label>
                    <select
                      id="scenario"
                      value={scenarioId}
                      onChange={(event) => setScenarioId(event.target.value)}
                      disabled={!apiReady || !availableScenarios.length}
                    >
                      {availableScenarios.map((scenario) => (
                        <option
                          key={scenario.scenario_id}
                          value={scenario.scenario_id}
                        >
                          {scenario.title} ·{" "}
                          {scenario.supported_flow === "ab_revision"
                            ? "A/B comparison"
                            : "single plan"}
                        </option>
                      ))}
                    </select>
                    {currentScenario && (
                      <div className="sample-brief">
                        <b>{currentScenario.description}</b>
                        <p>{currentScenario.purpose}</p>
                        <small>
                          Limitations: {currentScenario.limitations}
                        </small>
                      </div>
                    )}
                    <button
                      className="quiet-button"
                      onClick={() => void loadSample()}
                      disabled={busy || !apiReady || !scenarioId}
                    >
                      Create sample project and run checks
                    </button>
                  </div>
                  {progress && (
                    <p className="operation-status" role="status">
                      {progress}
                    </p>
                  )}
                  {notice && (
                    <div
                      className={"notice notice-" + noticeKind}
                      role={noticeKind === "error" ? "alert" : "status"}
                    >
                      {notice}
                    </div>
                  )}
                </section>
              </section>
            )}
            {workspacePage === "history" && (
              <section className="history-page page-enter">
                <button
                  className="back-link"
                  onClick={() => setWorkspacePage("review")}
                >
                  ← Back to review
                </button>
                <div className="page-heading">
                  <p className="eyebrow">SAFEREV / PROJECT ACTIVITY</p>
                  <h1>Review history.</h1>
                  <p>
                    Saved comparisons and Agnes runs for{" "}
                    {projectRecord?.name ?? "this project"}.
                  </p>
                </div>
                <div className="history-list">
                  {revisionHistory
                    .slice()
                    .reverse()
                    .map((item) => (
                      <article className="history-card" key={item.diff_id}>
                        <div>
                          <b>Plan A → Plan B comparison</b>
                          <small>
                            {new Date(item.created_at).toLocaleString()}
                          </small>
                        </div>
                        <p>
                          {
                            item.changes.filter(
                              (change) => change.status !== "UNCHANGED",
                            ).length
                          }{" "}
                          changes · {item.layout_a_version_id.slice(0, 8)} →{" "}
                          {item.layout_b_version_id.slice(0, 8)}
                        </p>
                        <button
                          className="quiet-button"
                          onClick={() => {
                            void chooseRevisionPair(
                              item.layout_a_version_id,
                              item.layout_b_version_id,
                            );
                            setWorkspacePage("review");
                          }}
                        >
                          Open this comparison
                        </button>
                      </article>
                    ))}
                  {agnesHistory
                    .slice()
                    .reverse()
                    .map((run, index) => (
                      <article
                        className="history-card"
                        key={run.run_id ?? index}
                      >
                        <div>
                          <b>Agnes assistant run</b>
                          <small>
                            {run.created_at
                              ? new Date(run.created_at).toLocaleString()
                              : "Saved in project history"}
                          </small>
                        </div>
                        <pre>{JSON.stringify(run, null, 2)}</pre>
                      </article>
                    ))}
                  {!revisionHistory.length && !agnesHistory.length && (
                    <div className="panel-empty">
                      <b>No saved activity yet</b>
                      <p>
                        Once you compare revisions or run Agnes, those records
                        will be shown here.
                      </p>
                    </div>
                  )}
                  {reportData && (
                    <button
                      className="quiet-button"
                      onClick={() => downloadReport()}
                    >
                      Download project history ↓
                    </button>
                  )}
                </div>
              </section>
            )}
          </main>
        </>
      )}
    </>
  );
}

export { ReviewBoundary };
