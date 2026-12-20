# Egyptian Pharmaceutical Data Pipeline

This project follows **5,000 human pharmaceutical registrations** from the Egyptian Drug Authority’s [Egyptian Drug Database](https://eservices.edaegypt.gov.eg/EDASearch/SearchRegDrugs.aspx) through extraction, validation, Excel search and Power BI reporting.

| Stage | Implementation | Output |
| --- | --- | --- |
| Extract | [Python scraper](src/eda_production_scraper_rebuilt.py) · Playwright, lxml and SQLite | Registration details, ingredient and company records, JSON and Excel exports |
| Clean and validate | [Python cleaner](src/eda_data_cleaning_rebuilt.py) · pandas and XlsxWriter | Searchable Excel master, cleaning log and validation report |
| Analyze | [Power BI dashboard](Pharma.pbix) · [Excel dataset](Pharmaceutical_PowerBI_Data.xlsx) | Five interactive pages covering products, ingredients, companies and quality |
| Review | [PDF summary](Pharma.pdf) · [Project brief and data rules](docs/project-brief.md) | Charts, source definitions and validation criteria |

The two scripts reconstruct the historical workflow. The bundled dataset is a saved snapshot. You can validate it locally without contacting the source website.

## What the data shows

| Measure | Result |
| --- | ---: |
| Unique registration numbers | 5,000 |
| Distinct legacy product keys | 4,990 |
| Ingredient rows | 6,849 |
| Company and role rows | 16,225 |
| Quality observations | 814 |
| Registrations with more than five ingredients | 29 |

**Why the dashboard shows 4,990 products.** Seven legacy keys are shared across 17 registrations. The cleaner preserves all 5,000 registrations by using `Registration_Number` as the identifier. Power BI counts distinct `Product_Key` values, so its product totals differ from registration counts. A single registration can have multiple quality observations.

## Run the pipeline locally

From the repository root in Windows PowerShell, set up Python 3.12 and install the [dependencies](requirements.txt).

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Validate the included dataset

```powershell
.\.venv\Scripts\python.exe src/eda_data_cleaning_rebuilt.py Pharmaceutical_PowerBI_Data.xlsx --verify-only
```

This command prints a JSON summary without writing a workbook. The counts above were verified against the included Excel file. Both scripts passed Python compilation. Live extraction and Excel formula recalculation were not tested in this check.

### Build the searchable master

```powershell
.\.venv\Scripts\python.exe src/eda_data_cleaning_rebuilt.py Pharmaceutical_PowerBI_Data.xlsx --output build/Drug_Master.xlsx
```

Open `build/Drug_Master.xlsx` in Excel and enter an ingredient in **Search!B3**. The cleaner also writes `Drug_Master.cleaning_log.csv` and `Drug_Master.validation.json` in the same folder.

### Collect a new sample (optional)

Check that the source permits your intended use and request volume. Start with a small sample.

```powershell
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe src/eda_production_scraper_rebuilt.py --target 10 --delay 5
```

Select **Human Pharmaceutical**, complete any CAPTCHA manually, run the search and follow the terminal prompt. Review the exported workbook in `eda_rebuilt_project/data/raw/` before passing its path to the cleaner. Use a separate `--root` for an independent run. The scraper retains local state between runs.

## Power BI report

Open `Pharma.pbix` in Power BI Desktop to explore the embedded data. To refresh the report on another computer, download the Excel workbook and follow these steps.

1. Go to **Home > Transform data > Data source settings**.
2. Select the Excel source, choose **Change Source**, and browse to `Pharmaceutical_PowerBI_Data.xlsx`.
3. Select **Close**, then **Refresh**. Keep the original worksheet and column names.

## Explore the dashboard

| Page | What to try |
| --- | --- |
| Product overview | Select **Marketed** under **Marketing Status** to compare marketed products by dosage form and registration type. |
| Ingredients | Select an active ingredient to see drug names and strengths. |
| Companies | Select **Manufacturer** under **Company Type**, then choose a country in the chart to narrow the company list. |
| Quality review | Select `MISSING_MANUFACTURER` to find records with no manufacturer listed. |
| Product directory | Choose a drug name to review registration numbers, applicants, and license status. |

Use the eraser icon to clear a filter. Select a highlighted bar again to clear the chart selection.

Marketing status reflects the workbook snapshot. It does not measure sales or current availability.
