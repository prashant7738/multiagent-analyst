"""The modules that understand one kind of business file, and which one applies.

To support another kind (banking, loans), write a module like sales.py and add
it to MODULES. Its result is stored in stats under its name.
"""
from collections.abc import Callable
from dataclasses import dataclass

import pandas as pd

from agents.analysis.sales import analyze_sales, sales_charts


@dataclass(frozen=True)
class BusinessModule:
    name: str
    analyze: Callable[[pd.DataFrame, dict], dict | None]
    """Figures for this kind of file, or None when the file is something else."""
    charts: Callable[[dict], list[dict]]


MODULES: tuple[BusinessModule, ...] = (
    BusinessModule(name="sales", analyze=analyze_sales, charts=sales_charts),
)


def analyze_business(frame: pd.DataFrame, schema_blueprint: dict) -> tuple[dict[str, dict | None], list[dict]]:
    """Results by module name and their charts. The first module that recognises the file takes it."""
    results: dict[str, dict | None] = {module.name: None for module in MODULES}
    for module in MODULES:
        result = module.analyze(frame, schema_blueprint)
        if result:
            results[module.name] = result
            return results, module.charts(result)
    return results, []
