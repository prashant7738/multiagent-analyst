"""Vector charts for the sales report, drawn from the figures printed beside them.

The same SVG is used on screen and in the PDF, so both always agree and print sharply.
"""

from __future__ import annotations

from datetime import date, timedelta
from html import escape

from markupsafe import Markup

from agents.report_style import humanize_number

INK, BEST, GRID, TEXT, MUTED = "#3a52c4", "#c2356b", "#dfe3ee", "#1a2142", "#5a6280"
_WIDTH, _HEIGHT = 680, 236
_LEFT, _RIGHT, _TOP, _BOTTOM = 46, 8, 26, 26
MAX_COLUMNS_DAYS = 62  # longer periods are drawn as a line


def _axis_top(highest: float) -> tuple[float, float]:
    """A round axis limit at or above `highest`, and the step between its grid lines."""
    size = 10 ** (len(str(int(max(highest, 1)))) - 1)
    for step in (size / 5, size / 4, size / 2, size, size * 2, size * 2.5):
        if step * 5 >= highest:
            count = max(1, -(-highest // step))
            return step * count, step
    return size * 10, size * 2


def _short(day: date) -> str:
    return f"{day.day} {day:%b}"


def day_chart(sales: dict) -> Markup:
    """Sales for each day in the file on a true calendar axis, so days without sales show as gaps."""
    points = [(date.fromisoformat(d["date"]), float(d["total"])) for d in sales["by_day"]]
    if len(points) < 3:
        return Markup("")
    first, last = points[0][0], points[-1][0]
    spacing = {"daily": 1, "weekly": 7, "monthly": 30}[sales["frequency"]]
    slots = (last - first).days / spacing + 1
    top, step = _axis_top(max(abs(total) for _, total in points))
    # Days where refunds were larger than sales go below the zero line.
    below = -(-max(-min(total for _, total in points), 0) // step) * step
    plot_w, plot_h = _WIDTH - _LEFT - _RIGHT, _HEIGHT - _TOP - _BOTTOM
    base = _TOP + plot_h * top / (top + below)

    def x(day: date) -> float:
        return _LEFT + ((day - first).days / spacing + 0.5) / slots * plot_w

    def y(total: float) -> float:
        return base - total / (top + below) * plot_h

    out = []
    for i in range(-int(round(below / step)), int(round(top / step)) + 1):
        level = y(i * step)
        out.append(f'<line x1="{_LEFT}" x2="{_WIDTH - _RIGHT}" y1="{level:.1f}" y2="{level:.1f}" stroke="{GRID}" stroke-width="1"/>'
                   f'<text x="{_LEFT - 8}" y="{level + 3.5:.1f}" text-anchor="end" fill="{MUTED}">{humanize_number(i * step)}</text>')

    best_day = date.fromisoformat(sales["best_day"]["date"])
    if slots <= MAX_COLUMNS_DAYS:
        closest = min((b - a).days for (a, _), (b, _) in zip(points, points[1:]))
        width = max(min(plot_w / slots * closest / spacing - 2, 26), 2)
        for day, total in points:
            if total:
                out.append(f'<rect x="{x(day) - width / 2:.1f}" y="{min(y(total), base):.1f}" width="{width:.1f}" height="{abs(base - y(total)):.1f}" rx="1.5" '
                           f'fill="{BEST if day == best_day else INK}"><title>{_short(day)}: {total:,.2f}</title></rect>')
    else:
        path = " ".join(f"{x(day):.1f},{y(total):.1f}" for day, total in points)
        out.append(f'<polyline points="{path}" fill="none" stroke="{INK}" stroke-width="1.6" stroke-linejoin="round"/>'
                   f'<circle cx="{x(best_day):.1f}" cy="{y(sales["best_day"]["total"]):.1f}" r="4" fill="{BEST}"/>')

    # The best day is named on the chart itself; keep the label inside the drawing.
    label_x = min(max(x(best_day), _LEFT + 60), _WIDTH - _RIGHT - 60)
    out.append(f'<text x="{label_x:.1f}" y="{y(sales["best_day"]["total"]) - 8:.1f}" text-anchor="middle" fill="{TEXT}" font-weight="600">'
               f'{_short(best_day)}: {sales["best_day"]["total"]:,.2f}</text>')

    total_days = (last - first).days
    every = max(1, -(-total_days // 8))
    for offset in range(0, total_days + 1, every):
        day = first + timedelta(days=offset)
        text = _short(day) if total_days <= 300 else f"{day:%b %Y}"
        out.append(f'<text x="{x(day):.1f}" y="{_HEIGHT - 6}" text-anchor="middle" fill="{MUTED}">{text}</text>')

    label = escape(f"Sales from {_short(first)} to {_short(last)}. Best: {_short(best_day)}, {sales['best_day']['total']:,.2f}.")
    return Markup(f'<svg class="chart" viewBox="0 0 {_WIDTH} {_HEIGHT}" role="img" aria-label="{label}" '
                  f'font-family="Anek Latin, sans-serif" font-size="11">{"".join(out)}</svg>')


def period_rows(sales: dict, limit: int = 35) -> dict:
    """Rows for the day-by-day table; long files are totalled by month so the table stays readable."""
    rows = [(date.fromisoformat(d["date"]), d["total"]) for d in sales["by_day"]]
    if len(rows) <= limit:
        heading = "Day by day" if sales["frequency"] == "daily" else "Each date in the file"
        lines = [{"label": f"{day.day} {day:%B %Y}", "detail": f"{day:%A}" if sales["frequency"] == "daily" else "",
                  "total": total, "best": day.isoformat() == sales["best_day"]["date"]} for day, total in rows]
    else:
        months: dict[str, list[float]] = {}
        for day, total in rows:
            months.setdefault(f"{day:%B %Y}", []).append(total)
        heading = "Month by month"
        unit = "day" if sales["frequency"] == "daily" else "date"
        highest = max(sum(totals) for totals in months.values())
        lines = [{"label": month, "detail": f"{len(totals)} {unit}{'' if len(totals) == 1 else 's'} with sales",
                  "total": round(sum(totals), 2), "best": sum(totals) == highest} for month, totals in months.items()]
    undated = round(sales["total"] - sum(total for _, total in rows), 2)
    if abs(undated) >= 0.01:
        lines.append({"label": "No readable date", "detail": "", "total": undated, "best": False})
    return {"heading": heading, "rows": lines}


def with_rest(rows: list[dict], total: float, rest_label: str) -> list[dict]:
    """Add the part of the total that the listed rows do not cover, so the table adds up."""
    rest = round(total - sum(row["total"] for row in rows), 2)
    if not rows or abs(rest) < 0.01:
        return rows
    share = round(rest / total * 100, 1) if total > 0 else None
    return [*rows, {"name": rest_label, "total": rest, "share_pct": share, "rest": True}]
