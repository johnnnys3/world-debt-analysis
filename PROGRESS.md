# Progress

Requirements: `SPEC.md`. Terms: `CONTEXT.md`.

| Slice | Status |
|---|---|
| 1. Monthly refresh in Airflow | Built, in review (pull request 1) |
| 2. Yearly downloads, snapshots, change detection | Next |
| 3. Cleaning module | To do |
| 4. Retraining module (needs 3) | To do |
| 5. Full flow: publish revisions, hold a new data year (needs 1, 2, 4) | To do |

## Decisions

- Python modules in `capstone/pipeline`, with a thin DAG. Tasks use the project's Python, not Airflow's.
- Versioned files, no database and no dbt.
- Retraining refits the published method. It does not choose a new model.
- Monthly data may be up to 8 months old for the typical country (it was 5 months old in December 2026).

## For the next slices

- IDS API: `/v2/sources/6/country/all/series/{code}/counterpart-area/WLD/time/all/data`. The usual `/indicator/` address does not work for IDS.
- `Principal_Repayments_LT_USD` is `DT.AMT.DLTF.CD` and `Disbursements_LT_USD` is `DT.DIS.DLTF.CD` (both include IMF). Arrears are `DT.AXA.DLXF.CD` and `DT.IXA.DLXF.CD`.
- OGHIST: `https://ddh-openapi.worldbank.org/resources/DR0095334/download`
- `update_monthly.py` has the 0.5 warning cut-off and the label `2025 (yearly)` written in. Slice 4 must take the cut-off from the retrained model.
