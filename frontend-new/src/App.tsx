import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import type {
  AgnesRunResponse, ApprovalRecord, DemoScenario, LayoutDocument,
  ProfileVersion, RuleFinding,
} from "../contracts/schema";
import {
  api, ApiError, parseLayout, type Assessment, type Comparison, type DxfElementType,
  type DxfInspection, type ProjectListRecord, type ProjectRecord, type SavedLayout, type StoredLayout,
} from "./api";
import SprinklerCanvas from "./SprinklerCanvas";

const elementTypes: DxfElementType[] = ["wall", "room", "corridor", "door", "furniture", "equipment", "exit", "exit_route"];
const storySections = ["top", "what-it-does", "how-it-works", "who-benefits", "start"] as const;
type WorkspacePage = "projects" | "create" | "opening" | "review" | "add-plans" | "history";
type NoticeKind = "info" | "success" | "error";
type Progress = (message: string) => void;
interface StagedDxf { inspection: DxfInspection; }
interface ReportRevision {
  diff_id: string;
  layout_a_version_id: string;
  layout_b_version_id: string;
  changes: Comparison["changes"];
  impact_trace?: Comparison["impact_trace"];
  created_at: string;
}
interface ReportAgnesRun extends AgnesRunResponse { created_at?: string; }
interface ReviewBundle {
  projectId: string;
  profileId: string;
  savedA: SavedLayout | null;
  savedB: SavedLayout;
  layoutB: LayoutDocument;
  warnings: string[];
  scenarioId?: string;
}

function LayoutSketch({ layout }: { layout: LayoutDocument }) {
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const drag = useRef<{ x: number; y: number; panX: number; panY: number } | null>(null);
  const [minX, minY, maxX, maxY] = layout.bounds;
  const width = Math.max(maxX - minX, 1); const height = Math.max(maxY - minY, 1);
  const polyline = (coords: number[][]) => coords.map(([x, y]) => ((x - minX) / width) * 400 + "," + (220 - ((y - minY) / height) * 220)).join(" ");
  useEffect(() => { setZoom(1); setPan({ x: 0, y: 0 }); }, [layout.layout_version_id]);
  const changeZoom = (factor: number) => setZoom((current) => Math.max(0.65, Math.min(3.25, current * factor)));
  const fitPlan = () => { setZoom(1); setPan({ x: 0, y: 0 }); };
  const startPan = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (event.button !== 0) return;
    drag.current = { x: event.clientX, y: event.clientY, panX: pan.x, panY: pan.y };
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const movePan = (event: ReactPointerEvent<SVGSVGElement>) => {
    const start = drag.current;
    if (!start) return;
    const rect = event.currentTarget.getBoundingClientRect();
    setPan({ x: start.panX + (event.clientX - start.x) * 400 / Math.max(rect.width, 1), y: start.panY + (event.clientY - start.y) * 220 / Math.max(rect.height, 1) });
  };
  return <div className="plan-viewer">
    <div className="plan-view-controls" aria-label="Plan view controls"><button type="button" onClick={() => changeZoom(0.82)} aria-label="Zoom out">−</button><span>{Math.round(zoom * 100)}%</span><button type="button" onClick={() => changeZoom(1.22)} aria-label="Zoom in">+</button><button type="button" onClick={fitPlan}>Fit plan</button></div>
    <svg className="layout-sketch" viewBox="0 0 400 220" role="img" aria-label={"Interactive plan drawing for version " + layout.version_label + ". Drag to pan or use the zoom buttons."} onPointerDown={startPan} onPointerMove={movePan} onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }} onWheel={(event) => { event.preventDefault(); changeZoom(event.deltaY < 0 ? 1.08 : 0.92); }}>
      <rect x="0" y="0" width="400" height="220" fill="#050505" />
      <g transform={`translate(${pan.x} ${pan.y}) translate(200 110) scale(${zoom}) translate(-200 -110)`}>
        {layout.elements.map((item) => {
          const coordinates = item.geometry.coordinates as number[][] | number[][][];
          const rings = item.geometry.kind === "polygon" ? coordinates as number[][][] : [coordinates as number[][]];
          if (item.geometry.kind === "point") {
            const [x, y] = item.geometry.coordinates;
            const px = ((x - minX) / width) * 400; const py = 220 - ((y - minY) / height) * 220;
            return <circle key={item.id} className={"geometry geometry-" + item.type} cx={px} cy={py} r="3" />;
          }
          return <g key={item.id} className={"geometry geometry-" + item.type}>{rings.map((ring, i) => <polyline key={i} points={polyline(ring)} />)}</g>;
        })}
      </g>
    </svg>
    <p className="plan-view-hint">Scroll over the plan to zoom · drag to move · Fit plan restores the full drawing</p>
  </div>;
}

