# Power BI dashboard: build guide

The dashboard is built in **Power BI Desktop**, running in the Windows virtual machine in UTM. You don't need OneDrive, a school account or Python inside Windows.

```
Mac: python capstone/export_powerbi.py  ──►  capstone/datasets/powerbi_data.xlsx
                                                     │  (UTM shared folder)
Windows (UTM): Power BI Desktop  ◄───────────────────┘   click Refresh to reload
```

Pages, in order: **1a What happened · 1b Who owes what · 2 Why · 3 What's coming · 4 What to do**.

---

## Quick way: build the dashboard with the script

`build_world_debt_report.py` writes a **6-page dashboard**. Each page has a header with the main takeaway, a row of headline numbers, then two rows of charts. The numbers come from the **Charts** sheet, so they match the notebooks.

1. Do sections 0 and 1 below once (load the data, links, measures). Then in Power BI Desktop, **File → Save as → Power BI project (.pbip)**, zip the project folder, and put the zip in `capstone/` as `Archive.zip`.
2. On the Mac:
   ```bash
   capstone/bin/python capstone/export_powerbi.py
   ```
   ```bash
   capstone/bin/python capstone/build_world_debt_report.py capstone/Archive.zip
   ```
3. In Windows, open `capstone/WORLD_DEBT_ANALYSIS_BUILT/WORLD DEBT ANALYSIS.pbip` and click **Home → Refresh**. The first time, the refresh loads the new Charts table.
   Then **save (Ctrl+S)**. Power BI keeps its own saved copy of the data in the project folder: if you close without saving, the next time you open it you get the old copy, and charts added since then show blank.
4. **To get the .pbix:** in Power BI Desktop click **File → Save as**, then change the file type to **Power BI file (.pbix)**. Only Power BI Desktop can write a .pbix, so this step can't be scripted. The .pbip is the same report saved as plain files.

| Page | Headline numbers | Charts | From |
|---|---|---|---|
| 1 What happened | Total owed, debt vs economy, debt forgiven, countries using 15%+ of export earnings | Debt trend, poorer vs richer countries, forgiveness per year, export earnings spent on debt, growth in crisis years | Main.ipynb intro, forgiveness, Parts 7 and 10 |
| 2 Who owes what | Bond share, government share, long-term share, countries owing more than their economy | Most indebted, who governments borrow from (now and over time), government vs company debt | Parts 1–5 |
| 3 Why countries fall behind | Savings before falling behind vs paying on time, countries that started missing payments, overdue total | Furthest behind, same countries in 2016/2020/2025, before vs on-time, 3 "each dot is a country" charts, interest after crises | Diagnostic: Parts 6, 7, 9, 10 |
| 4 Ghana | Ghana in 2025: debt vs economy, export earnings on debt, overdue, savings, total debt | Ghana vs similar countries (3), who Ghana borrows from, savings over time, Ghana vs peers | Diagnostic: Part 8 |
| 5 What's coming | Warnings, hit rate, times more likely, low-savings and high-payments warnings, Region filter | Warned countries, most at risk, accuracy, the 3 warning lists | Prediction.ipynb |
| 6 What to do | | Six recommendations, each with its evidence | |

Everything below is the manual way, if you'd rather build or tweak visuals by hand.

---

## 0. One-time setup

### 0.1 Make the data file (Mac)
```bash
capstone/bin/python capstone/export_powerbi.py
```
`update_monthly.py` also runs this at the end, so after a monthly update the file is already fresh.

### 0.2 Share the folder with Windows (UTM)
1. Shut down the Windows VM. In UTM, select the VM → **Edit** → **Sharing**.
2. **Directory Share Mode:** `SPICE WebDAV`. Close the settings window.
3. Start the VM. In the UTM toolbar, click the **folder icon** → choose `WORLD DEBT ANALYSIS/capstone/datasets`.
4. In Windows, install **SPICE Guest Tools** if you haven't already (from the UTM website: *Guide → Windows → SPICE tools*). Then run `C:\Program Files\SPICE webdavd\map-drive.bat`.
5. The folder appears in File Explorer as drive **Z:**. Check that you can see `powerbi_data.xlsx` there.

*If the shared drive won't work:* copy `powerbi_data.xlsx` into Windows any way you like and point Power BI at that copy. You'll need to copy it again after each update.

### 0.3 Install Power BI Desktop (Windows)
Install it from the **Microsoft Store** (search "Power BI Desktop"). It's free and you don't need to sign in: close the sign-in box when it appears.
*On a Mac with Apple silicon, Windows runs the ARM version. Power BI Desktop still installs and runs, but the first start can be slow.*

