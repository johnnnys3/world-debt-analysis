# World Bank codes for the yearly debt file

Each numeric column in `Developing_Countries_WB_Debt_2000_2026.csv` and its International Debt Statistics (IDS) series. On 31 December 2026 every one matched the file for 2000-2025 (within 0.01%).

- **Address:** `https://api.worldbank.org/v2/sources/6/country/all/series/{code}/counterpart-area/WLD/time/all/data?format=json&per_page=20000&page={n}`. The usual `/indicator/{code}?source=6` address does not work.
- **Years** come back as `YR2025`. The response also has aggregates, so keep only our 120 countries.
- **Country, Region, Income_Group, Lending_Type** come from `https://api.worldbank.org/v2/country?format=json&per_page=400`. All matched after trimming spaces.
- **Data_Status** is not in the API. In the file, 2000-2025 are `Actual` and 2026 is `Scheduled (future debt service)`. The 2026 rows have only three numeric columns filled: `Debt_Service_Total_USD`, `Interest_Public_PPG_USD` and `Principal_Public_PPG_USD`.

| Column | Series |
|---|---|
| `Ext_Debt_Total_USD` | `DT.DOD.DECT.CD` |
| `Ext_Debt_Public_PPG_USD` | `DT.DOD.DPPG.CD` |
| `Ext_Debt_Private_PNG_USD` | `DT.DOD.DPNG.CD` |
| `Short_Term_Debt_USD` | `DT.DOD.DSTC.CD` |
| `IMF_Credit_USD` | `DT.DOD.DIMF.CD` |
| `Debt_Multilateral_USD` | `DT.DOD.MLAT.CD` |
| `Debt_Bilateral_USD` | `DT.DOD.BLAT.CD` |
| `Debt_Bonds_USD` | `DT.DOD.PBND.CD` |
| `Debt_Commercial_Banks_USD` | `DT.DOD.PCBK.CD` |
| `Debt_IDA_USD` | `DT.DOD.MIDA.CD` |
| `Ext_Debt_pct_GNI` | `DT.DOD.DECT.GN.ZS` |
| `Ext_Debt_pct_Exports` | `DT.DOD.DECT.EX.ZS` |
| `Concessional_Debt_pct_Total` | `DT.DOD.ALLC.ZS` |
| `Short_Term_pct_Total` | `DT.DOD.DSTC.ZS` |
| `Debt_Service_Total_USD` | `DT.TDS.DECT.CD` |
| `Debt_Service_pct_Exports` | `DT.TDS.DECT.EX.ZS` |
| `Debt_Service_pct_GNI` | `DT.TDS.DECT.GN.ZS` |
| `Interest_Payments_USD` | `DT.INT.DECT.CD` |
| `Interest_Public_PPG_USD` | `DT.INT.DPPG.CD` |
| `Principal_Public_PPG_USD` | `DT.AMT.DPPG.CD` |
| `Principal_Repayments_LT_USD` | `DT.AMT.DLTF.CD` |
| `Disbursements_LT_USD` | `DT.DIS.DLTF.CD` |
| `Net_Debt_Flows_USD` | `DT.NFL.DECT.CD` |
| `New_Commitments_PPG_USD` | `DT.COM.DPPG.CD` |
| `Avg_Interest_New_Commitments_pct` | `DT.INR.DPPG` |
| `Avg_Maturity_New_Commitments_yrs` | `DT.MAT.DPPG` |
| `Grace_Period_New_Commitments_yrs` | `DT.GPA.DPPG` |
| `Grant_Element_New_Commitments_pct` | `DT.GRE.DPPG` |
| `Principal_Arrears_LT_USD` | `DT.AXA.DLXF.CD` |
| `Interest_Arrears_LT_USD` | `DT.IXA.DLXF.CD` |
| `Debt_Forgiveness_USD` | `DT.DFR.DPPG.CD` |
| `Reserves_USD` | `FI.RES.TOTL.CD` |
| `Reserves_pct_Ext_Debt` | `FI.RES.TOTL.DT.ZS` |
| `Reserves_Months_Imports` | `FI.RES.TOTL.MO` |
| `USD_Share_of_Debt_pct` | `DT.CUR.USDL.ZS` |
| `Euro_Share_of_Debt_pct` | `DT.CUR.EURO.ZS` |
| `Remittances_USD` | `BX.TRF.PWKR.CD.DT` |
| `FDI_Inflows_USD` | `BX.KLT.DINV.CD.DT` |
| `GNI_USD` | `NY.GNP.MKTP.CD` |
| `Exports_GS_USD` | `BX.GSR.TOTL.CD` |
