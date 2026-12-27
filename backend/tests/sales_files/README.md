# Sales test files

24 sales files with answers worked out separately from the app
(`answers.json`). `tests/test_sales_files.py` runs each file through the
pipeline and compares.

| File name starts with | What it is |
|---|---|
| `real_` | Real sales, unchanged apart from choosing which lines and columns to keep. 7 files. |
| `restyled_` | Real sales numbers, rewritten in another shop layout (German export, till report, day-first dates). 3 files. |
| `madeup_` | Invented shops, written to cover layouts we had no open real file for. 14 files. |

`answers.json` says which of the three each file is.

## Sources

- **Gift shop** files: *Online Retail*, UCI Machine Learning Repository,
  Daqing Chen (2015), <https://doi.org/10.24432/C5BW33>, licensed
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Changes: lines
  selected by day or country; the `restyled_` files also change the layout,
  the daily file adds lines up per day.
- **Connecticut weekly** file: *Cannabis Retail Sales by Week Ending*,
  <https://data.ct.gov/d/ucaf-96h6>, public domain. Changes: four columns kept
  and the first one named.

## What these files do not prove

All real files come from two sources, and neither is a corner shop's own
till export. A good score here means the app handles these layouts, not every
layout. When a customer's file goes wrong, add an anonymised copy with its
right answers.

## Rebuilding

`python build.py "Online Retail.xlsx" ct_weekly.csv`. The Connecticut data
grows every week, so a rebuild changes that file and its answers.