---

## 1. Load the data

1. **Home → Get data → Excel workbook** → open `Z:\powerbi_data.xlsx`.
2. In the Navigator, tick all 8 sheets: `Countries`, `History`, `Lenders`, `Yearly`, `Before falling behind`, `Ghana vs peers`, `Accuracy`, `Behind rates`.
3. Click **Load**. You don't need to transform anything; the data is already clean.

| Table | One row per | Used on |
|---|---|---|
| Countries | country (120): latest risk scores, warning flags, 2016–25 averages | 1b, 2, 3, 4 |
| History | country × year, 2000–2025 | 1a, 1b, 2 |
| Lenders | country × year × lender (who governments owe) | 1b |
| Yearly | year: typical-country trends, totals, shock label | 1a, 2 |
| Before falling behind | warning sign × group (year before missing payments vs paying normally) | 2, 4 |
| Ghana vs peers | year × (Ghana / similar countries) | 2 |
| Accuracy | model test period | 3 |
| Behind rates | situation of countries already 5%+ overdue | 3, 4 |

### 1.1 Stop Power BI adding up Year
In the **Data** pane (right), for each table that has `Year` (History, Lenders, Yearly, Ghana vs peers): click `Year` → **Column tools** → **Summarization: Don't summarize**.

### 1.2 Add a Years table
**Modeling → New table**, paste:
```DAX
Years = DISTINCT ( History[Year] )
```

### 1.3 Link the tables
Open **Model view** (third icon on the left). First **delete any lines Power BI drew by itself**: right-click each line → Delete. Then drag column onto column to create exactly these links:

| From (one) | To (many) |
|---|---|
| `Countries[country_code]` | `History[country_code]` |
| `Countries[country_code]` | `Lenders[country_code]` |
| `Years[Year]` | `History[Year]` |
| `Years[Year]` | `Lenders[Year]` |
| `Years[Year]` | `Yearly[Year]` |

Each one should show **1 → \*** with single direction. Leave `Before falling behind`, `Ghana vs peers`, `Accuracy` and `Behind rates` unlinked: they're small standalone tables.

### 1.4 Sort the risk levels properly
Data pane → `Countries[Level (by 2027)]` → **Column tools → Sort by column → Level order**.

### 1.5 Measures
Select the `Countries` table → **Home → New measure**, paste one measure, press Enter, and repeat for each.

```DAX
Total debt ($tn) = DIVIDE ( SUM ( History[Total debt ($bn)] ), 1000 )
```
```DAX
Average debt (% of GNI) = AVERAGE ( History[Debt (% of GNI)] )
```
```DAX
Average government debt (% of GNI) = AVERAGE ( History[Government debt (% of GNI)] )
```
```DAX
Average company debt (% of GNI) = AVERAGE ( History[Company debt (% of GNI)] )
```
```DAX
Average short-term debt (%) = AVERAGE ( History[Short-term debt (% of debt)] )
```
```DAX
Lender share = DIVIDE ( SUM ( Lenders[Owed ($bn)] ), CALCULATE ( SUM ( Lenders[Owed ($bn)] ), ALL ( Lenders[Lender] ) ) )
```
```DAX
Debt forgiven ($bn) = SUM ( History[Debt forgiven ($bn)] )
```
```DAX
Countries started missing payments = SUM ( History[Started missing payments (1 = yes)] )
```
```DAX
Countries scored = COUNT ( Countries[Risk 2026] )
```
```DAX
Missed-payment warnings = SUM ( Countries[Missed-payment warning] )
```
```DAX
Reserves warnings = SUM ( Countries[Reserves warning] )
```
```DAX
Payments warnings = SUM ( Countries[Payments warning] )
```
```DAX
Countries with 2+ warnings = CALCULATE ( COUNTROWS ( Countries ), Countries[Warnings (of 3)] >= 2 )
```
```DAX
Already behind = CALCULATE ( COUNTROWS ( Countries ), Countries[Overdue now (%)] >= 5 )
```
```DAX
Warnings that came true (%) = CALCULATE ( MAX ( Countries[Past hit rate (%)] ), ALL ( Countries ), Countries[Level (by 2027)] = "High (warning)" )
```
```DAX
Times more likely than average = DIVIDE ( [Warnings that came true (%)], 8.5 )
```
*8.5% = share of all country-years that fell behind within 2 years in the test years (Prediction.ipynb, Step 8).*
```DAX
Average AUC (missed payments) = CALCULATE ( AVERAGE ( Accuracy[AUC] ), Accuracy[Warning] = "Missed payments (by 2027)" )
```
```DAX
Cash saved before falling behind (%) = CALCULATE ( MAX ( 'Before falling behind'[Typical value] ), 'Before falling behind'[Sign] = "Cash saved (% of debt)", 'Before falling behind'[Group] = "Countries about to fall behind" )
```
```DAX
Cash saved when paying normally (%) = CALCULATE ( MAX ( 'Before falling behind'[Typical value] ), 'Before falling behind'[Sign] = "Cash saved (% of debt)", 'Before falling behind'[Group] = "Countries paying on time" )
```
```DAX
Countries paying 15%+ of exports (2025) = CALCULATE ( SUM ( Yearly[Countries paying 15%+ of exports] ), Yearly[Year] = 2025 )
```

