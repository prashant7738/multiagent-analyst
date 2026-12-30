import React from "react";
import { money } from "@/lib/format";

/** Names with their sales, ruled like a bill, with a bar so the gaps between them are easy to see. */
export default function SalesTable({ name, rows, total, rest, amount = "Sales" }) {
  if (!rows?.length) return null;
  const most = Math.max(...rows.map((row) => row.total), 0);
  const left = total == null ? 0 : total - rows.reduce((sum, row) => sum + row.total, 0);
  const lines = Math.abs(left) < 0.01 ? rows : [...rows, { name: rest, total: left, share_pct: total > 0 ? Math.round((left / total) * 1000) / 10 : null, rest: true }];
  const hasShare = lines.some((row) => row.share_pct != null);

  return (
    <table className="bill">
      <thead>
        <tr>
          <th scope="col">{name}</th>
          <th scope="col" aria-hidden="true" className="plot hidden w-[34%] sm:table-cell" />
          <th scope="col" className="amount">{amount}</th>
          {hasShare && <th scope="col" className="amount">Share</th>}
        </tr>
      </thead>
      <tbody>
        {lines.map((row) => (
          <tr key={row.name} className={row.rest ? "text-ink-muted" : undefined}>
            <td className="[overflow-wrap:anywhere]">{row.name}</td>
            <td aria-hidden="true" className="plot hidden sm:table-cell">
              {!row.rest && (
                <div
                  className="mt-1.5 h-3 min-w-0.5"
                  style={{ width: `${most > 0 ? Math.max(0, row.total / most) * 100 : 0}%`, background: row.total === most ? "var(--best)" : "var(--bar)" }}
                />
              )}
            </td>
            <td className="amount">{money(row.total)}</td>
            {hasShare && <td className="amount">{row.share_pct == null ? "–" : `${row.share_pct}%`}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
