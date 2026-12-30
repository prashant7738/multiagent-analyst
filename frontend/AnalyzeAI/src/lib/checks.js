// Plain wording for the checks Agent 5 runs (backend/agents/agent_5.py).
const CHECKS = {
  source_totals: "The totals in the report were not a plain match with your uploaded file.",
  sales_total: "The sales total could not be matched to your uploaded file.",
  row_reconciliation: "The number of rows changed while the file was being read.",
  schema_dataframe_consistency: "Some columns in your file could not be read.",
  quality_score_bounds: "The data quality score could not be worked out.",
  stats_numeric_sanity: "Some statistics could not be calculated from this file.",
  chart_artifact_integrity: "One or more charts could not be saved.",
  trend_sample_sufficiency: "There are too few dates to be sure about some trends.",
  business_rule_validation: "Some amounts look unusual, such as a tax or total that does not add up.",
  category_normalization_safety: "Different spellings of the same name may have been grouped together.",
  semantic_tagging_agreement: "The meaning of some columns was not clear.",
};

const sentence = (text) => {
  const words = text.replaceAll("_", " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
};

export const describeCheck = (name) => CHECKS[name] || `${sentence(name)} needs a look.`;

/** Alt text; the title is drawn in the image. "dist_paid_by_b3c5553bf3.png" → "Dist paid by" */
export const chartTitle = (name, index) =>
  sentence(String(name || "").replace(/(_[0-9a-f]{10})?\.[a-z]+$/i, "")) || `Chart ${index + 1}`;
