"""Keep a copy of each finished report, and of its chart images, with the job record.

Reports are written under ``outputs/reports``, but hosts such as Render's free
plan wipe local files on every restart or deploy. The HTML is therefore also
stored, compressed, in the job state, and the PDF is rebuilt from it on demand.

The chart library is about 1 MB and identical in every report, so it is swapped
for a marker before compressing and put back when the report is read.
"""

from __future__ import annotations

import base64
import gzip
import logging
from io import BytesIO
from pathlib import Path

logger = logging.getLogger("api.report_store")

ARCHIVE_KEY = "report_archive"
CHARTS_KEY = "chart_archive"  # {path below outputs/charts: base64 PNG}
_ECHARTS_PATH = Path(__file__).resolve().parents[2] / "templates" / "assets" / "echarts.min.js"
_ECHARTS_MARKER = "/*__ANALYZEAI_ECHARTS_LIB__*/"


def _echarts_source() -> str:
    try:
        return _ECHARTS_PATH.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def pack(html: str) -> str:
    """Compress report HTML into text that fits in a JSON column."""
    library = _echarts_source()
    if library:
        html = html.replace(library, _ECHARTS_MARKER)
    return base64.b64encode(gzip.compress(html.encode("utf-8"), mtime=0)).decode("ascii")


def unpack(archive: str | None) -> str | None:
    """Return the report HTML, or None when there is no readable copy."""
    if not archive:
        return None
    try:
        html = gzip.decompress(base64.b64decode(archive)).decode("utf-8")
    except (ValueError, OSError, EOFError):
        logger.warning("Stored report copy could not be read.", exc_info=True)
        return None
    return html.replace(_ECHARTS_MARKER, _echarts_source())


def pack_file(report_path: str | None, base_dir: Path) -> str | None:
    """Pack the HTML version of the report at ``report_path``, if it is on disk."""
    if not report_path:
        return None
    path = Path(report_path)
    if not path.is_absolute():
        path = base_dir / path
    try:
        return pack(path.with_suffix(".html").read_text(encoding="utf-8"))
    except OSError:
        logger.warning("Report %s could not be stored with its job.", report_path, exc_info=True)
        return None


def pack_charts(names: list[str], charts_dir: Path) -> dict[str, str]:
    """Copy chart images into text that fits in a JSON column, keyed by their name below ``charts_dir``."""
    copies = {}
    for name in names:
        try:
            copies[name] = base64.b64encode(_smaller_png((charts_dir / name).read_bytes())).decode("ascii")
        except OSError:
            logger.warning("Chart %s could not be stored with its job.", name, exc_info=True)
    return copies


def unpack_chart(state: dict | None, name: str) -> bytes | None:
    """Return the stored image, or None when there is no readable copy."""
    copy = ((state or {}).get(CHARTS_KEY) or {}).get(name)
    try:
        return base64.b64decode(copy, validate=True) if copy else None
    except ValueError:
        logger.warning("Stored chart %s could not be read.", name)
        return None


def _smaller_png(png: bytes) -> bytes:
    """Charts use few colours, so a palette image looks the same at a fraction of the size."""
    try:
        from PIL import Image
        with Image.open(BytesIO(png)) as image:
            small = BytesIO()
            image.convert("RGB").quantize(128).save(small, format="PNG", optimize=True)
    except (ImportError, OSError, ValueError):
        return png
    return min(small.getvalue(), png, key=len)
