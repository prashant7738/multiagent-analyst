import React, { useEffect, useMemo, useRef, useState } from "react";
import { compact, longDay, money, monthYear, parseDay, shortDay, weekday } from "@/lib/format";

const HEIGHT = 260;
const EDGE = { left: 44, right: 4, top: 12, bottom: 28 };
const DAY = 86400000;
const MAX_COLUMNS = 62; // longer periods are drawn as a line

/** A round axis limit at or above `highest`, and the step between its grid lines. */
function axisFor(highest) {
  const size = 10 ** Math.floor(Math.log10(Math.max(highest, 1)));
  const step = [size / 5, size / 4, size / 2, size, size * 2].find((s) => s * 5 >= highest) || size * 2.5;
  return { step, top: Math.max(1, Math.ceil(highest / step)) * step };
}

/**
 * Sales for each day on a true calendar axis, so days without sales show as gaps.
 * The line above the chart reads out the day under the pointer, and the best day otherwise.
 */
export default function SalesChart({ sales }) {
  const frame = useRef(null);
  const [width, setWidth] = useState(0);
  const [active, setActive] = useState(null);

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(frame.current);
    return () => observer.disconnect();
  }, []);

  const points = useMemo(() => sales.by_day.map((d) => ({ ...d, time: parseDay(d.date).getTime() })), [sales]);
  const bestIndex = points.findIndex((p) => p.date === sales.best_day.date);
  const shown = points[active ?? bestIndex] || points[0];

  const first = points[0].time;
  const days = (points[points.length - 1].time - first) / DAY;
  const slots = days + 1;
  const { step, top } = axisFor(Math.max(...points.map((p) => Math.abs(p.total))));
  const below = Math.ceil(Math.max(-Math.min(...points.map((p) => p.total)), 0) / step) * step;
  const plotWidth = Math.max(width - EDGE.left - EDGE.right, 0);
  const plotHeight = HEIGHT - EDGE.top - EDGE.bottom;
  const x = (time) => EDGE.left + (((time - first) / DAY + 0.5) / slots) * plotWidth;
  const y = (total) => EDGE.top + ((top - total) / (top + below)) * plotHeight;
  const barWidth = Math.max(2, Math.min(plotWidth / slots - 2, 32));

  const levels = Array.from({ length: Math.round((top + below) / step) + 1 }, (_, i) => i * step - below);
  const every = Math.max(1, Math.ceil(days / Math.max(2, Math.floor(plotWidth / 84))));
  const ticks = Array.from({ length: Math.floor(days / every) + 1 }, (_, i) => first + i * every * DAY);

  const nearest = (event) => {
    const at = event.clientX - event.currentTarget.getBoundingClientRect().left;
    let found = 0;
    points.forEach((p, i) => { if (Math.abs(x(p.time) - at) < Math.abs(x(points[found].time) - at)) found = i; });
    setActive(found);
  };

  return (
    <figure>
      <p className="flex flex-wrap items-baseline gap-x-3">
        <span className="tnum text-2xl font-bold">{money(shown.total)}</span>
        <span className="text-ink-secondary">
          {shown === points[bestIndex] && "Best: "}{sales.frequency === "daily" && `${weekday(shown.date)}, `}{longDay(shown.date)}
        </span>
      </p>
      <div ref={frame} className="mt-3">
        {width > 0 && (
          <svg
            width={width} height={HEIGHT} role="img" className="block touch-pan-y select-none text-[14px]"
            aria-label={`Sales from ${longDay(points[0].date)} to ${longDay(points[points.length - 1].date)}. Best: ${longDay(sales.best_day.date)}, ${money(sales.best_day.total)}.`}
            onPointerMove={nearest} onPointerDown={nearest} onPointerLeave={() => setActive(null)}
          >
            {levels.map((level) => (
              <g key={level}>
                <line x1={EDGE.left} x2={width - EDGE.right} y1={y(level)} y2={y(level)} stroke={level === 0 ? "var(--rule)" : "var(--line)"} />
                <text x={EDGE.left - 8} y={y(level) + 5} textAnchor="end" fill="var(--ink-muted)">{compact(level)}</text>
              </g>
            ))}
            {slots <= MAX_COLUMNS ? (
              points.map((p, i) => (
                <rect
                  key={p.date} x={x(p.time) - barWidth / 2} width={barWidth} rx={1.5}
                  y={Math.min(y(p.total), y(0))} height={Math.abs(y(p.total) - y(0))}
                  fill={i === bestIndex ? "var(--best)" : "var(--bar)"}
                  opacity={active == null || active === i ? 1 : 0.4}
                />
              ))
            ) : (
              <>
                <polyline points={points.map((p) => `${x(p.time)},${y(p.total)}`).join(" ")} fill="none" stroke="var(--bar)" strokeWidth="2" strokeLinejoin="round" />
                <line x1={x(shown.time)} x2={x(shown.time)} y1={EDGE.top} y2={EDGE.top + plotHeight} stroke="var(--line-strong)" />
                <circle cx={x(shown.time)} cy={y(shown.total)} r="5" fill={shown === points[bestIndex] ? "var(--best)" : "var(--bar)"} stroke="var(--surface)" strokeWidth="2" />
              </>
            )}
            {ticks.map((time) => (
              <text key={time} x={Math.min(x(time), width - 26)} y={HEIGHT - 6} textAnchor="middle" fill="var(--ink-muted)">
                {days > 300 ? monthYear(new Date(time)) : shortDay(new Date(time))}
              </text>
            ))}
          </svg>
        )}
      </div>
    </figure>
  );
}