Formatting: select `Lender share` → **Measure tools → Format: Percentage**. Set the others to 1 decimal place (0 for counts).

---

## How to build any visual
Click an empty part of the page → click the visual's icon in **Visualizations** → drag fields from **Data** into the wells (X-axis, Y-axis, Legend…).
- **Visual filter:** drag a field into **Filters on this visual**.
- **Title:** **Format visual (paintbrush) → General → Title**.
- **Takeaway text:** **Insert → Text box**.

Columns from `Yearly` have one row per year, so their default **Sum** is just the value. That's fine.

---

## Page 1a: What happened (2000–2025)

Rename the page (double-click the tab at the bottom): **What happened**.

| # | Visual | Fields | Filters / notes |
|---|---|---|---|
| 1 | **Card** | `Total debt ($tn)` | Visual filter `Years[Year]` = 2025 → shows **9.4** |
| 2 | **Card** | `Yearly[Typical debt (% of GNI)]` | Visual filter `Yearly[Year]` = 2025 → **40.6** |
| 3 | **Card** | `Countries paying 15%+ of exports (2025)` | → **49** |
| 4 | **Line chart**: "Debt vs size of economy, typical country" | X `Yearly[Year]`, Y `Typical debt (% of GNI)` | Turn on **Data labels** |
| 5 | **Line chart**: "Debt by income group" | X `History[Year]`, Y `Average debt (% of GNI)`, Legend `History[Income group (that year)]` | Visual filter: Income group **is not** High income (only 0–1 country a year) |
| 6 | **Clustered column chart**: "Debt forgiven" | X `Yearly[Year]`, Y `Yearly[Debt forgiven ($bn)]` | Spikes in 2005–06 |
| 7 | **Line chart**: "Share of exports spent on debt, typical country" | X `Yearly[Year]`, Y `Typical debt payments (% of exports)` | Analytics pane (magnifier) → **Constant line** at 15, label "warning level" |
| 8 | **Line and clustered column chart**: "Missed payments" | X `Yearly[Year]`, Column Y `Overdue debt ($bn)`, Line Y `Yearly[Countries started missing payments]` | |

**Takeaway text box:**
> Debt fell from 63% to 29% of GNI (2002–08), helped by debt forgiveness in 2005–06. It then climbed back to 53% in the 2020 COVID year. Total debt reached $9.4 trillion in 2025, and 49 countries now spend over 15% of export earnings on debt, double the 24 of 2010.

---

## Page 1b: Who owes what

Add a **Slicer** with `Countries[Region]`. Every visual on this page also gets the visual filter `Years[Year]` **is greater than or equal to 2016**, unless the table says otherwise.

| # | Visual | Fields | Filters / notes |
|---|---|---|---|
| 1 | **Clustered bar chart**: "Debt by region (2016–25 average, % of GNI)" | Y `Countries[Region]`, X `Average debt (% of GNI)` | Sort descending |
| 2 | **Stacked bar chart**: "Government vs company debt by region" | Y `Countries[Region]`, X `Average government debt (% of GNI)` + `Average company debt (% of GNI)` | |
| 3 | **Clustered bar chart**: "Highest debt, 2016–25" | Y `Countries[Country]`, X `Countries[2016–25 debt (% of GNI)]` | Filter `Country` → **Top N** 10 by `2016–25 debt (% of GNI)` (no year filter needed) |
| 4 | **Donut chart**: "Who governments owe, 2016–25" | Legend `Lenders[Lender]`, Values `Lender share` | |
| 5 | **100% stacked column chart**: "Lender mix over time" | X `Lenders[Year]`, Y `Owed ($bn)`, Legend `Lenders[Lender]` | **No** year filter: shows bonds rising from 24% (2000) to 41% (2025) |
| 6 | **Clustered bar chart**: "Most debt due within a year" | Y `Countries[Region]`, X `Average short-term debt (%)` | |

