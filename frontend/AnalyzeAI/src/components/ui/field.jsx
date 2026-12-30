import React from "react";
import { cn } from "@/lib/utils";

/**
 * Label-above-input, helper text under the label, error text below the input.
 * No placeholder-as-label. Used by auth forms and run settings.
 */
export function Field({ label, htmlFor, help, error, children }) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={htmlFor} className="text-sm font-semibold text-ink">
        {label}
      </label>
      {help && <p className="text-sm leading-relaxed text-ink-muted">{help}</p>}
      {children}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  );
}

export const inputClass = ({ invalid } = {}) =>
  cn(
    "w-full rounded-control border bg-surface px-3 py-2.5 text-base text-ink",
    "placeholder:text-ink-faint outline-none transition-colors duration-150",
    invalid
      ? "border-danger focus:border-danger"
      : "border-line-strong hover:border-rule focus:border-accent"
  );
