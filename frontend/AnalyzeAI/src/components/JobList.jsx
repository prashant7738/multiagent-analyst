import React, { useState } from "react";
import { Link } from "react-router-dom";
import { Download, Loader2, Trash2 } from "lucide-react";
import ConfirmDialog from "@/components/ui/dialog";
import { saveReport } from "@/lib/api";
import { shortDate } from "@/lib/format";

const STATUS = {
  done: { label: "Ready", tone: "text-success" },
  error: { label: "Failed", tone: "text-danger" },
  cancelled: { label: "Cancelled", tone: "text-ink-muted" },
  noReport: { label: "No report", tone: "text-warning" },
  running: { label: "Running", tone: "text-accent-ink" },
};

const AGENT_COUNT = 6;
const COLUMNS = "md:grid md:grid-cols-[minmax(0,1fr)_7rem_5rem_6rem_8rem_5.5rem] md:items-center md:gap-4";
const iconButton =
  "inline-flex h-10 w-10 items-center justify-center rounded-control text-ink-muted transition-colors hover:bg-raised disabled:opacity-50";

function Status({ job }) {
  // rows is filled in once the result has loaded; before that we cannot tell.
  const noReport = job.status === "done" && job.rows != null && !job.reportAvailable;
  const { label, tone } = STATUS[noReport ? "noReport" : job.status] || STATUS.running;
  const finished = Object.values(job.progress || {}).filter((s) => s === "completed").length;
  return (
    <span className={`text-sm font-medium ${tone}`}>
      {label}
      {job.status === "running" && ` (${finished} of ${AGENT_COUNT})`}
    </span>
  );
}

/** Past analyses, shared by History and Profile. Rows stack on small screens. */
export default function JobList({ jobs, onDelete, deletingIds }) {
  const [asking, setAsking] = useState(null); // job waiting for a yes to delete
  const [preparing, setPreparing] = useState(null);
  const [error, setError] = useState(null);

  const download = async (job) => {
    setPreparing(job.id);
    setError(null);
    try {
      await saveReport(job.id, "pdf");
    } catch (err) {
      setError(`${job.file}: ${err.message}`);
    } finally {
      setPreparing(null);
    }
  };

  return (
    <div>
      {error && <p role="alert" className="mb-3 text-sm text-danger">{error}</p>}
      <div className="border-[1.5px] border-rule bg-surface">
        <div aria-hidden="true" className={`hidden border-b-[1.5px] border-rule px-5 py-3 font-semibold text-accent-ink ${COLUMNS}`}>
          <span>File</span><span>Date</span><span className="text-right">Rows</span><span className="text-right">Confidence</span><span>Status</span><span />
        </div>
        <ul className="divide-y divide-line">
          {jobs.map((job) => (
            <li key={job.id} className={`flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-3 ${COLUMNS}`}>
              <div className="min-w-0 basis-full md:basis-auto">
                {job.status === "done" ? (
                  <Link to={`/analyze/${job.id}`} title={job.file} className="block truncate py-1 text-lg font-semibold underline-offset-4 hover:text-accent-ink hover:underline">
                    {job.file}
                  </Link>
                ) : (
                  <span title={job.file} className="block truncate py-1 text-lg font-semibold">{job.file}</span>
                )}
              </div>
              <span className="tnum text-sm text-ink-secondary">{job.date === "—" ? "–" : shortDate(job.date)}</span>
              <span className="tnum text-right text-sm text-ink-secondary">
                {job.rows == null ? <span className="hidden md:inline">–</span> : <>{job.rows.toLocaleString()}<span className="md:hidden"> rows</span></>}
              </span>
              <span className="tnum hidden text-right text-sm text-ink-secondary md:inline">
                {job.confidence == null ? "–" : `${Math.round(job.confidence * 100)}%`}
              </span>
              <Status job={job} />
              <div className="-mr-2 ml-auto flex justify-end">
                {job.reportAvailable && (
                  <button type="button" onClick={() => download(job)} disabled={preparing !== null} aria-label={`Download report for ${job.file}`} title="Download report" className={`${iconButton} hover:text-ink`}>
                    {preparing === job.id ? <Loader2 size={17} className="animate-spin" /> : <Download size={17} />}
                  </button>
                )}
                {onDelete && ["done", "error", "cancelled"].includes(job.status) && (
                  <button type="button" onClick={() => setAsking(job)} disabled={deletingIds?.has(job.id)} aria-label={`Delete ${job.file}`} title="Delete" className={`${iconButton} hover:text-danger`}>
                    <Trash2 size={17} />
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      </div>

      <ConfirmDialog
        open={asking !== null}
        title="Delete this report?"
        confirmLabel="Delete"
        onConfirm={() => onDelete(asking.id)}
        onClose={() => setAsking(null)}
      >
        {asking?.file} will be removed with its figures and charts. This cannot be undone.
      </ConfirmDialog>
    </div>
  );
}

export function JobListLoading() {
  return (
    <div role="status" className="divide-y divide-line border-[1.5px] border-rule bg-surface">
      <span className="sr-only">Loading your reports…</span>
      {[0, 1, 2].map((i) => (
        <div key={i} className="px-5 py-5"><div className="h-4 w-1/2 animate-pulse rounded bg-raised" /></div>
      ))}
    </div>
  );
}
