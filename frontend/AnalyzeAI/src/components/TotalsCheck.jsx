import React from "react";
import { money } from "@/lib/format";

const TITLES = {
  match: "Totals match your file",
  explained: "Totals checked, with notes",
  not_checked: "Totals could not be checked",
  mismatch: "Totals do not match your file",
};

/** The pink copy: the same sales, added up a second time straight from the uploaded file. */
export default function TotalsCheck({ status, check, column, className = "" }) {
  if (!TITLES[status]) return null;
  const compared = check?.source_total != null;
  return (
    <section className={`torn bg-copy px-5 pb-5 pt-6 text-ink ${className}`}>
      <h2 className="text-lg font-bold">{TITLES[status]}</h2>
      <p className="mt-1 text-ink-secondary">
        {compared
          ? `We added up ${column} a second time, straight from your file.`
          : status === "match" ? "We added up your file a second time and got the same total." : "The report lists the reasons."}
      </p>
      {compared && (
        <dl className="tnum mt-4 divide-y divide-copy-line border-t border-copy-line">
          {[["Your file, added again", check.source_total], ["This report", check.final_total], ["Difference", check.final_total - check.source_total]].map(([label, value]) => (
            <div key={label} className="flex justify-between gap-4 py-2 last:pb-0 last:font-bold">
              <dt>{label}</dt><dd>{money(value)}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}
