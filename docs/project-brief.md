# Egyptian pharmaceutical master data project

This English brief summarizes the original project prompt. The Python files in [src](../src/) are reconstructions of the historical workflow. The original production scraper and reference workbook are outside this repository.

## Objective

Collect 5,000 human pharmaceutical registrations from the Egyptian Drug Authority’s [Egyptian Drug Database](https://eservices.edaegypt.gov.eg/EDASearch/SearchRegDrugs.aspx). Build a searchable Excel master and make registration, formulation, company and data quality information available for analysis in Power BI.

## Extraction and traceability

The [scraper](../src/eda_production_scraper_rebuilt.py) uses Playwright to navigate the site and lxml to parse result and detail tables. The operator completes the initial search and any CAPTCHA manually. The script checks that the detail page matches the listing before saving a registration. SQLite tracks registration numbers and visited result positions so the process can resume. Local HTML snapshots support later review.

Keep the raw JSON and Excel exports separate from edited workbooks. Retain the source page, row and registration number when investigating a discrepancy.

## Master data rules

| Decision | Rule |
| --- | --- |
| Identity | Use `Registration_Number` for joins. Retain the original `Product_Key` for reconciliation. |
| Composition | Keep ingredient names paired with strengths in source order. Show the first five pairs in the wide view and retain every pair in `All_Ingredients`. |
| Ownership | Populate `Owner_Company` from license holders. Keep the applicant separate. |
| Manufacturing | Keep manufacturers distinct from packagers, storage sites and batch releasers. |
| Missing values | Preserve blanks and flag missing information for review. |
| Name changes | Preserve source names by default. The optional mapping CSV requires `Raw_Name`, `Canonical_Name`, `Status`, `Evidence` and `Reviewer`. Only approved mappings apply. |

The wide view has 13 business fields comprising the drug name, five ingredient and strength pairs, the owner and the manufacturer. Additional columns support traceability and search. Enter a term in **Search!B3** to search across the complete ingredient list, including ingredients beyond position five.

## Validation

The [cleaner](../src/eda_data_cleaning_rebuilt.py) checks registration uniqueness, child records, key consistency, ingredient positions and declared ingredient counts. It reconciles the master with the input registrations. An optional `--compare-v2` argument accepts a separate historical workbook with a `Drug_Master` sheet.

For the included workbook, 3,804 registrations have one ingredient and 1,196 have multiple ingredients. Of these, 29 have more than five, with a maximum of 27. Keeping all ingredient rows prevents the five-pair view from truncating search coverage.

The included Power BI report reads the four source tables. The searchable master is a separate output. The reconstructed scripts do not generate the PBIX or PDF.
