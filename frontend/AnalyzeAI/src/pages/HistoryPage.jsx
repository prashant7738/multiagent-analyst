import React, { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Plus } from "lucide-react";
import AppLayout from "@/layouts/AppLayout";
import JobList, { JobListLoading } from "@/components/JobList";
import Button from "@/components/ui/button";
import { inputClass } from "@/components/ui/field";
import useJobHistory from "@/hooks/useJobHistory";

export default function HistoryPage() {
  const { jobs, loading, error, removeJob, deletingIds } = useJobHistory();
  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");

  const filteredJobs = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    return jobs.filter(
      (job) => job.file.toLowerCase().includes(query) && (statusFilter === "all" || job.status === statusFilter)
    );
  }, [jobs, searchQuery, statusFilter]);

  const doneCount = jobs.filter((j) => j.status === "done").length;

  return (
    <AppLayout size="wide">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold">Your analyses</h1>
          <p className="mt-1 text-ink-secondary">
            {loading ? "Loading…" : jobs.length === 0 ? "Finished reports are kept here." : `${jobs.length} in total, ${doneCount} complete`}
          </p>
        </div>
        <Button as={Link} to="/analyze"><Plus size={16} aria-hidden="true" /> New analysis</Button>
      </div>

      {error && <p role="alert" className="mt-6 text-sm text-danger">{error}</p>}

      {jobs.length > 0 && (
        <div className="mt-8 flex flex-col gap-3 sm:flex-row">
          <input
            type="search" aria-label="Search by file name" placeholder="Search by file name"
            value={searchQuery} onChange={(e) => setSearchQuery(e.target.value)}
            className={inputClass()}
          />
          <select
            aria-label="Filter by status" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}
            className={`${inputClass()} sm:w-44`}
          >
            <option value="all">Any status</option>
            <option value="done">Complete</option>
            <option value="running">Running</option>
            <option value="error">Failed</option>
            <option value="cancelled">Cancelled</option>
          </select>
        </div>
      )}

      <div className="mt-4">
        {loading ? (
          <JobListLoading />
        ) : filteredJobs.length > 0 ? (
          <JobList jobs={filteredJobs} onDelete={(id) => removeJob(id).catch(() => {})} deletingIds={deletingIds} />
        ) : jobs.length > 0 ? (
          <div className="py-12 text-center">
            <p className="text-ink-secondary">No analysis matches your search.</p>
            <Button variant="ghost" className="mt-3" onClick={() => { setSearchQuery(""); setStatusFilter("all"); }}>Show all</Button>
          </div>
        ) : !error && (
          <p className="mt-6 rounded-panel border border-dashed border-line-strong px-6 py-12 text-center text-ink-secondary">
            Nothing here yet. Upload a sales file to make your first report.
          </p>
        )}
      </div>
    </AppLayout>
  );
}
