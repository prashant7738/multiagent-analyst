import React from "react";
import SalesChart from "@/components/SalesChart";
import SalesTable from "@/components/SalesTable";
import TotalsCheck from "@/components/TotalsCheck";
import { longDay, money } from "@/lib/format";

/** What a shop owner compares from one report to the next. Same figures as the printed report. */
function keyFigures(sales) {
  const unit = { daily: "day", weekly: "week", monthly: "month" }[sales.frequency] || "day";
  const figures = [{ label: "Number of sales", value: sales.sale_count.toLocaleString("en-US") }];
  if (sales.average_sale != null) figures.push({ label: "Average sale", value: money(sales.average_sale) });
  if (sales.by_day?.length > 1) {
    figures.push({ label: `Average ${unit}`, value: money(sales.average_day) });
    figures.push({ label: `Best ${unit}`, value: money(sales.best_day.total), note: longDay(sales.best_day.date) });
  }
  if (sales.best_weekday) {
    figures.push({ label: "Strongest weekday", value: sales.best_weekday.name, note: `${money(sales.best_weekday.average)} on average` });
  }
  const change = sales.comparison;
  if (change) {
    const percent = change.change_pct;
    figures.push({
      label: change.current_label.charAt(0).toUpperCase() + change.current_label.slice(1),
      value: percent ? `${percent > 0 ? "Up" : "Down"} ${Math.abs(percent)}%` : "No change",
      note: `${money(change.current)}, against ${money(change.previous)} in ${change.previous_label}`,
    });
  }
  return figures;
}

function Block({ title, note, children }) {
  return (
    <section className="mt-12">
      <h2 className="text-2xl font-bold">{title}</h2>
      {note && <p className="mt-1 text-ink-muted">{note}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

/** The figures a shop owner looks for first, and whether they agree with the uploaded file. */
export default function SalesSummary({ sales, totalsStatus, totalsCheck }) {
  if (!sales) return null;
  const warnings = [...(sales.date_notes || []), ...(sales.notes || [])];
  const days = sales.by_day || [];
  const weekdays = (sales.weekdays || []).map((day) => ({ name: day.name, total: day.average }));

  return (
    <div>
      <div className="grid items-start gap-6 lg:grid-cols-[1fr_21rem]">
        <section aria-label="Your sales" className="border-[1.5px] border-rule bg-surface">
          <div className="px-5 py-6 sm:px-7">
            <p className="text-lg text-ink-secondary">Total sales</p>
            <p className="tnum text-5xl font-bold leading-tight [overflow-wrap:anywhere] sm:text-6xl">
              {sales.currency && <span className="mr-2 text-2xl font-semibold">{sales.currency}</span>}{money(sales.total)}
            </p>
            {days.length > 0 && <p className="mt-1 text-lg text-ink-secondary">{longDay(sales.first_day)} to {longDay(sales.last_day)}</p>}
            {sales.refunds < 0 && <p className="mt-1 text-ink-secondary">After {money(-sales.refunds)} in refunds</p>}
          </div>
          <dl className="grid grid-cols-2 gap-px border-t border-line bg-line sm:grid-cols-3">
            {keyFigures(sales).map((figure) => (
              <div key={figure.label} className="bg-surface px-5 py-4 last:odd:col-span-2 sm:px-7 sm:last:odd:col-span-1">
                <dt className="text-ink-muted">{figure.label}</dt>
                <dd>
                  <span className="tnum block text-xl font-bold">{figure.value}</span>
                  {figure.note && <span className="tnum block text-xs text-ink-muted">{figure.note}</span>}
                </dd>
              </div>
            ))}
          </dl>
        </section>
        <TotalsCheck status={totalsStatus} check={totalsCheck} column={sales.amount_from} />
      </div>

      {warnings.length > 0 && (
        <div className="mt-6 border border-warning bg-warning-subtle px-5 py-4">
          <h2 className="font-bold text-warning">Please check</h2>
          {warnings.map((line) => <p key={line} className="mt-1">{line}</p>)}
        </div>
      )}

      {days.length > 2 && sales.best_day && (
        <Block title="Sales over time"><div className="bg-surface p-4 sm:p-6"><SalesChart sales={sales} /></div></Block>
      )}
      {sales.items?.length > 0 && (
        <Block title="What sold"><SalesTable name={sales.item_column || "Item"} rows={sales.items} total={sales.total} rest="Everything else" /></Block>
      )}
      <div className="grid gap-x-8 lg:grid-cols-2">
        {sales.payments?.length > 0 && (
          <Block title="How customers paid"><SalesTable name="Payment" rows={sales.payments} total={sales.total} rest="Not recorded" /></Block>
        )}
        {(sales.groups || []).map((group) => (
          <Block key={group.column} title={`Sales by ${group.column}`}><SalesTable name={group.column} rows={group.rows} total={sales.total} rest="Not recorded" /></Block>
        ))}
        {weekdays.length > 0 && (
          <Block title="Average sales by weekday"><SalesTable name="Weekday" rows={weekdays} amount="Average" /></Block>
        )}
      </div>
      <p className="mt-6 text-ink-muted">
        Sales come from {sales.amount_from} and dates from {sales.date_column}.
        {!sales.counted_by_receipt && " No receipt number was found, so each line counts as one sale."}
      </p>
    </div>
  );
}