function DxfLayerMapper({
  label, staged, mapping, onMapping, unitScale, onUnitScale, disabled,
}: {
  label: "Plan A" | "Plan B";
  staged: StagedDxf;
  mapping: Record<string, string>;
  onMapping: (name: string, value: string) => void;
  unitScale: string;
  onUnitScale: (value: string) => void;
  disabled: boolean;
}) {
  const { inspection } = staged;
  const unitInputId = label === "Plan A" ? "unit-scale-a" : "unit-scale-b";
  const requiredLayers = inspection.layers.filter((layer) => layer.requires_mapping);
  const hasMissingMapping = requiredLayers.some((layer) => !mapping[layer.name]);
  const scaleValue = unitScale.trim() ? Number(unitScale) : inspection.meters_per_unit;
  const invalidScale = scaleValue === null || !Number.isFinite(scaleValue) || scaleValue <= 0;
  return <section className="dxf-mapper" aria-label={label + " DXF inspection"}>
    <div className="dxf-mapper-head"><div><strong>{label}</strong><span>{inspection.filename}</span></div><span>{inspection.entity_count} entities / {inspection.layers.length} layers</span></div>
    <p className="dxf-unit-summary">Drawing units: {inspection.source_unit_name ?? "unrecognized"}{inspection.meters_per_unit ? " / detected scale " + inspection.meters_per_unit + " m per unit" : " / set the scale below"}.</p>
    <label className="unit-scale-control" htmlFor={unitInputId}>Meters per drawing unit
      <input id={unitInputId} type="number" min="0.0000001" step="any" inputMode="decimal" value={unitScale} onChange={(event) => onUnitScale(event.target.value)} placeholder={inspection.meters_per_unit ? String(inspection.meters_per_unit) : "Required when units are unknown"} disabled={disabled} aria-describedby={unitInputId + "-help"} />
    </label>
    <p id={unitInputId + "-help"} className="field-help">{inspection.meters_per_unit ? "Leave blank to use the drawing's detected unit scale. Enter a value only to override it." : "Enter the real scale for this drawing, such as 0.001 for millimeters."}</p>
    {requiredLayers.length > 0 ? <div className="layer-map-list"><p>Map supported drawing layers to plan elements. Choose “Skip layer” for content to leave out.</p>
      {requiredLayers.map((layer) => <label className="layer-map-row" key={layer.name}><span><b>{layer.name}</b><small>{Object.entries(layer.entity_counts).map(([name, count]) => name + " " + count).join(" / ")}</small></span>
        <select value={mapping[layer.name] ?? ""} onChange={(event) => onMapping(layer.name, event.target.value)} disabled={disabled} aria-label={"Map layer " + layer.name}>
          <option value="">Choose a type</option><option value="__skip">Skip layer</option>
          {elementTypes.map((type) => <option key={type} value={type}>{type.replaceAll("_", " ")}</option>)}
        </select>
      </label>)}
    </div> : <p className="field-help">No supported drawing layers need mapping. Import may be blocked if no usable plan geometry is found.</p>}
    {hasMissingMapping && <p className="field-warning" role="status">Choose a plan type or explicitly skip each supported layer before importing.</p>}
    {invalidScale && <p className="field-warning" role="status">Enter a positive scale in meters per drawing unit.</p>}
    {inspection.warnings.length > 0 && <details className="dxf-warnings"><summary>Inspection notes / {inspection.warnings.length}</summary><ul>{inspection.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul></details>}
  </section>;
}

function mappedDxfLayers(staged: StagedDxf, mapping: Record<string, string>): Partial<Record<string, DxfElementType>> {
  const result: Record<string, DxfElementType> = {};
  for (const layer of staged.inspection.layers) {
    const value = mapping[layer.name];
    if (value && value !== "__skip") result[layer.name] = value as DxfElementType;
  }
  return result;
}

function ReviewBoundary() {
  return <main className="runtime-error"><p className="micro-label">SAFEREV / REVIEW DESK</p><h1>The page could not finish loading.</h1><p>Refresh the page. Your saved review data remains in the review service.</p><button onClick={() => window.location.reload()}>REFRESH PAGE</button></main>;
}

export default function App() {
  const [menu, setMenu] = useState(false);
  const [panelTab, setPanelTab] = useState<"findings" | "changes" | "activity">("findings");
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
  const [projectRecord, setProjectRecord] = useState<ProjectRecord | null>(null);
  const [loadedScenarioId, setLoadedScenarioId] = useState<string | null>(null);
  const [agnesResult, setAgnesResult] = useState<AgnesRunResponse | null>(null);
  const [approvalRecord, setApprovalRecord] = useState<ApprovalRecord | null>(null);
  const [reviewerNote, setReviewerNote] = useState("");
  const [overrideConfirmed, setOverrideConfirmed] = useState(false);
  const [reportData, setReportData] = useState<Record<string, unknown> | null>(null);
  const [reviewWarnings, setReviewWarnings] = useState<string[]>([]);
  const [notice, setNotice] = useState("");
  const [noticeKind, setNoticeKind] = useState<NoticeKind>("info");
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState("");
  const [connectionBusy, setConnectionBusy] = useState(false);
  const [apiReady, setApiReady] = useState<boolean | null>(null);
  const noticeRef = useRef<HTMLDivElement>(null);
  const findings = assessment?.findings ?? existingFindings;
  const failCount = findings.filter((finding) => finding.status === "FAIL").length;
  const indeterminateCount = findings.filter((finding) => finding.status === "INDETERMINATE").length;
  const headingStatus = assessment?.outcome === "INVALID_INPUT_BLOCKED" ? "Input could not be assessed"
    : assessment?.status === "INDETERMINATE" || indeterminateCount ? "Needs reviewer input"
      : failCount ? failCount + " items need attention"
        : assessment?.outcome === "NO_VIOLATIONS_IN_EVALUATED_CHECKS" ? "No violations in evaluated checks"
          : assessment ? "Review returned" : "Waiting for a plan";
  const availableScenarios = scenarios.filter((scenario) => scenario.supported_flow === (mode === "single" ? "single_plan" : "ab_revision"));
  const currentScenario = scenarios.find((scenario) => scenario.scenario_id === scenarioId);
  const verification = agnesResult?.result?.verification;
  const requiresOverride = Boolean(verification && verification.status !== "RESOLVED");
  const agnesBeforeFindings = agnesResult?.result?.before_findings ?? [];
  const agnesAfterFindings = agnesResult?.result?.after_findings ?? [];

  const showError = (error: unknown, fallback: string) => {
    setNotice(error instanceof Error ? error.message : fallback);
    setNoticeKind("error");
  };
  const showMessage = (message: string, kind: NoticeKind = "info") => {
    setNotice(message);
    setNoticeKind(kind);
  };
  const resetResults = () => {
    setAssessment(null); setComparison(null); setLayout(null); setExistingFindings([]);
    setLoadedScenarioId(null); setAgnesResult(null); setApprovalRecord(null);
    setReviewerNote(""); setOverrideConfirmed(false); setReportData(null); setReviewWarnings([]);
  };
  const resetDxfStage = () => {
    setDxfA(null); setDxfB(null); setDxfProjectId("");
    setLayerMapA({}); setLayerMapB({}); setUnitScaleA(""); setUnitScaleB("");
  };

  useEffect(() => {
    if (notice && noticeKind === "error") noticeRef.current?.focus();
  }, [notice, noticeKind]);

  const loadConnection = async () => {
    setConnectionBusy(true);
    try {
      const [health, nextProfiles, nextScenarios, nextProjects] = await Promise.all([api.health(), api.profiles(), api.scenarios(), api.projects()]);
      if (health.status !== "ok") throw new ApiError("The review service did not report a healthy status.");
      setProfiles(nextProfiles); setScenarios(nextScenarios); setProjects(nextProjects); setApiReady(true);
      setProfileId((current) => nextProfiles.some((profile) => profile.profile_version_id === current) ? current : nextProfiles[0]?.profile_version_id ?? "");
      setScenarioId((current) => nextScenarios.some((scenario) => scenario.scenario_id === current && scenario.supported_flow === (mode === "single" ? "single_plan" : "ab_revision"))
        ? current : nextScenarios.find((scenario) => scenario.supported_flow === (mode === "single" ? "single_plan" : "ab_revision"))?.scenario_id ?? "");
      setNotice(""); setNoticeKind("info");
    } catch (error) {
      setApiReady(false);
      showError(error, "The review service is unavailable. Check the backend and try again.");
    } finally { setConnectionBusy(false); }
  };

  useEffect(() => { void loadConnection(); }, []);

  useEffect(() => {
    if (window.location.hash) {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
      window.scrollTo({ top: 0, behavior: "auto" });
    }
  }, []);

  useEffect(() => {
    if (!agnesResult) return;
    const frame = window.requestAnimationFrame(() => {
      document.getElementById("agnes-candidate")?.scrollIntoView({
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
        block: "start",
      });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [agnesResult]);

  useEffect(() => {
    if (screen !== "home") return;
    const observer = new IntersectionObserver((entries) => {
      const visible = entries.filter((entry) => entry.isIntersecting).sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
      if (visible) setActiveSection(storySections.indexOf(visible.target.id as typeof storySections[number]));
    }, { rootMargin: "-38% 0px -38% 0px", threshold: [0, .25, .55, .8] });
    storySections.forEach((id) => { const section = document.getElementById(id); if (section) observer.observe(section); });
    return () => observer.disconnect();
  }, [screen]);

  const navigate = (next: "home" | "workspace") => {
    setMenu(false); setScreen(next);
    if (next === "workspace") setWorkspacePage("projects");
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
    window.scrollTo({ top: 0, behavior: "auto" });
  };

  const jumpToSection = (id: string) => {
    setMenu(false);
    document.getElementById(id)?.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  };

  const reloadProjects = async () => {
    const next = await api.projects();
    setProjects(next);
    return next;
  };

  const openProject = async (id: string) => {
    if (!id) { setProjectId(""); setProjectRecord(null); setSavedLayouts([]); resetResults(); setWorkspacePage("projects"); return; }
    setWorkspacePage("opening");
    setBusy(true); setProgress("Opening saved project and its plan history…"); setNotice("");
    try {
      const [project, saved, report] = await Promise.all([api.project(id), api.layouts(id), api.report(id)]);
      const latestA = [...saved.layouts].reverse().find((item) => item.version_label === "A");
      const latestB = [...saved.layouts].reverse().find((item) => item.version_label === "B");
      const initialLayout = latestB ?? latestA;
      resetResults();
      resetDxfStage();
      setSingleFile(null); setFileA(null); setFileB(null); setDxfAFile(null); setDxfBFile(null);
      setProjectId(id); setProjectRecord(project); setSavedLayouts(saved.layouts);
      setSelectedAId(latestA?.layout_version_id ?? "");
      setSelectedBId(latestB?.layout_version_id ?? "");
      setSelectedSingleId(initialLayout?.layout_version_id ?? "");
      setLayout(initialLayout?.layout ?? null);
      setReportData(report);
      setExistingFindings(initialLayout
        ? (await api.findings(id, initialLayout.layout_version_id)).findings
        : []);
      if (project.profile_version_id) setProfileId(project.profile_version_id);
      if (latestA && latestB) setMode("compare"); else setMode("single");
      setScreen("workspace");
      setWorkspacePage("review"); window.scrollTo({ top: 0, behavior: "auto" });
      showMessage(saved.layouts.length ? "Project opened. Choose a plan or revision pair, then run its checks." : "Project opened. Add a plan file to begin.", "success");
    } catch (error) { setWorkspacePage("projects"); showError(error, "Could not open this project."); }
    finally { setBusy(false); setProgress(""); }
  };

  const createProject = async () => {
    if (!newProjectName.trim()) { showError(new ApiError("Enter a name for this project."), "Enter a project name."); return; }
    if (!profileId) { showError(new ApiError("Choose a review profile first."), "Choose a review profile."); return; }
    setWorkspacePage("opening"); setBusy(true); setProgress("Creating your project…"); setNotice("");
    try {
      const created = await api.createProject(newProjectName.trim(), profileId);
      await reloadProjects();
      await openProject(created.project_id);
      setNewProjectName("");
      showMessage("Project created. Add plan A and/or plan B, then run a review.", "success");
    } catch (error) { setWorkspacePage("create"); showError(error, "Could not create this project."); }
    finally { setBusy(false); setProgress(""); }
  };

  const runSavedReview = async () => {
    if (!projectId || !profileId) { showError(new ApiError("Open a project and select its review profile first."), "Open a project first."); return; }
    const targetA = savedLayouts.find((item) => item.layout_version_id === selectedAId && item.version_label === "A");
    const targetB = savedLayouts.find((item) => item.layout_version_id === selectedBId && item.version_label === "B");
    const targetSingle = savedLayouts.find((item) => item.layout_version_id === selectedSingleId);
    if (mode === "compare" && (!targetA || !targetB)) { showError(new ApiError("Choose a saved plan A and plan B before comparing."), "Choose both plan versions."); return; }
    if (mode === "single" && !targetSingle) { showError(new ApiError("Choose a saved plan version before running checks."), "Choose a saved plan."); return; }
    setBusy(true); setProgress(mode === "compare" ? "Comparing revisions and checking plan B…" : "Running enabled checks on the selected plan…");
    setNotice(""); setAgnesResult(null); setApprovalRecord(null); setReviewerNote(""); setOverrideConfirmed(false);
    try {
      let nextAssessment: Assessment;
      if (mode === "compare" && targetA && targetB) {
        const diff = await api.compare(projectId, targetA.layout_version_id, targetB.layout_version_id, profileId);
        setComparison(diff); nextAssessment = diff.assessment;
        setLayout(targetB.layout);
      } else if (targetSingle) {
        setComparison(null);
        nextAssessment = await api.check(projectId, targetSingle.layout_version_id, profileId);
        setLayout(targetSingle.layout);
      } else { throw new ApiError("Select valid saved plan versions and try again."); }
      setProgress("Loading saved findings and project activity…");
      const [storedFindings, report, project, layouts] = await Promise.all([
        api.findings(projectId, nextAssessment.layout_version_id), api.report(projectId), api.project(projectId), api.layouts(projectId),
      ]);
      const actualFindings = storedFindings.findings.length ? storedFindings.findings : nextAssessment.findings;
      setAssessment({ ...nextAssessment, findings: actualFindings }); setExistingFindings(actualFindings);
      setProjectRecord(project); setSavedLayouts(layouts.layouts); setReportData(report);
      await reloadProjects();
      showMessage("Review complete. Findings and revision changes are saved to this project.", "success");
    } catch (error) { showError(error, "The saved plan review did not complete."); }
    finally { setBusy(false); setProgress(""); }
  };

  const changeMode = (nextMode: "single" | "compare") => {
    if (nextMode === mode) return;
    setMode(nextMode);
    const flow = nextMode === "single" ? "single_plan" : "ab_revision";
    const first = scenarios.find((scenario) => scenario.supported_flow === flow);
    if (first) setScenarioId(first.scenario_id);
    resetDxfStage(); setAssessment(null); setComparison(null); setAgnesResult(null); setNotice(""); setNoticeKind("info");
  };

  const changeSource = (nextSource: "json" | "dxf") => {
    if (nextSource === sourceMode) return;
    setSourceMode(nextSource);
    setSingleFile(null); setFileA(null); setFileB(null);
    setDxfAFile(null); setDxfBFile(null); resetDxfStage();
    setAssessment(null); setComparison(null); setAgnesResult(null);
    setNotice(""); setNoticeKind("info");
  };

  const runReview = async (prepare: (setStep: Progress) => Promise<ReviewBundle>) => {
    setBusy(true); setProgress("Preparing plan review…"); setNotice(""); setNoticeKind("info"); resetResults();
    try {
      const bundle = await prepare(setProgress);
      setProgress("Confirming the saved project and plan versions…");
      const savedProject = await api.project(bundle.projectId);
      if (savedProject.profile_version_id && savedProject.profile_version_id !== bundle.profileId) {
        throw new ApiError("The saved project profile does not match the selected review profile.");
      }
      if (savedProject.layout_b_version_id && savedProject.layout_b_version_id !== bundle.savedB.layout_version_id) {
        throw new ApiError("The backend returned a different saved plan B version. Review stopped before assessment.");
      }
      if (bundle.savedA && savedProject.layout_a_version_id && savedProject.layout_a_version_id !== bundle.savedA.layout_version_id) {
        throw new ApiError("The backend returned a different saved plan A version. Review stopped before comparison.");
      }
      setProjectId(bundle.projectId); setProfileId(bundle.profileId); setLoadedScenarioId(bundle.scenarioId ?? null);
      setProjectRecord(savedProject);
      setReviewWarnings([...new Set([...bundle.warnings, ...(bundle.layoutB.warnings ?? [])])]);
      if (bundle.savedA) {
        setProgress("Comparing plan A with plan B and checking plan B…");
        const result = await api.compareSavedLayouts(bundle.savedA.layout_version_id, bundle.savedB.layout_version_id, bundle.profileId);
        setProgress("Loading the findings saved with that comparison…");
        const savedFindings = await api.findings(bundle.projectId, bundle.savedB.layout_version_id);
        const currentFindings = savedFindings.findings.length ? savedFindings.findings : result.assessment.findings;
        setComparison(result); setAssessment({ ...result.assessment, findings: currentFindings });
      } else {
        setProgress("Running enabled checks on the saved plan…");
        const result = await api.check(bundle.projectId, bundle.savedB.layout_version_id, bundle.profileId);
        setProgress("Loading the findings saved with that assessment…");
        const savedFindings = await api.findings(bundle.projectId, bundle.savedB.layout_version_id);
        setAssessment({ ...result, findings: savedFindings.findings.length ? savedFindings.findings : result.findings });
      }
      setLayout({ ...bundle.layoutB, layout_version_id: bundle.savedB.layout_version_id, version_label: "B" });
      setScreen("workspace"); setWorkspacePage("review"); window.scrollTo({ top: 0, behavior: "auto" });
      setSelectedSingleId(bundle.savedB.layout_version_id);
      setSelectedBId(bundle.savedB.layout_version_id);
      if (bundle.savedA) setSelectedAId(bundle.savedA.layout_version_id);
      const [latestLayouts, latestReport, latestProjects] = await Promise.all([
        api.layouts(bundle.projectId), api.report(bundle.projectId), reloadProjects(),
      ]);
      setSavedLayouts(latestLayouts.layouts); setReportData(latestReport); setProjects(latestProjects);
      showMessage("Review complete. Results below came from the backend.", "success");
    } catch (error) {
      showError(error, "The plan review did not complete. Check the selected files and try again.");
    } finally { setBusy(false); setProgress(""); }
  };

  const loadSample = () => runReview(async (setStep) => {
    if (!scenarioId) throw new ApiError("Choose a sample scenario first.");
    const selected = scenarios.find((scenario) => scenario.scenario_id === scenarioId);
    if (!selected) throw new ApiError("That sample scenario is no longer available. Reload the service data.");
    if (selected.supported_flow !== (mode === "single" ? "single_plan" : "ab_revision")) {
      throw new ApiError("This sample does not support the selected review mode. Choose a matching sample.");
    }
    setStep("Loading the selected sample from the backend…");
    const sample = await api.scenario(scenarioId);
    if (mode === "compare" && !sample.layout_a) throw new ApiError("This sample has no earlier plan A. Choose a sample that supports A/B comparison.");
    setStep("Creating a project for " + sample.title + "…");
    const project = await api.createProject("SafeRev sample — " + sample.title, sample.profile_version_id);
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
    return { projectId: project.project_id, profileId: sample.profile_version_id, savedA, savedB, layoutB: sample.layout_b, warnings, scenarioId };
  });

  const loadJsonFiles = () => runReview(async (setStep) => {
    let parsedA: LayoutDocument | null = null;
    let parsedB: LayoutDocument;
    if (mode === "compare") {
      if (!fileA || !fileB) throw new ApiError("Choose both the earlier plan A and current plan B JSON files.");
      setStep("Reading plan A and plan B JSON files…");
      [parsedA, parsedB] = await Promise.all([parseLayout(fileA, "A"), parseLayout(fileB, "B")]);
    } else {
      if (!singleFile) throw new ApiError("Choose a SafeRev plan JSON file first.");
      setStep("Reading the current plan JSON file…");
      parsedB = await parseLayout(singleFile, "B");
    }
    if (!profileId) throw new ApiError("The backend has not provided a review profile yet.");
    if (!projectId) throw new ApiError("Create or open a project before adding plans.");
    if (projectRecord?.profile_version_id && projectRecord.profile_version_id !== profileId) throw new ApiError("This project uses a different review profile. Open a new project to change profiles.");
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
    return { projectId, profileId, savedA, savedB, layoutB: parsedB, warnings };
  });

  const inspectDxfFiles = async () => {
    if (!apiReady) { showError(new ApiError("Connect to the review service before inspecting a DXF."), "The review service is unavailable."); return; }
    if (!profileId) { showError(new ApiError("The backend has not provided a review profile yet."), "Choose a review profile."); return; }
    if (mode === "single" && !dxfBFile) { showError(new ApiError("Choose the current plan B DXF file first."), "Choose a DXF file."); return; }
    if (mode === "compare" && (!dxfAFile || !dxfBFile)) { showError(new ApiError("Choose both the earlier plan A and current plan B DXF files."), "Choose both DXF files."); return; }
    if (!projectId) { showError(new ApiError("Create or open a project before inspecting a DXF."), "Open a project first."); return; }
    if (projectRecord?.profile_version_id && projectRecord.profile_version_id !== profileId) { showError(new ApiError("This project uses a different review profile."), "Open a project with the selected profile."); return; }
    setBusy(true); setProgress("Inspecting drawing layers in the selected project…"); setNotice(""); setNoticeKind("info");
    setDxfA(null); setDxfB(null); setLayerMapA({}); setLayerMapB({});
    try {
      setDxfProjectId(projectId);
      if (mode === "compare" && dxfAFile) {
        setProgress("Inspecting earlier plan A…");
        const inspectionA = await api.inspectDxf(projectId, dxfAFile);
        setDxfA({ inspection: inspectionA });
        setLayerMapA(Object.fromEntries(inspectionA.layers.map((layer) => [layer.name, ""])));
      }
      if (dxfBFile) {
        setProgress("Inspecting current plan B…");
        const inspectionB = await api.inspectDxf(projectId, dxfBFile);
        setDxfB({ inspection: inspectionB });
        setLayerMapB(Object.fromEntries(inspectionB.layers.map((layer) => [layer.name, ""])));
      }
      showMessage("Inspection is ready. Map each supported layer and confirm the drawing scale before import.", "success");
    } catch (error) {
      setDxfA(null); setDxfB(null); setDxfProjectId("");
      showError(error, "The DXF file could not be inspected. Choose another file or try again.");
    } finally { setBusy(false); setProgress(""); }
  };

  const importDxfReview = () => runReview(async (setStep) => {
    if (!dxfProjectId || !dxfB) throw new ApiError("Inspect the current plan B DXF before importing it.");
    if (mode === "compare" && !dxfA) throw new ApiError("Inspect the earlier plan A DXF before importing it.");
    if (!profileId) throw new ApiError("Choose a review profile before importing the DXF.");
    const validate = (stage: StagedDxf, mapping: Record<string, string>, scaleText: string, label: string) => {
      const missing = stage.inspection.layers.filter((layer) => layer.requires_mapping && !mapping[layer.name]);
      if (missing.length) throw new ApiError(label + " still has unmapped layers: " + missing.map((layer) => layer.name).join(", ") + ".");
      const scale = scaleText.trim() ? Number(scaleText) : stage.inspection.meters_per_unit ?? undefined;
      if (scale !== undefined && (!Number.isFinite(scale) || scale <= 0)) throw new ApiError(label + " needs a positive scale in meters per drawing unit.");
      if (scale === undefined) throw new ApiError(label + " has unknown units. Enter its scale in meters per drawing unit.");
      return { layerMap: mappedDxfLayers(stage, mapping), scale };
    };
    const aConfig = mode === "compare" && dxfA ? validate(dxfA, layerMapA, unitScaleA, "Plan A") : null;
    const bConfig = validate(dxfB, layerMapB, unitScaleB, "Plan B");
    const warnings: string[] = [...dxfB.inspection.warnings];
    try {
      let importedA: Awaited<ReturnType<typeof api.importDxf>> | null = null;
      if (dxfA && aConfig) {
        setStep("Importing mapped plan A geometry…");
        importedA = await api.importDxf(dxfProjectId, dxfA.inspection.temp_file_id, "A", aConfig.layerMap, aConfig.scale);
        warnings.push(...dxfA.inspection.warnings, ...importedA.warnings);
      }
      setStep("Importing mapped plan B geometry…");
      const importedB = await api.importDxf(dxfProjectId, dxfB.inspection.temp_file_id, "B", bConfig.layerMap, bConfig.scale);
      warnings.push(...importedB.warnings);
      const savedA: SavedLayout | null = importedA ? {
        layout_version_id: importedA.layout_version_id, version_label: "A", warnings: importedA.warnings,
      } : null;
      const savedB: SavedLayout = {
        layout_version_id: importedB.layout_version_id, version_label: "B", warnings: importedB.warnings,
      };
      return { projectId: dxfProjectId, profileId, savedA, savedB, layoutB: importedB.layout, warnings };
    } catch (error) {
      setDxfA(null); setDxfB(null); setDxfProjectId("");
      throw new ApiError("The staged DXF import did not finish. Inspect the file or files again, then retry. " + (error instanceof Error ? error.message : ""), error instanceof ApiError ? error.status : 0);
    }
  });

  const askAgnes = async (finding: RuleFinding) => {
    if (!layout || finding.status !== "FAIL" || !profileId) return;
    setBusy(true); setProgress("Agnes is preparing a candidate and the backend is verifying it…");
    setNotice(""); setNoticeKind("info"); setAgnesResult(null); setApprovalRecord(null);
    setReviewerNote(""); setOverrideConfirmed(false);
    try {
      const body = {
        layout_version_id: layout.layout_version_id,
        target_finding_key: finding.finding_key,
        objective: "Suggest a practical change that addresses this issue without creating another failing check.",
        profile_version_id: profileId,
        ...(loadedScenarioId === "scn-10-regression" ? { demo_seed: "scn-10-regression" as const } : {}),
      };
      const response = await api.agnes(body); setAgnesResult(response); setPanelTab("findings");
      setProgress("");
    } catch (error) { showError(error, "Agnes could not prepare a verified proposal."); }
    finally { setBusy(false); setProgress(""); }
  };

  const decide = async (decision: "APPROVED" | "REJECTED") => {
    const verificationId = verification?.verification_id;
    if (!verificationId) return;
    if (!reviewerNote.trim()) { showError(new ApiError("Add a short reviewer note before recording this decision."), "Add a reviewer note."); return; }
    if (decision === "APPROVED" && requiresOverride && !overrideConfirmed) {
      showError(new ApiError("Confirm the override checkbox before approving a proposal that did not resolve all checks."), "Confirm the override before approving.");
      return;
    }
    setBusy(true); setProgress("Recording the human review decision…"); setNotice(""); setNoticeKind("info");
    try {
      const record = await api.approve(verificationId, decision, reviewerNote.trim());
      setApprovalRecord(record);
      showMessage("Decision recorded by the backend: " + record.decision + ".", "success");
    } catch (error) { showError(error, "The review decision could not be recorded."); }
    finally { setBusy(false); setProgress(""); }
  };

  const downloadReport = () => {
    if (!reportData) return;
    const projectName = typeof reportData.name === "string" ? reportData.name : projectRecord?.name ?? "SafeRev project";
    const reportFindings = Array.isArray(reportData.findings) ? reportData.findings as RuleFinding[] : [];
    const reportRevisions = Array.isArray(reportData.revision_comparisons) ? reportData.revision_comparisons as ReportRevision[] : [];
    const reportAgnesRuns = Array.isArray(reportData.agnes_runs) ? reportData.agnes_runs as ReportAgnesRun[] : [];
    const approvals = Array.isArray(reportData.approvals) ? reportData.approvals as Array<{ decision: string; reviewer_note: string; decided_at: string }> : [];
    const profileName = profiles.find((item) => item.profile_version_id === reportData.profile_version_id)?.name ?? "Selected review profile";
    const failCount = reportFindings.filter((item) => item.status === "FAIL").length;
    const pendingCount = reportFindings.filter((item) => item.status === "INDETERMINATE").length;
    const lines = [
      `SAFEREV PROJECT HISTORY — ${projectName}`,
      "",
      `Report prepared: ${new Date().toLocaleString()}`,
      `Checks used: ${profileName}`,
      "",
      "SUMMARY",
      `${savedLayouts.length} saved plan version(s), ${reportRevisions.length} revision comparison(s), and ${reportFindings.length} recorded finding(s).`,
      `${failCount} finding(s) need attention; ${pendingCount} need more information.`,
      "",
      "SAVED PLAN VERSIONS",
    ];
    if (savedLayouts.length) {
      for (const saved of savedLayouts) lines.push(`- Plan ${saved.version_label}, saved ${new Date(saved.created_at).toLocaleString()} (reference ${saved.layout_version_id.slice(0, 8)}).`);
    } else lines.push("No plan versions have been saved to this project.");
    lines.push("", "CHECK RESULTS");
    if (reportFindings.length) {
      for (const finding of reportFindings) {
        const state = finding.status === "FAIL" ? "Needs attention" : finding.status === "INDETERMINATE" ? "Needs information" : "Passed";
        const severity = String(finding.severity ?? "").toLowerCase();
        const checkName = finding.rule_id.toLowerCase().replaceAll("_", " ");
        lines.push(`${state} — ${checkName}${severity ? ` (${severity} priority)` : ""}.`);
        lines.push(finding.explanation);
        if (finding.measured_value !== null && finding.measured_value !== undefined) {
          lines.push(`Measured ${finding.measured_value} ${finding.unit}${finding.required_value !== null && finding.required_value !== undefined ? `; the check requires ${finding.required_value} ${finding.unit}` : ""}.`);
        }
        if (finding.affected_elements.length) lines.push(`Plan elements involved: ${finding.affected_elements.join(", ")}.`);
        lines.push(`Reference: ${finding.finding_key}.`);
        lines.push("");
      }
    } else lines.push("No findings have been recorded yet.", "");
    lines.push("PLAN CHANGES");
    if (reportRevisions.length) {
      for (const revision of reportRevisions) {
        const changes = revision.changes.filter((change) => change.status !== "UNCHANGED");
        lines.push(`Comparison saved ${new Date(revision.created_at).toLocaleString()}.`);
        lines.push(`Compared earlier plan ${revision.layout_a_version_id.slice(0, 8)} with newer plan ${revision.layout_b_version_id.slice(0, 8)}. ${changes.length} recorded change(s).`);
        if (changes.length) {
          for (const change of changes) lines.push(`- ${change.status.toLowerCase()}: ${change.element_type} ${change.before_element_id ?? change.after_element_id ?? "plan element"}. ${change.reason}`);
        } else lines.push("No differences were reported between these versions.");
        const impacts = revision.impact_trace?.potentially_affected_rules ?? [];
        if (impacts.length) lines.push(`Checks that may be affected: ${impacts.map((impact) => `${impact.rule_id.toLowerCase().replaceAll("_", " ")} (${impact.reasons.join("; ")})`).join("; ")}.`);
        lines.push("");
      }
    } else lines.push("No revision comparisons have been saved.", "");
    lines.push("AGNES SUGGESTIONS AND VERIFICATION");
    if (reportAgnesRuns.length) {
      for (const run of reportAgnesRuns) {
        const proposal = run.result?.proposal;
        const verificationResult = run.result?.verification;
        lines.push(`${run.seeded_demo ? "Curated verification walkthrough (scripted example)" : "Agnes assistant run"} — ${run.created_at ? new Date(run.created_at).toLocaleString() : "date not recorded"}.`);
        lines.push(`What the review asked Agnes to do: ${run.objective}`);
        if (proposal) lines.push(`Suggested change: ${proposal.action.replaceAll("_", " ")} for ${proposal.element_id}. ${proposal.reason ?? "No explanation was returned."}`);
        else lines.push(`No candidate was produced. ${run.stop_reason ?? "The service did not return a proposal."}`);
        if (verificationResult) lines.push(`Verification result: ${verificationResult.status.replaceAll("_", " ")}. ${verificationResult.summary}`);
        if (run.stop_reason) lines.push(`Run note: ${run.stop_reason}`);
        if (run.seeded_demo) lines.push("This is a curated example to demonstrate regression checking; it is not output from a live AI model.");
        if (run.attempts.length) lines.push(`Agnes checked ${run.attempts.length} candidate edit(s) within this single request:`);
        for (const attempt of run.attempts) lines.push(`- Candidate check ${attempt.attempt_number}: ${attempt.status.toLowerCase()}${attempt.feedback ? `. ${attempt.feedback}` : ""}`);
        lines.push("The suggested edit was kept on a separate working copy; SafeRev did not apply it to the saved plan.", "");
      }
    } else lines.push("No Agnes runs have been recorded for this project.", "");
    lines.push("REVIEWER DECISIONS");
    if (approvals.length) for (const approval of approvals) lines.push(`- ${approval.decision.toLowerCase()} on ${new Date(approval.decided_at).toLocaleString()}: ${approval.reviewer_note}`);
    else lines.push("No reviewer decision has been recorded.");
    lines.push("", "ABOUT THESE RESULTS", "This report records the checks and project activity saved by SafeRev. These illustrative checks are not a fire-code certification and do not determine that a plan is safe.");
    const url = URL.createObjectURL(new Blob([lines.join("\r\n")], { type: "text/plain;charset=utf-8" }));
    const link = document.createElement("a");
    const slug = projectName.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "project";
    link.href = url; link.download = `saferev-${slug}-history.txt`;
    document.body.appendChild(link); link.click(); link.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const updateMap = (side: "A" | "B", name: string, value: string) => {
    const update = side === "A" ? setLayerMapA : setLayerMapB;
    update((current) => ({ ...current, [name]: value }));
  };

  const savedAOptions = savedLayouts.filter((item) => item.version_label === "A");
  const savedBOptions = savedLayouts.filter((item) => item.version_label === "B");
  const revisionHistory = Array.isArray(reportData?.revision_comparisons)
    ? reportData.revision_comparisons as ReportRevision[] : [];
  const agnesHistory = Array.isArray(reportData?.agnes_runs)
    ? reportData.agnes_runs as ReportAgnesRun[] : [];
  const matchingProjects = projects.filter((project) => project.name.toLowerCase().includes(projectQuery.trim().toLowerCase()));
  const visibleProjects = projectQuery.trim() ? matchingProjects : matchingProjects.slice(0, 8);

  const showSavedVersion = async (id: string) => {
    setSelectedSingleId(id);
    const selected = savedLayouts.find((item) => item.layout_version_id === id);
    setLayout(selected?.layout ?? null); setAssessment(null); setComparison(null); setAgnesResult(null);
    setExistingFindings([]);
    if (!id || !projectId) return;
    try { setExistingFindings((await api.findings(projectId, id)).findings); }
    catch (error) { showError(error, "Could not load findings for this plan version."); }
  };

  const chooseRevisionPair = async (aId: string, bId: string) => {
    setMode("compare"); setSelectedAId(aId); setSelectedBId(bId);
    const selected = savedLayouts.find((item) => item.layout_version_id === bId);
    setLayout(selected?.layout ?? null); setAssessment(null); setComparison(null); setAgnesResult(null);
    setExistingFindings([]);
    if (projectId) {
      try { setExistingFindings((await api.findings(projectId, bId)).findings); }
      catch (error) { showError(error, "Could not load findings for this plan version."); }
    }
    setPanelTab("changes");
  };

  const agnesPanel = agnesResult && <section id="agnes-candidate" className="agnes-result agnes-candidate-panel" aria-labelledby="agnes-candidate-title"><div className="agnes-candidate-heading"><div><p className="eyebrow">AGNES / VERIFIED WORKING COPY</p><h2 id="agnes-candidate-title">Proposal and review</h2></div><span className={verification?.status === "RESOLVED" ? "result-badge result-good" : verification ? "result-badge result-attention" : "result-badge result-pending"}>{verification?.status ?? "NO VERIFIED CANDIDATE"}</span></div><small>{agnesResult.seeded_demo ? "CURATED VERIFICATION WALKTHROUGH · NOT A LIVE AI RESPONSE" : `LIVE AGNES RUN${agnesResult.model ? " · " + agnesResult.model : ""}`} · SUGGESTION ONLY · NOT APPLIED</small><h3>{verification?.status === "RESOLVED" ? "Checks passed for this working copy" : verification ? "Reviewer attention needed" : "No verified candidate"}</h3><p>{verification?.summary ?? agnesResult.stop_reason ?? "Agnes did not return a verified candidate."}</p>{agnesResult.stop_reason && <p className="agnes-stop-reason">Run status: {agnesResult.stop_reason}</p>}{agnesResult.result?.proposal && <div className="proposal-summary"><b>Suggested action</b><p>{agnesResult.result.proposal.action.replaceAll("_"," ")} · {agnesResult.result.proposal.element_id}</p><small>{agnesResult.result.proposal.reason ?? "No explanation was returned."}</small></div>}<div className="agnes-delta"><div><b>Before</b><span>{agnesBeforeFindings.filter((item) => item.status === "FAIL").length} failing checks</span><small>{agnesBeforeFindings.length} findings</small></div><div><b>After verification</b><span>{agnesAfterFindings.filter((item) => item.status === "FAIL").length} failing checks</span><small>{agnesAfterFindings.length} findings</small></div></div>{agnesResult.result?.working_copy && <><p className="candidate-copy-label">Proposed working copy · original plan unchanged</p><LayoutSketch layout={agnesResult.result.working_copy}/></>}{agnesResult.attempts.length > 0 && <details className="attempt-history"><summary>Candidate checks · {agnesResult.attempts.length} within this Agnes request</summary><p className="attempt-history-note">Agnes may verify several candidate edits during one request. These checks are part of this run, not separate requests from you.</p><div className="attempt-history-list">{agnesResult.attempts.map((attempt) => <article className="attempt-row" key={attempt.attempt_number}><b>Candidate check {attempt.attempt_number} · {attempt.status.replaceAll("_", " ").replaceAll("-", " ")}</b><p>{attempt.feedback ?? "No additional feedback returned."}</p></article>)}</div></details>}{verification?.verification_id && <div className="review-decision"><label htmlFor="reviewer-note">Reviewer note<textarea id="reviewer-note" value={reviewerNote} onChange={(event) => setReviewerNote(event.target.value)} maxLength={1000} rows={2} placeholder="Why are you approving or rejecting this proposal?" disabled={busy || Boolean(approvalRecord)}/></label>{requiresOverride && <div className="override-box"><p>This proposal did not resolve all checks. Approval needs an override reason.</p><label><input type="checkbox" checked={overrideConfirmed} onChange={(event) => setOverrideConfirmed(event.target.checked)} disabled={busy || Boolean(approvalRecord)}/> I reviewed the remaining findings and want to record an override.</label></div>}<div className="decision-buttons"><button onClick={() => void decide("APPROVED")} disabled={busy || Boolean(approvalRecord) || !reviewerNote.trim() || requiresOverride && !overrideConfirmed}>Record approval</button><button onClick={() => void decide("REJECTED")} disabled={busy || Boolean(approvalRecord) || !reviewerNote.trim()}>Reject candidate</button></div></div>}{approvalRecord && <p className="approval-record" role="status">Decision saved: {approvalRecord.decision} · {approvalRecord.decided_at}. {approvalRecord.reviewer_note}</p>}</section>;

  return <>
    {screen === "home" ? <>
      <SprinklerCanvas />
      <a className="skip-link" href="#top">Skip to content</a>
      <div className="corner corner-tl">S</div><div className="corner corner-tr">R</div>
      <header className="app-nav story-nav">
        <button className="brand-mark" onClick={() => navigate("home")} aria-label="SafeRev home"><span>&gt;&lt;</span><b>SAFEREV</b></button>
        <nav className="story-progress" aria-label="Page sections">{storySections.map((id, index) => <button key={id} className={activeSection === index ? "progress-active" : ""} aria-label={`Go to section ${index + 1}`} aria-current={activeSection === index ? "location" : undefined} onClick={() => jumpToSection(id)}><i />{String(index + 1).padStart(2, "0")}</button>)}</nav>
        <div className="story-nav-actions"><span className={apiReady ? "connection connected" : "connection"}><i aria-hidden="true"/> {apiReady ? "Service connected" : apiReady === false ? "Service unavailable" : "Connecting"}</span><button className="menu-button" aria-expanded={menu} aria-controls="explore-menu" onClick={() => setMenu((current) => !current)}>Explore <span>{menu ? "−" : "+"}</span></button></div>
      </header>
      {menu && <aside className="explore-menu" id="explore-menu" aria-label="Explore SafeRev"><div className="menu-intro"><b>What do you need to do?</b><p>Start a review, create a project, or return to your saved projects.</p></div><button onClick={() => navigate("workspace")}>Choose or open a project <span>↗</span></button><button onClick={() => {setMenu(false);setScreen("workspace");setWorkspacePage("create");window.history.replaceState(null,"",window.location.pathname+window.location.search);window.scrollTo({top:0,behavior:"auto"});}}>Create a new project <span>+</span></button></aside>}
      <main className="story-screen">
        <section className="story-section story-hero" id="top" aria-labelledby="hero-title"><div className="story-index"><span>SEC-00 / OVERVIEW</span><span>FIRE PLAN REVISION REVIEW</span></div><div className="hero-content"><p className="eyebrow">PLANS CHANGE. REVIEWS SHOULD KEEP UP.</p><h1 id="hero-title">SAFEREV<span>.</span></h1><p className="hero-brand-line">Plan revisions, understood.</p><p>See what changed, which checks it affects, and what needs a person to decide.</p><div className="hero-scroll-hint"><span className="scroll-line"/>Scroll to explore</div></div><div className="hero-side-note"><span>AGNES / AI PLAN ASSISTANT</span><b>Propose.<br/>Verify.<br/>Review.</b><small>Humans stay in control of every decision.</small></div></section>
        <section className="story-section" id="what-it-does" aria-labelledby="what-title"><div className="story-index"><span>SEC-01 / THE IDEA</span><span>01</span></div><div className="story-split"><div><p className="eyebrow">WHAT SAFEREV DOES</p><h2 id="what-title">A clearer view<br/>of every revision.</h2></div><div className="story-body"><p className="story-lede">Review one plan or compare an earlier plan with its revision.</p><p>SafeRev checks saved geometry against the selected review profile and brings measurements, evidence and detected changes into one workspace.</p><div className="story-facts"><div><b>01</b><span>Save versions</span></div><div><b>02</b><span>Run checks</span></div><div><b>03</b><span>Trace changes</span></div></div></div></div></section>
        <section className="story-section agnes-story" id="how-it-works" aria-labelledby="agnes-story-title"><div className="story-index"><span>SEC-02 / THE ASSISTANT</span><span>02</span></div><div className="agnes-story-grid"><div className="agnes-orbit-art" aria-hidden="true"><span className="orbit-ring ring-a"/><span className="orbit-ring ring-b"/><span className="orbit-ring ring-c"/><span className="agnes-core">A</span><span className="orbit-point point-a">01</span><span className="orbit-point point-b">02</span></div><div className="agnes-story-copy"><p className="eyebrow">AI PLAN ASSISTANT / HUMAN REVIEW</p><h2 id="agnes-story-title">Meet Agnes.</h2><p className="story-lede">Agnes is the working partner at the centre of a review.</p><p>Agnes proposes a possible change on a separate working copy. SafeRev verifies that candidate against the configured checks and shows what changed. A person reviews the evidence and records any decision.</p><ol className="agnes-steps"><li><b>01</b> Agnes proposes an edit</li><li><b>02</b> The service verifies the copy</li><li><b>03</b> A reviewer decides</li></ol></div></div></section>
        <section className="story-section" id="who-benefits" aria-labelledby="who-title"><div className="story-index"><span>SEC-03 / WHO IT HELPS</span><span>03</span></div><div className="story-split"><div><p className="eyebrow">FOR FIRE-SAFETY ENGINEERS</p><h2 id="who-title">Review with<br/>the full picture.</h2></div><div className="story-body"><p className="story-lede">SafeRev helps fire-safety engineers assess plan revisions with measured findings and a clear record before sign-off.</p><div className="audience-list"><div><b>Review revisions</b><span>Compare saved plan versions and see what changed.</span></div><div><b>Trace each issue</b><span>Inspect the measurements and evidence behind findings.</span></div><div><b>Check proposed edits</b><span>Verify Agnes’s working-copy suggestions before a person decides.</span></div></div></div></div></section>
        <section className="story-section story-start" id="start" aria-labelledby="start-title"><div className="story-index"><span>SEC-04 / GET STARTED</span><span>04</span></div><div className="start-content"><p className="eyebrow">YOUR PLAN. YOUR REVIEW.</p><h2 id="start-title">Start with one<br/>clear next step.</h2><p>Create a project or open a saved one. Add a plan, choose single-plan review or an A/B comparison, then inspect the results.</p><button className="primary-button" onClick={() => navigate("workspace")}>Choose or create a project <span>↗</span></button><small>Next: add a plan, choose a review, and inspect the results.</small></div><div className="start-mark" aria-hidden="true">SR<span>→</span></div></section>
      </main>
    </> : <>
      <a className="skip-link" href="#workspace-content">Skip to workspace</a>
      <header className="app-nav workspace-nav"><button className="brand-mark" onClick={() => navigate("home")} aria-label="Return to SafeRev overview"><span>&gt;&lt;</span><b>SAFEREV</b></button><div className="workspace-nav-title">{projectRecord?.name ?? "Review workspace"}</div><nav aria-label="Workspace navigation"><button onClick={() => setWorkspacePage("projects")} className={workspacePage === "projects" || workspacePage === "create" ? "nav-active" : ""}>Projects</button><button onClick={() => setWorkspacePage("review")} className={workspacePage === "review" ? "nav-active" : ""} disabled={!projectId}>Review</button><button onClick={() => setWorkspacePage("add-plans")} className={workspacePage === "add-plans" ? "nav-active" : ""} disabled={!projectId}>Add plans</button><button onClick={() => setWorkspacePage("history")} className={workspacePage === "history" ? "nav-active" : ""} disabled={!projectId}>Activity</button></nav><span className={apiReady ? "connection connected" : "connection"}><i aria-hidden="true"/> {apiReady ? "Connected" : apiReady === false ? "Offline" : "Connecting"}</span></header>
      <main className={`workspace-page workspace-${workspacePage}`} id="workspace-content">
        {workspacePage === "projects" && <section className="projects-page page-enter"><div className="page-heading"><p className="eyebrow">SAFEREV / PROJECTS</p><h1>Choose a review.</h1><p>Open a saved project or start a new one. Your plans and review history stay together.</p></div><div className="projects-actions"><button className="primary-button" onClick={() => { setNotice(""); setWorkspacePage("create"); }}>Create a new project <span>+</span></button><label className="project-search"><span>Find a saved project</span><input type="search" value={projectQuery} onChange={(event) => setProjectQuery(event.target.value)} placeholder="Search project names" /></label><button className="quiet-button" onClick={() => void loadConnection()} disabled={connectionBusy}>{connectionBusy ? "Refreshing…" : "Refresh projects"}</button></div><div className="project-list" aria-live="polite">{visibleProjects.map((project) => <button className="project-row" key={project.project_id} onClick={() => void openProject(project.project_id)} disabled={busy}><span className="project-row-main"><b>{project.name}</b><small>{project.layout_a_version_id || project.layout_b_version_id ? "Plans saved" : "No plans yet"} · Updated {new Date(project.created_at).toLocaleDateString()}</small></span><span className="project-row-arrow">Open <b>↗</b></span></button>)}{visibleProjects.length === 0 && <div className="panel-empty"><b>{apiReady ? "No matching projects" : "Waiting for the review service"}</b><p>{apiReady ? "Try another search or create a project." : "Reconnect to load saved projects."}</p></div>}</div>{projects.length > visibleProjects.length && !projectQuery.trim() && <p className="field-help">Showing the 8 most recent projects. Search to find an older one.</p>}</section>}
        {workspacePage === "create" && <section className="create-page page-enter"><button className="back-link" onClick={() => setWorkspacePage("projects")}>← All projects</button><div className="create-page-grid"><div className="page-heading"><p className="eyebrow">SAFEREV / NEW PROJECT</p><h1>A place for this review.</h1><p>Name the project and choose its review profile. You can add a plan in the next step.</p></div><div className="create-form"><label htmlFor="new-project-name">Project name</label><input id="new-project-name" value={newProjectName} onChange={(event) => setNewProjectName(event.target.value)} maxLength={120} placeholder="For example, North wing revision" /><label htmlFor="profile">Review profile</label><select id="profile" value={profileId} onChange={(event) => setProfileId(event.target.value)} disabled={!apiReady || !profiles.length}>{profiles.map((profile) => <option key={profile.profile_version_id} value={profile.profile_version_id}>{profile.name}</option>)}</select><p className="field-help">A profile supplies the checks and requirements used by the review service.</p><button className="primary-button" onClick={() => void createProject()} disabled={!apiReady || busy || !newProjectName.trim() || !profileId}>{busy ? "Creating project…" : "Create and continue"}<span>↗</span></button></div></div></section>}
        {workspacePage === "opening" && <section className="opening-page page-enter" role="status"><div className="opening-indicator"><span/><span/><span/></div><p className="eyebrow">SAFEREV / WORKING</p><h1>{progress || "Opening your review…"}</h1><p>Loading saved plans and activity.</p></section>}
        {workspacePage === "review" && <section className="review-page page-enter"><div className="review-page-head"><div><p className="eyebrow">SAFEREV / REVIEW</p><h1>{projectRecord?.name ?? "Plan review"}</h1><p>{layout ? `${layout.elements.length} plan elements · ${layout.units}` : "Add a saved plan to see its geometry and findings."}</p></div><div className="review-head-actions">{reportData && <button className="quiet-button" onClick={downloadReport}>Download project history ↓</button>}<button className="quiet-button" onClick={() => setWorkspacePage("projects")}>Switch project</button></div></div>{!projectId && <div className="review-empty"><p>Select a saved project or create a new one to start.</p><button className="primary-button" onClick={() => setWorkspacePage("projects")}>Choose project <span>↗</span></button></div>}
          <div className="workspace-grid"><section className="plan-panel" aria-label="Plan drawing and review controls"><div className="review-controls"><fieldset className="review-mode"><legend>Review type</legend><div className="mode-switch"><button type="button" className={mode === "single" ? "chosen" : ""} aria-pressed={mode === "single"} onClick={() => changeMode("single")}>Single plan</button><button type="button" className={mode === "compare" ? "chosen" : ""} aria-pressed={mode === "compare"} onClick={() => changeMode("compare")}>A / B revision</button></div></fieldset><div className="version-selectors">{mode === "compare" ? <><label>Earlier plan A<select value={selectedAId} onChange={(event) => { setSelectedAId(event.target.value); setAssessment(null); setComparison(null); }}>{savedAOptions.map((item) => <option key={item.layout_version_id} value={item.layout_version_id}>{new Date(item.created_at).toLocaleString()} · {item.layout_version_id.slice(0, 8)}</option>)}</select></label><label>Current plan B<select value={selectedBId} onChange={(event) => { setSelectedBId(event.target.value); const item = savedLayouts.find((saved) => saved.layout_version_id === event.target.value); setLayout(item?.layout ?? null); setAssessment(null); setComparison(null); }}>{savedBOptions.map((item) => <option key={item.layout_version_id} value={item.layout_version_id}>{new Date(item.created_at).toLocaleString()} · {item.layout_version_id.slice(0, 8)}</option>)}</select></label></> : <label>Plan version<select value={selectedSingleId} onChange={(event) => void showSavedVersion(event.target.value)}>{savedLayouts.map((item) => <option key={item.layout_version_id} value={item.layout_version_id}>Plan {item.version_label} · {new Date(item.created_at).toLocaleString()} · {item.layout_version_id.slice(0, 8)}</option>)}</select></label>}</div></div><div className="plan-canvas">{layout ? <LayoutSketch layout={layout}/> : <div className="empty-plan"><span>⌖</span><b>{projectId ? "Add a plan to this project" : "Choose a project"}</b><p>The selected plan drawing will appear here, with findings alongside it.</p><button className="quiet-button" onClick={() => projectId ? setWorkspacePage("add-plans") : setWorkspacePage("projects")}>{projectId ? "Add a plan" : "Choose project"} ↗</button></div>}</div><div className="plan-actions"><button className="primary-button" onClick={() => void runSavedReview()} disabled={!apiReady || busy || !projectId || !savedLayouts.length}>{busy ? "Reviewing…" : mode === "compare" ? "Compare plans and run checks" : "Run plan checks"}<span>↗</span></button><button className="quiet-button" onClick={() => setWorkspacePage("add-plans")} disabled={!projectId}>Add plan</button><small>Results come from the review service.</small></div>{reviewWarnings.length > 0 && <details className="review-warnings"><summary>Import notes · {reviewWarnings.length}</summary><ul>{reviewWarnings.map((warning,index) => <li key={index}>{warning}</li>)}</ul></details>}</section>
          <aside className="findings-panel" aria-label="Review findings and changes"><div className="findings-summary"><p className="eyebrow">{assessment ? "BACKEND REVIEW" : "PROJECT REVIEW"}</p><h2>{assessment ? headingStatus : findings.length ? "Saved findings" : "Ready for review"}</h2><p>{assessment?.outcome?.replaceAll("_"," ") ?? (projectId ? "Run checks on the selected plan to load findings and changes." : "Choose a project to begin.")}</p><div className="summary-counts"><span>{findings.length} findings</span><span>{failCount} need attention</span><span>{indeterminateCount} need input</span></div></div><div className="panel-tabs" role="tablist" aria-label="Review result panels"><button role="tab" aria-selected={panelTab === "findings"} onClick={() => setPanelTab("findings")}>Findings</button><button role="tab" aria-selected={panelTab === "changes"} onClick={() => setPanelTab("changes")}>Changes</button><button role="tab" aria-selected={panelTab === "activity"} onClick={() => setPanelTab("activity")}>Activity</button></div><div className="panel-content" role="tabpanel">{panelTab === "findings" && <>{findings.length ? findings.map((finding) => <article className="finding-card" key={finding.finding_id}><div className="finding-card-top"><span className={"finding-state state-" + finding.status.toLowerCase()}>{finding.status}</span><span>{finding.severity}</span></div><b>{finding.rule_id} · {finding.finding_key}</b><p>{finding.explanation}</p>{finding.measured_value !== null && <small>Measured {finding.measured_value} {finding.unit}{finding.required_value !== null ? ` · required ${finding.required_value} ${finding.unit}` : ""}</small>}<details className="finding-evidence"><summary>Evidence · {finding.affected_elements.length} elements</summary><p>{finding.affected_elements.join(", ") || "No affected element IDs were returned."}</p><pre>{JSON.stringify({geometry:finding.evidence_geometry,metrics:finding.evidence_metrics},null,2)}</pre></details>{finding.status === "FAIL" && <button className="agnes-link" onClick={() => void askAgnes(finding)} disabled={busy || !apiReady}>Ask Agnes about this finding</button>}</article>) : <div className="panel-empty"><b>No findings to show yet</b><p>Run checks on the selected saved plan to see results from the service.</p></div>}{agnesResult && <div className="agnes-inline-note" role="status"><span>Agnes returned a proposal and verification result below the plan review.</span><button type="button" onClick={() => document.getElementById("agnes-candidate")?.scrollIntoView({behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start"})}>View Agnes result ↓</button></div>}</>}{panelTab === "changes" && <div className="change-panel">{comparison ? <><div className="change-overview"><b>{comparison.changes.length} changes found</b><span>{comparison.changes.filter((item) => item.status === "ADDED").length} added · {comparison.changes.filter((item) => item.status === "REMOVED").length} removed · {comparison.changes.filter((item) => item.status === "MODIFIED" || item.status === "RELOCATED").length} changed</span></div>{comparison.changes.filter((item) => item.status !== "UNCHANGED").map((change,index) => <article className="change-card" key={`${change.status}-${index}`}><span>{change.status.toLowerCase()}</span><b>{change.element_type} · {change.before_element_id ?? change.after_element_id ?? "Plan element"}</b><p>{change.reason}</p></article>)}<p className="scope-note">{comparison.impact_trace.full_evaluation_note}</p></> : revisionHistory.length ? revisionHistory.slice().reverse().map((item) => <article className="history-card" key={item.diff_id}><div><b>Plan A → Plan B</b><small>{new Date(item.created_at).toLocaleString()}</small></div><p>{item.changes.filter((change) => change.status !== "UNCHANGED").length} recorded changes · {item.layout_a_version_id.slice(0,8)} → {item.layout_b_version_id.slice(0,8)}</p><button className="quiet-button" onClick={() => void chooseRevisionPair(item.layout_a_version_id,item.layout_b_version_id)}>Open comparison</button></article>) : <div className="panel-empty"><b>No revision comparison yet</b><p>Choose plan A and plan B, then run a comparison.</p></div>}</div>}{panelTab === "activity" && <div className="activity-panel">{agnesHistory.slice().reverse().map((run,index) => <article className="history-card" key={run.run_id ?? index}><b>Agnes run</b><small>{run.created_at ? new Date(run.created_at).toLocaleString() : "Saved in project history"}</small><pre>{JSON.stringify(run,null,2)}</pre></article>)}{revisionHistory.slice().reverse().map((item) => <button className="activity-row" key={item.diff_id} onClick={() => void chooseRevisionPair(item.layout_a_version_id,item.layout_b_version_id)}><span className="activity-dot"/><span><b>Revision comparison</b><small>{new Date(item.created_at).toLocaleString()} · {item.changes.filter((change) => change.status !== "UNCHANGED").length} changes</small></span><span>↗</span></button>)}{!agnesHistory.length && !revisionHistory.length && <div className="panel-empty"><b>No activity saved yet</b><p>Agnes runs and revision comparisons will appear here.</p></div>}{reportData && <button className="quiet-button panel-download" onClick={downloadReport}>Download project history</button>}</div>}</div>{progress && <p className="operation-status" role="status" aria-live="polite"><span className="status-pulse" aria-hidden="true"/>{progress}</p>}{notice && <div ref={noticeRef} className={"notice notice-" + noticeKind} role={noticeKind === "error" ? "alert" : "status"} tabIndex={noticeKind === "error" ? -1 : undefined}>{notice}</div>}{!apiReady && <div className="connection-recovery"><p>{apiReady === false ? "The review service is unavailable. Start the backend, then retry." : "Connecting to the review service…"}</p>{apiReady === false && <button type="button" onClick={() => void loadConnection()} disabled={connectionBusy}>Retry connection</button>}</div>}<p className="scope-note workspace-scope">Illustrative checks only. SafeRev does not certify code compliance or determine that a plan is safe.</p></aside></div>{agnesPanel}
        </section>}
        {workspacePage === "add-plans" && <section className="add-plans-page page-enter"><button className="back-link" onClick={() => setWorkspacePage("review")}>← Back to review</button><div className="page-heading"><p className="eyebrow">SAFEREV / ADD PLANS</p><h1>Bring in a plan.</h1><p>Add a SafeRev JSON plan or inspect a CAD DXF drawing. Select the review type first.</p></div><section className="add-plans-card"><fieldset className="review-mode"><legend>Review type</legend><div className="mode-switch"><button type="button" className={mode === "single" ? "chosen" : ""} aria-pressed={mode === "single"} onClick={() => changeMode("single")}>Single plan</button><button type="button" className={mode === "compare" ? "chosen" : ""} aria-pressed={mode === "compare"} onClick={() => changeMode("compare")}>A / B revision</button></div></fieldset><div className="source-select"><span>File format</span><div className="mode-switch format-switch" role="group" aria-label="Plan file format"><button type="button" className={sourceMode === "json" ? "chosen" : ""} aria-pressed={sourceMode === "json"} onClick={() => changeSource("json")}>SafeRev JSON</button><button type="button" className={sourceMode === "dxf" ? "chosen" : ""} aria-pressed={sourceMode === "dxf"} onClick={() => changeSource("dxf")}>CAD DXF</button></div></div>{sourceMode === "json" ? <><div className="upload-area">{mode === "single" ? <label className="file-control">Plan file (.json)<input type="file" accept="application/json,.json" onChange={(event) => {setSingleFile(event.target.files?.[0] ?? null);setNotice("");}}/><span>{singleFile?.name ?? "Choose a plan file"}</span></label> : <><label className="file-control">Earlier plan A (.json)<input type="file" accept="application/json,.json" onChange={(event) => setFileA(event.target.files?.[0] ?? null)}/><span>{fileA?.name ?? "Choose plan A"}</span></label><label className="file-control">Current plan B (.json)<input type="file" accept="application/json,.json" onChange={(event) => setFileB(event.target.files?.[0] ?? null)}/><span>{fileB?.name ?? "Choose plan B"}</span></label></>}</div><button className="primary-button" onClick={() => void loadJsonFiles()} disabled={!apiReady || busy || !projectId}>{busy ? "Saving and reviewing…" : "Save plans and run review"}<span>↗</span></button></> : <><p className="drawer-help">Inspect layers, map each supported layer to a plan type, then confirm drawing units before import.</p><div className="upload-area">{mode === "single" ? <label className="file-control">Plan file (.dxf)<input type="file" accept=".dxf,application/dxf,application/octet-stream" onChange={(event) => {setDxfBFile(event.target.files?.[0] ?? null);setDxfB(null);setLayerMapB({});}}/><span>{dxfBFile?.name ?? "Choose a DXF file"}</span></label> : <><label className="file-control">Earlier plan A (.dxf)<input type="file" accept=".dxf,application/dxf,application/octet-stream" onChange={(event) => {setDxfAFile(event.target.files?.[0] ?? null);setDxfA(null);setLayerMapA({});}}/><span>{dxfAFile?.name ?? "Choose plan A"}</span></label><label className="file-control">Current plan B (.dxf)<input type="file" accept=".dxf,application/dxf,application/octet-stream" onChange={(event) => {setDxfBFile(event.target.files?.[0] ?? null);setDxfB(null);setLayerMapB({});}}/><span>{dxfBFile?.name ?? "Choose plan B"}</span></label></>}</div><button className="secondary-button" onClick={() => void inspectDxfFiles()} disabled={!apiReady || busy || !projectId}>{busy ? "Inspecting…" : "Inspect DXF layers"}</button>{mode === "compare" && dxfA && <DxfLayerMapper label="Plan A" staged={dxfA} mapping={layerMapA} onMapping={(name,value) => updateMap("A",name,value)} unitScale={unitScaleA} onUnitScale={setUnitScaleA} disabled={busy}/>}{dxfB && <DxfLayerMapper label="Plan B" staged={dxfB} mapping={layerMapB} onMapping={(name,value) => updateMap("B",name,value)} unitScale={unitScaleB} onUnitScale={setUnitScaleB} disabled={busy}/>}{(dxfB || mode === "compare" && dxfA) && <button className="primary-button" onClick={() => void importDxfReview()} disabled={busy || !apiReady}>{busy ? "Importing…" : "Import plans and run review"}<span>↗</span></button>}</>}<div className="sample-loader"><label htmlFor="scenario">Choose a backend sample</label><select id="scenario" value={scenarioId} onChange={(event) => setScenarioId(event.target.value)} disabled={!apiReady || !availableScenarios.length}>{availableScenarios.map((scenario) => <option key={scenario.scenario_id} value={scenario.scenario_id}>{scenario.title} · {scenario.supported_flow === "ab_revision" ? "A/B comparison" : "single plan"}</option>)}</select>{currentScenario && <div className="sample-brief"><b>{currentScenario.description}</b><p>{currentScenario.purpose}</p><small>Limitations: {currentScenario.limitations}</small></div>}<button className="quiet-button" onClick={() => void loadSample()} disabled={busy || !apiReady || !scenarioId}>Create sample project and run checks</button></div>{progress && <p className="operation-status" role="status">{progress}</p>}{notice && <div className={"notice notice-" + noticeKind} role={noticeKind === "error" ? "alert" : "status"}>{notice}</div>}</section></section>}
        {workspacePage === "history" && <section className="history-page page-enter"><button className="back-link" onClick={() => setWorkspacePage("review")}>← Back to review</button><div className="page-heading"><p className="eyebrow">SAFEREV / PROJECT ACTIVITY</p><h1>Review history.</h1><p>Saved comparisons and Agnes runs for {projectRecord?.name ?? "this project"}.</p></div><div className="history-list">{revisionHistory.slice().reverse().map((item) => <article className="history-card" key={item.diff_id}><div><b>Plan A → Plan B comparison</b><small>{new Date(item.created_at).toLocaleString()}</small></div><p>{item.changes.filter((change) => change.status !== "UNCHANGED").length} changes · {item.layout_a_version_id.slice(0,8)} → {item.layout_b_version_id.slice(0,8)}</p><button className="quiet-button" onClick={() => {void chooseRevisionPair(item.layout_a_version_id,item.layout_b_version_id);setWorkspacePage("review");}}>Open this comparison</button></article>)}{agnesHistory.slice().reverse().map((run,index) => <article className="history-card" key={run.run_id ?? index}><div><b>Agnes assistant run</b><small>{run.created_at ? new Date(run.created_at).toLocaleString() : "Saved in project history"}</small></div><pre>{JSON.stringify(run,null,2)}</pre></article>)}{!revisionHistory.length && !agnesHistory.length && <div className="panel-empty"><b>No saved activity yet</b><p>Once you compare revisions or run Agnes, those records will be shown here.</p></div>}{reportData && <button className="quiet-button" onClick={downloadReport}>Download project history ↓</button>}</div></section>}
      </main>
    </>}
  </>;
}

export { ReviewBoundary };
