import React, { useState } from "react";
import { Download, Loader2 } from "lucide-react";
import Button from "@/components/ui/button";
import { saveReport } from "@/lib/api";

/** Report downloads. Render it only when the analysis has a report. */
export default function ReportDownload({ jobId }) {
  const [busy, setBusy] = useState(null); // "pdf" | "html" while preparing
  const [error, setError] = useState(null);

  const download = async (format) => {
    setBusy(format);
    setError(null);
    try {
      await saveReport(jobId, format);
    } catch (err) {
      setError(err.message || "The report could not be downloaded. Try again.");
    } finally {
      setBusy(null);
    }
  };

  const icon = (format) =>
    busy === format ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <Download size={16} aria-hidden="true" />;

  return (
    <div>
      <div className="flex flex-wrap gap-3">
        <Button onClick={() => download("pdf")} disabled={busy !== null}>
          {icon("pdf")} {busy === "pdf" ? "Preparing PDF…" : "Download PDF"}
        </Button>
        <Button variant="secondary" onClick={() => download("html")} disabled={busy !== null}>
          {icon("html")} {busy === "html" ? "Preparing web page…" : "Download web page"}
        </Button>
      </div>
      {error && <p role="alert" className="mt-3 text-sm text-danger">{error}</p>}
    </div>
  );
}
