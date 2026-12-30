import React, { useState } from "react";
import { AlertTriangle, ChevronDown } from "lucide-react";
import SalesSummary from "./SalesSummary";
import { chartUrl } from "@/lib/api";
import { chartTitle, describeCheck } from "@/lib/checks";

const list = (value) => (Array.isArray(value) ? value.filter(Boolean) : []);

/** Drop lines the reader has already seen higher up the page. */
const notIn = (lines, ...shown) => lines.filter((line) => !shown.some((text) => text?.includes(line)));

function Section({ title, children }) {
  return (
    <section className="mt-12">
      <h2 className="text-xl font-semibold text-ink">{title}</h2>
      <div className="mt-4">{children}</div>
    </section>
  );
}

function Points({ items, ordered = false }) {
  const Tag = ordered ? "ol" : "ul";
  return (
    <Tag className={`max-w-[70ch] space-y-2.5 pl-5 text-ink-secondary marker:text-ink-muted ${ordered ? "list-decimal" : "list-disc"}`}>
      {items.map((item, i) => <li key={i} className="pl-1">{item}</li>)}
    </Tag>
  );
}

function NoReport({ reasons }) {
  return (
    <section role="status" className="mb-8 rounded-panel border border-warning bg-warning-subtle p-5">
      <h2 className="flex items-center gap-2 text-base font-semibold text-ink">
        <AlertTriangle size={18} className="shrink-0 text-warning" aria-hidden="true" />
        No report was made for this file
      </h2>
      <p className="mt-2 max-w-[70ch] text-sm text-ink-secondary">
        A check did not pass, so there is no written summary, advice or download. Compare any figures below with your own records before you use them.
      </p>
      {reasons.length > 0 && (
        <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-ink">
          {reasons.map((reason) => <li key={reason}>{reason}</li>)}
        </ul>
      )}
    </section>
  );
}

function Charts({ charts }) {
  // Chart images can be cleared from the server; the report keeps its own copies.
  const [missing, setMissing] = useState(() => new Set());
  const shown = charts.filter((chart) => !missing.has(chart.url));
  if (!shown.length) {
    return <p className="text-sm text-ink-muted">The chart images are no longer on the server. The downloaded report has its own copies.</p>;
  }
  return (
    <div className="grid gap-6 md:grid-cols-2">
      {shown.map((chart, i) => {
        const title = chartTitle(chart.name, i);
        return (
          <figure key={chart.url} className="overflow-hidden rounded-panel border border-line">
            <a href={chartUrl(chart.url)} target="_blank" rel="noreferrer" className="block bg-white">
              <img
                src={chartUrl(chart.url)}
                alt={`Chart: ${title}`}
                loading="lazy"
                className="aspect-[3/2] w-full object-contain p-3"
                onError={() => setMissing((prev) => new Set(prev).add(chart.url))}
              />
            </a>
          </figure>
        );
      })}
    </div>
  );
}

function Score({ label, value, note }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-3">
      <dt className="text-ink">
        {label}
        <span className="block text-sm text-ink-muted">{note}</span>
      </dt>
      <dd className="tnum shrink-0 text-lg font-semibold text-ink">{value}</dd>
    </div>
  );
}

const outOf100 = (value) => (value == null ? "–" : `${Math.round(value)} / 100`);

