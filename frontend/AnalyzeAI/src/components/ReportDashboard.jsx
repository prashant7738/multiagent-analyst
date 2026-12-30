import React, { useState } from "react";
import { AlertTriangle, ChevronDown } from "lucide-react";
import SalesSummary from "./SalesSummary";
import TotalsCheck from "./TotalsCheck";
import { chartUrl } from "@/lib/api";
import { chartTitle, describeCheck } from "@/lib/checks";

const list = (value) => (Array.isArray(value) ? value.filter(Boolean) : []);

/** Drop lines the reader has already seen higher up the page. */
const notIn = (lines, ...shown) => lines.filter((line) => !shown.some((text) => text?.includes(line)));

function Section({ title, children }) {
  return (
    <section className="mt-12">
      <h2 className="text-2xl font-bold">{title}</h2>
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
    <section role="status" className="mb-8 border border-warning bg-warning-subtle p-5">
      <h2 className="flex items-center gap-2 text-xl font-bold">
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
  // Analyses made before charts were stored with the result may have lost their images.
  const [missing, setMissing] = useState(() => new Set());
  const shown = charts.filter((chart) => !missing.has(chart.url));
  if (!shown.length) {
    return <p className="text-sm text-ink-muted">The chart images for this older analysis were not kept. The downloaded report has its own copies.</p>;
  }
  return (
    <div className="grid gap-6 md:grid-cols-2">
      {shown.map((chart, i) => {
        const title = chartTitle(chart.name, i);
        return (
          <figure key={chart.url} className="overflow-hidden border border-line">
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
  const sold = reportData.sales;
  // These are drawn live from the sales figures above, so their saved images would only repeat them.
  const charts = list(reportData.charts).filter((chart) => !sold || !/^sales_(by|per|over)_/.test(chart.name || ""));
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

      <SalesSummary sales={reportData.sales} totalsStatus={validation.source_totals?.status} totalsCheck={validation.sales_total} />
      {!sold && <TotalsCheck status={validation.source_totals?.status} className="max-w-xl" />}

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
      {charts.length > 0 && <Section title={sold ? "More charts" : "Charts"}><Charts charts={charts} /></Section>}

      <Section title="How far to trust this">
        <dl className="max-w-xl divide-y divide-line border-[1.5px] border-rule bg-surface px-5">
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
        <details className="group mt-12 border border-line-strong bg-surface">
          <summary className="flex list-none items-center justify-between gap-4 rounded-panel px-5 py-4 [&::-webkit-details-marker]:hidden">
            <span>
              <span className="block text-lg font-semibold">How your columns were read</span>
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
              <table className="bill">
                <thead>
                  <tr>
                    <th scope="col">Column</th>
                    <th scope="col">Read as</th>
                    <th scope="col">Used in figures</th>
                  </tr>
                </thead>
                <tbody>
                  {columns.map(([name, meta]) => (
                    <tr key={name}>
                      <td className="font-semibold">{name}</td>
                      <td className="text-ink-secondary">{(meta?.semantic_tag || "unknown").replaceAll("_", " ")}</td>
                      <td className="text-ink-secondary">{meta?.analysis_allowed === false ? "No" : "Yes"}</td>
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