**Takeaway:**
> Europe & Central Asia owes the most (68% of GNI), mainly because of company borrowing. Governments increasingly borrow from bond investors: bonds went from 24% of government debt in 2000 to 41% in 2025, and bonds are the most expensive lender (page 2).

---

## Page 2: Why countries fall behind

| # | Visual | Fields | Filters / notes |
|---|---|---|---|
| 1 | **Clustered bar chart**: "Countries about to fall behind vs countries paying on time" | Y `Before falling behind[Sign]`, X `Typical value`, Legend `Group` | Optional: visual filter to keep only Cash saved (% of debt), Debt (% of GNI), Debt payments (% of exports), Economy growth (%), Inflation (%) |
| 2 | **Card** ×2 | `Cash saved before falling behind (%)` and `Cash saved when paying normally (%)` | → **14** vs **36** |
| 3 | **Clustered column chart**: "Economy growth, typical country (shock years coloured)" | X `Yearly[Year]`, Y `Typical economy growth (%)`, Legend `Yearly[Shock]` | The shock years stand out in colour |
| 4 | **Line chart**: "Interest payments growth" | X `Yearly[Year]`, Y `Typical interest growth (%)` | Jumps in 2022 (+27%) and 2023 (+43%) |
| 5 | **Scatter chart**: "Bond-heavy borrowers pay more interest" | X `Countries[2016–25 bond share (%)]`, Y `Countries[2016–25 interest on new loans (%)]`, Values `Countries[Country]` | Analytics → **Trend line** on |
| 6 | **Scatter chart**: "Expensive debt eats exports" | X `Countries[2016–25 interest on new loans (%)]`, Y `Countries[2016–25 debt payments (% of exports)]`, Values `Country` | Trend line on |
| 7 | **Line chart** ×3: "Ghana vs similar countries" | X `Ghana vs peers[Year]`, Legend `Who`, Y = `Debt (% of GNI)` / `Debt payments (% of exports)` / `Overdue (% of debt)` (one chart each) | |
| 8 | **Matrix**: "Regions side by side (2016–25)" | Rows `Countries[Region]`, Values `Average debt (% of GNI)`, `Average government debt (% of GNI)`, `Average company debt (% of GNI)`, `Average short-term debt (%)` | Visual filter `Years[Year]` ≥ 2016 |

**Takeaway:**
> The year before countries start missing payments, their cash covers only 14% of their debt, against 36% for countries paying normally. Their debt is also bigger (59% vs 40% of GNI) and their economies grow more slowly. Every shock (2009, 2015, 2020) pushed debt up as economies shrank. Bond-heavy borrowers pay more interest, and that interest eats into exports. Ghana's low payments since 2022 come from missed payments, not strength.

*Being honest about interest:* interest rates on new loans were **not** higher before countries fell behind (1.6% vs 2.1%), because the poorest countries borrow cheaply from development lenders. The interest story is about **bonds and cost**, not a direct warning sign, so don't claim "rising interest predicts default".

---

## Page 3: What's coming (2026–27)

Add **Slicers**: `Countries[Region]` and `Countries[Level (by 2027)]`.

| # | Visual | Fields | Filters / notes |
|---|---|---|---|
| 1 | **Cards** | `Missed-payment warnings` (8), `Warnings that came true (%)` (45), `Times more likely than average` (≈5), `Reserves warnings` (14), `Payments warnings` (26), `Already behind` (23) | |
| 2 | **Clustered bar chart**: "Highest risk of falling behind by 2027" | Y `Countries[Country]`, X `Countries[Risk by 2027]` | Filter `Country` → Top N 15 by `Risk by 2027`. Analytics → **Constant line** at 50, label "warning" |
| 3 | **Table**: "More than one warning" | `Country`, `Risk by 2027`, `Reserves risk 2026`, `Payments risk 2026`, `Warnings (of 3)` | Visual filter `Warnings (of 3)` ≥ 2 → Djibouti, Fiji, Liberia, Sri Lanka |
| 4 | **Table** ×2: "Reserves running low in 2026" / "Debt payments over 20% of exports in 2026" | `Country` + `Reserves risk 2026` (first) or `Payments risk 2026` (second) | Visual filter `Reserves warning` = 1 (first) / `Payments warning` = 1 (second) |
| 5 | **Table**: "Already behind (5%+ overdue): what happened to similar countries before" | `Country`, `Overdue now (%)`, `Situation`, `Still behind by 2027 (%)`, `Gets worse by 2027 (%)`, `Past cases` | Visual filter `Overdue now (%)` ≥ 5 |
| 6 | **Filled map**: "Risk by 2027" | Location `Countries[Country]`, Color saturation `Risk by 2027` | See *If the map won't show* below |
| 7 | **Clustered column chart**: "Model accuracy by period" | X `Accuracy[Predict years]`, Y `AUC` | Visual filter `Warning` = Missed payments (by 2027). Card next to it: `Average AUC (missed payments)` = **0.85** |
| 8 | **Table**: "Cash warnings accuracy" | `Accuracy[Warning]`, `AUC`, `AUC, countries fine this year` | Visual filter `Warning` is not Missed payments (by 2027) |