/** The answer first (sales, then what it means), then the evidence and how far to trust it. */
export default function ReportDashboard({ reportData }) {
  const { summary = {}, validation = {}, reliability = {}, data_quality: quality = {} } = reportData;
  const narrative = reportData.insight_narrative || {};
  const charts = list(reportData.charts);
  const sales = list(reportData.sales?.sentences).join("\n");
  const summaryText = narrative.executive_summary || "";
  const [bottomLine] = notIn(list([narrative.bottom_line]), sales, summaryText);
  const findings = notIn(list(narrative.key_findings), sales, summaryText);
  const insights = notIn(list(narrative.plain_language_insights), sales, summaryText, findings.join("\n"));
  const recommendations = list(narrative.recommendations);
  const caveats = list(narrative.risks_and_caveats);
  const failed = list(validation.failed_checks).map(describeCheck);
  const toCheck = list(validation.warnings).map(describeCheck);
  const columns = Object.entries(reportData.schema_blueprint || {}).filter(([name]) => name !== "__metadata__");
  const guessedColumns = summary.semantic_tagging_source === "fallback";

  return (
    <div>
      {!reportData.report?.available && <NoReport reasons={failed} />}

      <SalesSummary sales={reportData.sales} totalsStatus={validation.source_totals?.status} />

      {(summaryText || bottomLine) && (
        <Section title="Summary">
          <div className="max-w-[70ch] space-y-3 text-ink-secondary">
            {summaryText && <p>{summaryText}</p>}
            {bottomLine && <p className="font-medium text-ink">{bottomLine}</p>}
          </div>
        </Section>
      )}
      {recommendations.length > 0 && <Section title="What to do next"><Points items={recommendations} ordered /></Section>}
      {findings.length > 0 && <Section title="Key findings"><Points items={findings} /></Section>}
      {insights.length > 0 && <Section title="In plain words"><Points items={insights} /></Section>}
      {charts.length > 0 && <Section title="Charts"><Charts charts={charts} /></Section>}

      <Section title="How far to trust this">
        <dl className="max-w-xl divide-y divide-line border-y border-line">
          <Score label="Data quality" note="How complete and tidy your file is" value={outOf100(quality.overall_quality_score)} />
          <Score label="Checks passed" note={validation.passed ? "Nothing stopped the report" : "At least one check did not pass"} value={outOf100(validation.overall_validation_score)} />
          <Score
            label="Confidence"
            note={reliability.decision_readiness === "ready" ? "Ready to use" : "Compare the main figures with your records first"}
            value={reliability.overall_confidence == null ? "–" : `${Math.round(reliability.overall_confidence * 100)}%`}
          />
        </dl>
        {(toCheck.length > 0 || caveats.length > 0) && (
          <div className="mt-6">
            <h3 className="mb-3 text-base font-semibold text-ink">Things to keep in mind</h3>
            <Points items={[...toCheck, ...caveats]} />
          </div>
        )}
      </Section>

      {columns.length > 0 && (
        <details className="group mt-12 rounded-panel border border-line bg-surface">
          <summary className="flex list-none items-center justify-between gap-4 rounded-panel px-5 py-4 [&::-webkit-details-marker]:hidden">
            <span>
              <span className="block font-medium text-ink">How your columns were read</span>
              <span className="block text-sm text-ink-muted">
                {[summary.rows != null && `${summary.rows.toLocaleString()} rows`, summary.columns != null && `${summary.columns} columns`]
                  .filter(Boolean).join(", ")}
              </span>
            </span>
            <ChevronDown size={18} aria-hidden="true" className="shrink-0 text-ink-muted transition-transform duration-200 group-open:rotate-180" />
          </summary>
          <div className="border-t border-line px-5 py-4">
            <p className="text-sm text-ink-muted">
              {guessedColumns
                ? "The AI model was not available, so column meanings were worked out from their names and values."
                : "The AI model worked out what each column means. It does not change your numbers."}
            </p>
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-ink-muted">
                  <tr className="border-b border-line">
                    <th scope="col" className="py-2 pr-4 font-medium">Column</th>
                    <th scope="col" className="py-2 pr-4 font-medium">Read as</th>
                    <th scope="col" className="py-2 font-medium">Used in figures</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {columns.map(([name, meta]) => (
                    <tr key={name}>
                      <td className="py-2 pr-4 text-ink">{name}</td>
                      <td className="py-2 pr-4 text-ink-secondary">{(meta?.semantic_tag || "unknown").replaceAll("_", " ")}</td>
                      <td className="py-2 text-ink-secondary">{meta?.analysis_allowed === false ? "No" : "Yes"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </details>
      )}
    </div>
  );
}
