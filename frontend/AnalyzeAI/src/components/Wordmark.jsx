import React from "react";

/** A white bill with its pink copy behind it, then the name. */
export default function Wordmark() {
  return (
    <span className="inline-flex items-center gap-2.5 text-xl font-bold">
      <svg width="24" height="26" viewBox="0 0 24 26" aria-hidden="true">
        <path d="M7 5h16v20H7z" fill="#f4a9bd" />
        <path d="M1.75 1.75h15v18.5h-15z" fill="#fff" stroke="#2c3f9f" strokeWidth="1.5" />
        <path d="M5 6.5h8.5M5 10.5h8.5M5 14.5h5" stroke="#2c3f9f" strokeWidth="1.5" />
      </svg>
      AnalyzeAI
    </span>
  );
}
