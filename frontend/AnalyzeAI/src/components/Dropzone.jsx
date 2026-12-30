import React, { useCallback, useId, useRef, useState } from "react";
import { FileUp, FileText, X } from "lucide-react";
import { MAX_UPLOAD_MB } from "@/lib/api";
import { cn } from "@/lib/utils";

function problemWith(file) {
  if (!file.name.toLowerCase().endsWith(".csv")) {
    return `"${file.name}" is not a CSV file. In Excel or Google Sheets, save or download it as CSV first.`;
  }
  if (file.size === 0) return `"${file.name}" is empty. Choose a file with your sales in it.`;
  if (file.size > MAX_UPLOAD_MB * 1024 * 1024) {
    return `"${file.name}" is ${(file.size / 1024 / 1024).toFixed(1)} MB. The limit is ${MAX_UPLOAD_MB} MB, so try a shorter date range.`;
  }
  return null;
}

const fileSize = (bytes) =>
  bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${(bytes / 1024).toFixed(1)} KB`;

/**
 * A real dropzone, not a clickable div: keyboard operable (Enter/Space opens
 * the file picker), exposed to screen readers (role=button + aria-label +
 * live status), visible focus ring from the global :focus-visible rule.
 *
 * State changes are communicated by border/background color AND an icon/text
 * change — never color alone.
 */
export default function Dropzone({ file, onFile, onClear }) {
  const inputRef = useRef(null);
  const [dragging, setDragging] = useState(false);
  const [problem, setProblem] = useState(null);
  const inputId = useId();
  const statusId = useId();

  const accept = useCallback(
    (f) => {
      if (!f) return;
      const found = problemWith(f);
      setProblem(found);
      if (!found) onFile(f);
    },
    [onFile]
  );

  const onKeyDown = (e) => {
    if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      inputRef.current?.click();
    }
  };

  return (
    <div>
      <div
        role="button"
        tabIndex={0}
        aria-label={file ? `Selected file ${file.name}. Press Enter to choose a different file.` : "Upload a CSV file: drop it here or press Enter to browse."}
        aria-describedby={statusId}
        onClick={() => inputRef.current?.click()}
        onKeyDown={onKeyDown}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          accept(e.dataTransfer.files[0]);
        }}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        className={cn(
          "flex w-full cursor-pointer flex-col items-center gap-4 border-2 border-dashed px-6 py-14 text-center",
          "transition-colors duration-150",
          dragging
            ? "border-accent bg-accent-subtle"
            : file
              ? "border-success bg-success-subtle"
              : "border-line-strong bg-surface hover:border-accent hover:bg-accent-subtle"
        )}
      >
        <input
          ref={inputRef}
          id={inputId}
          type="file"
          accept=".csv"
          className="sr-only"
          tabIndex={-1}
          onChange={(e) => {
            accept(e.target.files[0]);
            e.target.value = ""; // so the same file can be chosen again
          }}
          onClick={(e) => e.stopPropagation()}
        />

        {file ? (
          <>
            <FileText size={32} strokeWidth={1.75} className="text-success" aria-hidden="true" />
            <div>
              <p className="text-xl font-bold [overflow-wrap:anywhere]">{file.name}</p>
              <p id={statusId} aria-live="polite" className="tnum mt-1 text-sm text-ink-muted">
                {fileSize(file.size)}, ready to read
              </p>
            </div>
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onClear();
              }}
              className="inline-flex items-center gap-1 rounded-control px-3 py-2 text-ink-secondary transition-colors hover:text-danger"
            >
              <X size={16} aria-hidden="true" /> Remove
            </button>
          </>
        ) : (
          <>
            <FileUp size={32} strokeWidth={1.75} className="text-ink-muted" aria-hidden="true" />
            <div>
              <p className="text-2xl font-bold">Drop your sales file here</p>
              <p className="mt-1 text-lg text-ink-muted">or choose a file from your device</p>
            </div>
            <p id={statusId} aria-live="polite" className="text-ink-muted">
              CSV files up to {MAX_UPLOAD_MB} MB
            </p>
          </>
        )}
      </div>
      {problem && (
        <p role="alert" className="mt-3 text-sm text-danger">
          {problem}
        </p>
      )}
    </div>
  );
}
