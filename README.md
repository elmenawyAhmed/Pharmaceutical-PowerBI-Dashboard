# Pharmaceutical Dashboard in Power BI

Explore **5,000 drug records** representing **4,990 distinct product keys**. The dashboard covers registration, marketing status, active ingredients, company roles, and data quality. The quality review identifies **814 issues across 644 products**. A single product can have several issues.

## Project files

- [Interactive Power BI report](Pharma.pbix)
- [Source Excel workbook](Pharmaceutical_PowerBI_Data.xlsx)
- [Five-page PDF summary](Pharma.pdf)

## Open and refresh the report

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

## How to read the numbers

The report uses four worksheets from the Excel workbook. These are `Drugs`, `Drug_Ingredients`, `Drug_Companies`, and `Data_Quality`. The workbook also includes preview, summary, and error sheets.

- **Record counts** include every row with a nonblank `Product_Key`.
- **Product counts** count each distinct key once within the selected category. A product can appear under multiple companies or ingredients, so category totals can exceed the overall product count.
- **Marketing status** reflects the status recorded in the workbook. It does not measure sales or current availability.

The PDF provides a static summary of the same data. Each chart identifies what it counts.
