import React from "react";
import { AlertTriangle, CheckCircle } from "lucide-react";

const money = (value) =>
  Number(value).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function Ranking({ title, rows }) {
  if (!rows?.length) return null;
  return (
    <div>
      <h3 className="mb-2 text-sm font-semibold">{title}</h3>
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-line text-left text-sm text-ink-muted">
            <th scope="col" className="py-2 font-medium">Name</th>
            <th scope="col" className="py-2 text-right font-medium">Sales</th>
            <th scope="col" className="py-2 text-right font-medium">Share</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.name} className="border-b border-line">
              <td className="py-2">{row.name}</td>
              <td className="py-2 tnum text-right">{money(row.total)}</td>
              <td className="py-2 tnum text-right">{row.share_pct == null ? "–" : `${row.share_pct}%`}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const TOTALS = {
  match: "Totals match your file.",
  explained: "Totals differ from your file for reasons listed in the report.",
  not_checked: "Totals could not be checked against your file.",
};

/** The figures a shop owner looks for first, and whether they agree with the uploaded file. */
export default function SalesSummary({ sales, totalsStatus }) {
  if (!sales) return null;
  const [headline, ...others] = sales.sentences || [];
  const warnings = [...(sales.date_notes || []), ...(sales.notes || [])];
  const matches = totalsStatus === "match";

  return (
    <section aria-label="Your sales" className="rounded-panel border border-line bg-surface p-5 text-ink sm:p-8">
      <p className="text-sm text-ink-secondary">Total sales</p>
      <p className="mt-1 break-words font-heading tnum text-4xl font-bold text-ink sm:text-5xl">{money(sales.total)}</p>
      <p className="mt-2 text-sm text-ink">{headline}</p>
      {TOTALS[totalsStatus] && (
        <p className={`mt-3 flex items-center gap-2 text-sm ${matches ? "text-success" : "text-warning"}`}>
          {matches ? <CheckCircle className="h-4 w-4 shrink-0" /> : <AlertTriangle className="h-4 w-4 shrink-0" />}
          {TOTALS[totalsStatus]}
        </p>
      )}
      <ul className="mt-5 max-w-[70ch] list-disc text-ink-secondary marker:text-ink-muted space-y-1 pl-5 text-sm">
        {others.map((line) => <li key={line}>{line}</li>)}
      </ul>
      {warnings.length > 0 && (
        <div className="mt-5 rounded-control bg-warning-subtle p-4 text-sm text-warning">
          <p className="font-semibold text-warning">Please check</p>
          {warnings.map((line) => <p key={line} className="mt-1 text-ink">{line}</p>)}
        </div>
      )}
      <div className="mt-6 grid gap-8 md:grid-cols-2">
        <Ranking title="Best sellers" rows={sales.items} />
        <Ranking title="Payment types" rows={sales.payments} />
      </div>
      <p className="mt-5 text-sm text-ink-muted">
        Sales come from {sales.amount_from} and dates from {sales.date_column}.
        {!sales.counted_by_receipt && " No receipt number was found, so each line counts as one sale."}
      </p>
    </section>
  );
}
