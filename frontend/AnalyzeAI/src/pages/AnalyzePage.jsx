import React, { useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { AlertCircle, ArrowLeft, Ban, FileBarChart2, RotateCcw } from "lucide-react";
import AppLayout from "@/layouts/AppLayout";
import Dropzone from "@/components/Dropzone";
import RunSettings from "@/components/RunSettings";
import PipelineTimeline, { PENDING, RUNNING, DONE, ERROR } from "@/components/PipelineTimeline";
import ReportDashboard from "@/components/ReportDashboard";
import ReportDownload from "@/components/ReportDownload";
import Button from "@/components/ui/button";
import DatasetChat from "@/components/DatasetChat";
import { analyzeCsv, subscribeToJobStream, fetchJob, fetchJobResult, cancelJob } from "@/lib/api";

const AGENTS = [
  {
    id: 1,
    name: "Structural profiler",
    plain: "Reads the file and counts rows, columns, blanks and repeated lines.",
  },
  {
    id: 2,
    name: "Semantic tagging",
    plain: "Decides what each column means, such as an amount, a date or a product name.",
  },
  {
    id: 3,
    name: "Preprocessing",
    plain: "Reads amounts and dates, tidies labels, and flags gaps without changing your numbers.",
  },
  {
    id: 4,
    name: "Statistics & visualization",
    plain: "Works out totals, best sellers and trends, and draws the charts.",
  },
  {
    id: 5,
    name: "Quality guardrail",
    plain: "Cross-checks every number against the source before anything ships.",
  },
  {
    id: 6,
    name: "Report assembly",
    plain: "Writes the narrative from verified facts and compiles your report.",
  },
];

const DEFAULT_RUN_CONFIG = {
  preprocessingProfile: "balanced",
  // Blank means "use the limit that belongs to the chosen profile".
  currencyMaxAbsValue: "",
  reconciliationAbsTol: "",
};

const toNumberOrNull = (value) => {
  if (value === "" || value == null) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
};

const buildAnalysisConfig = (config) => {
  const preprocessingConfig = {};
  const currencyMaxAbsValue = toNumberOrNull(config.currencyMaxAbsValue);
  const reconciliationAbsTol = toNumberOrNull(config.reconciliationAbsTol);

  if (currencyMaxAbsValue != null) preprocessingConfig.currency_max_abs_value = currencyMaxAbsValue;
  if (reconciliationAbsTol != null) preprocessingConfig.reconciliation_abs_tol = reconciliationAbsTol;

  return {
    preprocessingProfile: config.preprocessingProfile || "balanced",
    preprocessingConfig,
  };
};

const agentIdFromLabel = (label) => Number((/\d+/.exec(label || "") || [])[0]);

export default function AnalyzePage() {
  const navigate = useNavigate();
  const { jobId: routeJobId } = useParams();

  const [file, setFile] = useState(null);
  const [phase, setPhase] = useState("upload");
  const [historyLoading, setHistoryLoading] = useState(false);
  const [loadedJobName, setLoadedJobName] = useState(null);
  const [runConfig, setRunConfig] = useState({ ...DEFAULT_RUN_CONFIG });
  const [agentStates, setAgentStates] = useState(
    AGENTS.map((a) => ({ ...a, status: PENDING, duration: null, summary: null }))
  );
  const [elapsedTotal, setElapsedTotal] = useState(0);
  const [jobId, setJobId] = useState(null);
  const [result, setResult] = useState(null);
  const [errorMessage, setErrorMessage] = useState(null);
  const [cancelling, setCancelling] = useState(false);

  const eventSourceRef = useRef(null);
  const timerRef = useRef(null);
  const agentStartRef = useRef({});
  const runStatusRef = useRef("idle");
  const liveJobIdRef = useRef(null);

  const closeStream = () => {
    eventSourceRef.current?.close();
    eventSourceRef.current = null;
    if (timerRef.current) { clearInterval(timerRef.current); timerRef.current = null; }
  };

  useEffect(() => () => closeStream(), []);

  // Each phase is a new screen, so start it from the top.
  useEffect(() => { window.scrollTo(0, 0); }, [phase]);

  useEffect(() => {
    if (!routeJobId) return;
    // A just-finished live run navigates to its own /analyze/:jobId so the URL
    // reflects the report (see finish() below) — the result is already loaded
    // at that point, so skip the network refetch instead of flashing back to
    // the upload screen while it reloads data we already have.
    if (routeJobId === liveJobIdRef.current && runStatusRef.current === "done") return;

    let cancelled = false;

    (async () => {
      setHistoryLoading(true);
      setErrorMessage(null);
      setResult(null);
      setPhase("upload");
      setFile(null);
      setLoadedJobName(null);
      closeStream();

      try {
        const [job, data] = await Promise.all([fetchJob(routeJobId), fetchJobResult(routeJobId)]);
        if (cancelled) return;

        setJobId(routeJobId);
        setLoadedJobName(job?.filename || "historical analysis");
        setElapsedTotal(0);

        // Mirrors the live-run "pipeline_finished" handling below: an agent can catch
        // its own error and the pipeline still reaches END "successfully" with no
        // report (see agent_3.py's dedup-survival guardrail for a concrete example).
        // job.status is "completed" either way, so without this check a job that
        // aborted mid-run renders as a normal, silently empty report here — no
        // charts, no quality score, no indication anything went wrong.
        const errs = data?.errors;
        if (Array.isArray(errs) && errs.length > 0 && !data?.report?.available) {
          runStatusRef.current = "error";
          setErrorMessage(errs[0] || "Analysis failed.");
          setPhase("error");
          return;
        }

        setResult(data);
        setAgentStates(AGENTS.map((a) => ({ ...a, status: DONE, duration: null, summary: null })));
        runStatusRef.current = "done";
        setPhase("done");
      } catch (err) {
        if (cancelled) return;
        // A cancelled job has no result payload — show it as cancelled, not a load error.
        try {
          const job = await fetchJob(routeJobId);
          if (!cancelled && job?.status === "cancelled") {
            setJobId(routeJobId);
            setLoadedJobName(job?.filename || "historical analysis");
            runStatusRef.current = "cancelled";
            setPhase("cancelled");
            return;
          }
        } catch { /* fall through to the generic error below */ }
        if (cancelled) return;
        setErrorMessage(err.message || "Failed to load the saved analysis.");
        setPhase("error");
      } finally {
        if (!cancelled) setHistoryLoading(false);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [routeJobId]);

  const markAgent = (id, patch) => setAgentStates((p) => p.map((a) => (a.id === id ? { ...a, ...patch } : a)));

  const fail = (message) => {
    runStatusRef.current = "error";
    closeStream();
    setErrorMessage(message);
    setPhase("error");
    setAgentStates((p) => p.map((a) => (a.status === RUNNING ? { ...a, status: ERROR } : a)));
  };

  const finish = async (id) => {
    runStatusRef.current = "done";
    // Close our end the instant "completed" arrives, before the async result
    // fetch below — otherwise the EventSource sits open across that await and
    // can auto-reconnect (browsers treat a server-closed SSE connection as
    // dropped) and replay the whole event log, re-triggering this handler.
    closeStream();
    try {
      const data = await fetchJobResult(id);
      setResult(data);
      setPhase("done");
      // Move the URL to /analyze/:jobId now that there's a finished report to
      // show at it — matches how History/Profile link to a completed job, and
      // means refreshing or sharing the link lands back on this report instead
      // of a blank upload screen.
      if (!routeJobId) navigate(`/analyze/${id}`, { replace: true });
    } catch (err) {
      runStatusRef.current = "error";
      setErrorMessage(err.message || "Failed to load the analysis result.");
      setPhase("error");
    }
  };

  const handleCancel = async () => {
    const id = liveJobIdRef.current || jobId;
    if (!id || cancelling) return;
    setCancelling(true);
    try {
      await cancelJob(id);
      // The pipeline_cancelled SSE event drives the phase change; this is just
      // a fallback in case the stream has already dropped.
      setTimeout(() => {
        if (runStatusRef.current === "running") {
          runStatusRef.current = "cancelled";
          closeStream();
          setPhase("cancelled");
        }
      }, 8000);
    } catch (err) {
      setCancelling(false);
      setErrorMessage(err.message || "Couldn't cancel the analysis.");
    }
  };

  const handleStreamEvent = (id, name, data) => {
    if (name === "progress" && data.agent) {
      const agentId = agentIdFromLabel(data.agent);
      if (data.status === "running") {
        agentStartRef.current[agentId] = Date.now();
        markAgent(agentId, { status: RUNNING });
      } else if (data.status === "completed") {
        const started = agentStartRef.current[agentId];
        const duration = started ? ((Date.now() - started) / 1000).toFixed(1) : null;
        markAgent(agentId, { status: DONE, duration });
      }
      return;
    }
    if (name === "charts_generated") {
      markAgent(4, { summary: `Charts made: ${data.detail?.count ?? 0}` });
      return;
    }
    if (name === "validation_passed") {
      markAgent(5, { summary: `Checks passed, ${data.detail?.score ?? "?"} out of 100` });
      return;
    }
    if (name === "validation_failed") {
      markAgent(5, { status: ERROR, summary: "A check did not pass, so no report will be made" });
      return;
    }
    if (name === "report_generated") {
      markAgent(6, { summary: "Report generated" });
      return;
    }
    if (name === "pipeline_failed") {
      fail(data.message || "Pipeline failed.");
      return;
    }
    if (name === "pipeline_cancelled") {
      runStatusRef.current = "cancelled";
      closeStream();
      setCancelling(false);
      setPhase("cancelled");
      return;
    }
    if (name === "error") {
      fail(data.message || "Stream error.");
      return;
    }
    if (name === "pipeline_finished") {
      // An agent can catch its own error and still return normally (e.g. a file
      // that fails to parse) — the pipeline then "finishes" gracefully with no
      // report, using the SAME event name as a real success. Without this check
      // the "completed" event below routes to finish(), which never touches
      // agentStates — so whichever agent was mid-run stays stuck on its spinner
      // forever even though the run is actually over.
      const errs = data.detail?.errors;
      if (Array.isArray(errs) && errs.length > 0 && !data.detail?.has_report) {
        fail(errs[0] || "Analysis failed.");
      }
      return;
    }
    if (name === "completed") {
      finish(id);
    }
  };

  const runPipeline = async () => {
    if (!file) return;
    runStatusRef.current = "running";
    setPhase("running");
    setErrorMessage(null);
    setResult(null);
    setCancelling(false);
    agentStartRef.current = {};
    setAgentStates(AGENTS.map((a) => ({ ...a, status: PENDING, duration: null, summary: null })));

    const startTime = Date.now();
    timerRef.current = setInterval(() => setElapsedTotal(Math.floor((Date.now() - startTime) / 1000)), 1000);

    try {
      const analysisConfig = buildAnalysisConfig(runConfig);
      const { job_id, stream_url } = await analyzeCsv(file, analysisConfig);
      liveJobIdRef.current = job_id;
      setJobId(job_id);
      eventSourceRef.current = subscribeToJobStream(stream_url, {
        onEvent: (name, data) => handleStreamEvent(job_id, name, data),
        onError: () => {
          if (runStatusRef.current === "running") fail("Lost connection to the analysis stream.");
        },
      });
    } catch (err) {
      fail(err.message || "Failed to start the analysis.");
    }
  };

  const reset = () => {
    runStatusRef.current = "idle";
    closeStream();
    setFile(null); setPhase("upload"); setElapsedTotal(0);
    setJobId(null); setResult(null); setErrorMessage(null);
    setLoadedJobName(null);
    setHistoryLoading(false);
    setCancelling(false);
    navigate("/analyze");
    setAgentStates(AGENTS.map(a => ({ ...a, status: PENDING, duration: null, summary: null })));
  };

  const doneCount = agentStates.filter((a) => a.status === DONE).length;
  const progressPct = (doneCount / AGENTS.length) * 100;
  const analysisReady = Boolean(jobId && agentStates.some((agent) => agent.id === 6 && agent.status === DONE));
  const openAnalysis = () => {
    if (jobId) navigate(`/analyze/${jobId}`);
  };

  /* ── UPLOAD ─────────────────────────────────────────────────────────────*/
  if (phase === "upload" && !routeJobId && !historyLoading) {
    return (
      <AppLayout size="content">
        <h1 className="text-3xl font-bold">New analysis</h1>
        <p className="mt-2 text-ink-secondary">
          Upload your sales as a CSV file with a date and an amount on each line.
        </p>
        <div className="mt-8 flex flex-col gap-4">
          <Dropzone file={file} onFile={setFile} onClear={() => setFile(null)} />
          <RunSettings config={runConfig} onChange={setRunConfig} />
          <Button size="lg" onClick={runPipeline} disabled={!file} className="mt-2">
            {file ? "Analyze this file" : "Choose a file to start"}
          </Button>
        </div>
      </AppLayout>
    );
  }

  const fileName = loadedJobName || file?.name;

  /* ── RUNNING ────────────────────────────────────────────────────────────*/
  if (phase === "running") {
    return (
      <AppLayout size="content">
        <h1 className="text-3xl font-bold [overflow-wrap:anywhere]">Analyzing {fileName}</h1>
        <p className="mt-2 text-ink-secondary">This usually takes 30 to 90 seconds.</p>

        <div
          role="progressbar" aria-label="Steps complete" aria-valuemin={0} aria-valuemax={AGENTS.length} aria-valuenow={doneCount}
          className="mt-8 h-1.5 overflow-hidden rounded-full bg-raised"
        >
          <div className="h-full bg-accent transition-[width] duration-500 ease-out-quart" style={{ width: `${progressPct}%` }} />
        </div>
        <p className="tnum mt-2 text-sm text-ink-muted">
          {doneCount} of {AGENTS.length} steps complete, {elapsedTotal}s so far
        </p>

        <div className="mt-6">
          <PipelineTimeline agents={agentStates} elapsedTotal={elapsedTotal} />
        </div>

        <div className="mt-6">
          {analysisReady ? (
            <Button size="lg" onClick={openAnalysis}><FileBarChart2 size={18} aria-hidden="true" /> View results</Button>
          ) : (
            <Button variant="secondary" onClick={handleCancel} disabled={cancelling}>
              <Ban size={16} aria-hidden="true" /> {cancelling ? "Cancelling…" : "Cancel analysis"}
            </Button>
          )}
          {cancelling && <p role="status" className="mt-2 text-sm text-ink-muted">Stopping after the current step finishes.</p>}
          {errorMessage && <p role="alert" className="mt-2 text-sm text-danger">{errorMessage}</p>}
        </div>
      </AppLayout>
    );
  }

  /* ── CANCELLED / ERROR ──────────────────────────────────────────────────*/
  if (phase === "cancelled" || phase === "error") {
    const failed = phase === "error";
    const Icon = failed ? AlertCircle : Ban;
    return (
      <AppLayout size="content">
        <Icon size={28} aria-hidden="true" className={failed ? "text-danger" : "text-ink-muted"} />
        <h1 className="mt-4 text-3xl font-bold">{failed ? "The analysis did not finish" : "Analysis cancelled"}</h1>
        <p role={failed ? "alert" : undefined} className="mt-2 text-ink-secondary [overflow-wrap:anywhere]">
          {failed
            ? String(errorMessage).replace(/^Agent\s?\d:\s*/, "")
            : `You stopped this run${fileName ? ` of ${fileName}` : ""}, so no report was made.`}
        </p>
        <Button onClick={reset} className="mt-6"><RotateCcw size={16} aria-hidden="true" /> Start a new analysis</Button>
      </AppLayout>
    );
  }

  /* ── DONE ───────────────────────────────────────────────────────────────*/
  if (phase === "done" && result) {
    return (
      <AppLayout>
        <button
          type="button" onClick={reset}
          className="inline-flex items-center gap-2 text-sm font-medium text-accent-ink underline-offset-4 hover:underline"
        >
          <ArrowLeft size={16} aria-hidden="true" /> New analysis
        </button>
        <div className="mb-8 mt-6 flex flex-wrap items-start justify-between gap-x-6 gap-y-4">
          <h1 className="min-w-0 text-3xl font-bold [overflow-wrap:anywhere]">{fileName}</h1>
          {result.report?.available && <ReportDownload jobId={jobId} />}
        </div>
        <ReportDashboard reportData={result} />
        <DatasetChat jobId={jobId} />
      </AppLayout>
    );
  }

  return (
    <AppLayout>
      <p role="status" className="py-12 text-center text-ink-secondary">Loading analysis…</p>
    </AppLayout>
  );
}