Optional **conditional formatting**: in a table, open the field's dropdown in the Columns well → **Conditional formatting → Background color** (for example red when `Risk by 2027` ≥ 50).

**Takeaway:**
> 8 countries get a warning for 2026–27, led by Djibouti, Moldova and Serbia. In past tests, 45% of warned countries really fell behind, about 5× the average. Djibouti and Liberia also have a low-savings warning, and Sri Lanka a high-debt-payments warning. The 23 countries already behind aren't scored: past countries in the same situation mostly stayed behind.

*The model scores vary by period (AUC 0.76–0.89, 22–50% of warnings came true) but don't get worse over time.*

### If the map won't show
1. **File → Options and settings → Options → Global → Security** → tick **Use Map and Filled Map visuals** → OK, then restart Power BI Desktop.
2. If a country lands in the wrong place, select `Countries[Country]` → **Column tools → Data category: Country/Region**.
3. Still blank (for example no internet in the VM)? Delete the map. Bar chart #2 already tells the same story.

---

## Page 4: What to do

Each recommendation sits next to the visual that supports it. Copy a visual from an earlier page (Ctrl+C / Ctrl+V), then add a text box beside it.

| # | Recommendation | Evidence (number) | Put next to it |
|---|---|---|---|
| 1 | **Keep a cash buffer: at least 3 months of imports, and don't let reserves drain.** | Before falling behind, cash covered 14% of debt vs 36% for countries paying normally. The reserves warning is the most accurate of the three (AUC 0.96). 14 countries are flagged for 2026. | Cards from page 2 #2 + reserves table page 3 #4 |
| 2 | **Watch debt payments against export earnings; treat 15–20% as the danger zone.** | 49 countries were above 15% in 2025, double the 24 of 2010. 26 countries are flagged to go over 20% next year (AUC 0.90). | Line chart page 1a #7 |
| 3 | **Prefer cheaper development-lender debt over bonds.** | Countries with more bond debt pay more interest on new loans (trend in scatter page 2 #5), and higher interest means more of exports goes on debt (page 2 #6). Bonds grew from 24% to 41% of government debt. | Scatter page 2 #5 + 100% column page 1b #5 |
| 4 | **Act early on watchlist countries, starting with those with 2+ warnings.** | Warned countries fell behind 45% of the time vs 8.5% on average (≈5×). Djibouti, Liberia and Sri Lanka carry two warnings. Fiji has two as well, for low savings and high debt payments, but a low missed-payments score. Zambia started falling behind 3 years before its official default. | Table page 3 #3 |
| 5 | **Once behind, settle with lenders quickly.** | About 9 in 10 countries with 10%+ overdue were still behind 2 years later. If overdue debt rose last year, it got worse again 53–68% of the time. | `Behind rates` table as a **Table** visual |
| 6 | **Build buffers in good years, because shocks hit fast.** | Every shock (2009, 2015, 2020) pushed typical debt up as economies shrank. COVID raised it from 44% to 53% of GNI in one year. | Column chart page 2 #3 |

*Footnote text box:* "Evidence from World Bank International Debt Statistics, 2000–2025, 120 countries. Historical patterns, not guarantees."

---

## Updating the dashboard
1. On the Mac, run `capstone/bin/python capstone/update_monthly.py`. It updates the scores and rewrites `powerbi_data.xlsx`. (Or run `export_powerbi.py` on its own after re-running the notebooks.)
2. In Power BI Desktop: **Home → Refresh**, then **save (Ctrl+S)**.
3. Save the report (**File → Save**) somewhere in Windows, for example Documents, as `World Debt.pbix`.

Automatic refresh with no clicks would need the report published to the Power BI website plus a gateway running on Windows. That's a later step, not needed for the dashboard itself.
