"""EDA EDDB scraper reconstructed from saved HTML, JSON and project run logs.

NOT the original v3.1 source. Uses lxml instead of BeautifulSoup.
Run only if access and the intended extraction volume are permitted.
Never solves CAPTCHA or bypasses access limits.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from lxml import html

URL = "https://eservices.edaegypt.gov.eg/EDASearch/SearchRegDrugs.aspx"
PREFIX = "ContentPlaceHolder1_ui_"
RESULTS_ID = PREFIX + "GVDrugsData"
GENERICS_ID = PREFIX + "gvGenerics"
COMPANIES_ID = PREFIX + "gvCompanies"


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def text(node):
    return " ".join(node.text_content().split())


def norm(value):
    return " ".join(value.split()).casefold()


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False,
                                     sort_keys=True).encode()).hexdigest()


def node_by_id(doc, element_id):
    return next(iter(doc.xpath("//*[@id=$id]", id=element_id)), None)


def field(doc, suffix):
    node = node_by_id(doc, PREFIX + suffix)
    return "" if node is None else (node.get("value") if
                  node.get("value") is not None else text(node)).strip()


def data_rows(table):
    if table is None:
        return
    for tr in table.xpath(".//tr"):
        cells = tr.xpath("./td")
        if cells and not any(c.xpath(".//table") for c in cells):
            yield cells


def parse_results(source):
    doc = html.fromstring(source)
    table = node_by_id(doc, RESULTS_ID)
    if table is None:
        raise ValueError("Search results table not found")
    out = []
    for cells in data_rows(table):
        if len(cells) != 6:
            continue
        links = [a for a in cells[5].xpath(".//a")
                 if text(a).casefold() == "view" and a.get("id")]
        if len(links) != 1:
            continue
        out.append(dict(drug_name=text(cells[1]), generics_raw=text(cells[2]),
                        applicant=text(cells[3]), dosage_form=text(cells[4]),
                        view_id=links[0].get("id")))
    if not out:
        raise ValueError("No View product rows")
    return out


def results_fingerprint(rows):
    return digest([[r[k] for k in ("drug_name", "generics_raw",
                   "applicant", "dosage_form")] for r in rows])


def parse_details(source, listing):
    doc = html.fromstring(source)
    reg = field(doc, "txtRegNo")
    name = field(doc, "txtTradeName")
    if not reg or not name or norm(name) != norm(listing["drug_name"]):
        raise ValueError("Registration missing or detail/listing name mismatch")
    generic = node_by_id(doc, GENERICS_ID)
    if generic is None:
        raise ValueError("Generics table not found")
    ingredients = []
    for cells in data_rows(generic):
        raw = [text(c) for c in cells]
        if len(raw) < 4 or not raw[0].isdigit() or not raw[1]:
            raise ValueError("Unexpected ingredient layout: " + repr(raw))
        ingredients.append(dict(ingredient_order=int(raw[0]),
                                active_ingredient=raw[1],
                                strength=" ".join(x for x in raw[2:4] if x),
                                raw_columns=raw))
    if not ingredients or len({r["ingredient_order"] for r in ingredients}) != len(ingredients):
        raise ValueError("No ingredients or duplicate ingredient order")
    ingredients.sort(key=lambda r: r["ingredient_order"])
    companies = []
    company_table = node_by_id(doc, COMPANIES_ID)
    # No company table may mean a partial load. Do not silently accept it.
    if company_table is None:
        raise ValueError("Companies table not found; inspect manually")
    for cells in data_rows(company_table):
        raw = [text(c) for c in cells]
        if len(raw) != 4 or not raw[0].isdigit():
            raise ValueError("Unexpected company layout: " + repr(raw))
        companies.append(dict(company_name=raw[1], country=raw[2],
                              company_type=raw[3], raw_columns=raw))

    def names(roles):
        return list(dict.fromkeys(c["company_name"] for c in companies
                                  if norm(c["company_type"]) in roles and c["company_name"]))

    owners = names({"licensor holder", "license holder"})
    manufacturers = names({"manufacturer"})
    issues = []
    if not owners:
        issues.append("MISSING_LICENSE_HOLDER")
    if not manufacturers:
        issues.append("MISSING_MANUFACTURER")
    if len(owners) > 1:
        issues.append("MULTIPLE_LICENSE_HOLDERS")
    if len(manufacturers) > 1:
        issues.append("MULTIPLE_MANUFACTURERS")
    route = field(doc, "txtRoute")
    if not route:
        issues.append("MISSING_ROUTE")
    if len(ingredients) > 5:
        issues.append("INGREDIENT_COUNT_EXCEEDS_5")
    if any(not x["strength"] for x in ingredients):
        issues.append("MISSING_STRENGTH")
    return dict(product_key=digest(["EDA", reg]), registration_number=reg,
                drug_name=name, applicant=field(doc, "txtApplicant") or listing["applicant"],
                dosage_form=field(doc, "txtDosageForm") or listing["dosage_form"],
                product_type=field(doc, "txtProdType"), route=route,
                registration_type=field(doc, "txtRegType"),
                marketing_type=field(doc, "txtMarketingType"),
                marketing_status=field(doc, "txtMarketingStatus"),
                license_status=field(doc, "txtLicStatus"),
                ingredients=ingredients, ingredient_count=len(ingredients),
                companies=companies, manufacturers=manufacturers,
                license_holders=owners, generics_raw=listing["generics_raw"],
                quality_issues=issues, validation_status="REVIEW" if issues else "PASS",
                source_url=URL, extracted_at=now())


def wait_stable(page, parse, fingerprint, timeout=90, reject=None):
    """Retry reading, never repeatedly click. Two equal parsed snapshots."""
    from playwright.sync_api import Error as PlaywrightError
    deadline = time.monotonic() + timeout
    previous = None
    last = None
    while time.monotonic() < deadline:
        try:
            body = page.content()
            value = parse(body)
            sig = fingerprint(value)
            if reject is not None and sig == reject:
                previous = None
            elif sig == previous:
                return value, body
            else:
                previous = sig
        except (ValueError, PlaywrightError) as exc:
            if page.is_closed():
                raise RuntimeError("Browser page closed") from exc
            previous, last = None, str(exc)
        page.wait_for_timeout(1200)
    raise RuntimeError(f"No stable verified page within {timeout}s; last error: {last}")


def connect(path):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS products(
            registration_number TEXT PRIMARY KEY, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS visited_slots(
            page_no INTEGER NOT NULL, page_signature TEXT NOT NULL,
            row_no INTEGER NOT NULL, registration_number TEXT NOT NULL
                REFERENCES products(registration_number),
            PRIMARY KEY(page_no,page_signature,row_no));
        CREATE TABLE IF NOT EXISTS errors(
            observed_at TEXT, page_no INTEGER, row_no INTEGER,
            drug_name TEXT, error TEXT);
    """)
    return conn


def save(conn, record, page_no, signature, row_no):
    reg = record["registration_number"]
    record.update(source_page=page_no, source_row=row_no)
    with conn:
        conn.execute("INSERT OR IGNORE INTO products VALUES(?,?)",
                     (reg, json.dumps(record, ensure_ascii=False)))
        conn.execute("INSERT OR REPLACE INTO visited_slots VALUES(?,?,?,?)",
                     (page_no, signature, row_no, reg))


def count(conn):
    return conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]


def export(conn, output_dir, run_id):
    import pandas as pd
    records = [json.loads(x[0]) for x in conn.execute("SELECT payload FROM products ORDER BY rowid")]
    prefix = output_dir / ("eda_rebuilt_" + run_id)
    prefix.with_suffix(".json").write_text(json.dumps(records, ensure_ascii=False, indent=2),
                                           encoding="utf-8")
    drugs, ingredients, companies, quality = [], [], [], []
    for r in records:
        base = dict(Product_Key=r["product_key"], Registration_Number=r["registration_number"],
                    Drug_Name=r["drug_name"])
        drugs.append(dict(**base, Applicant=r["applicant"], Dosage_Form=r["dosage_form"],
                          Ingredient_Count=r["ingredient_count"],
                          License_Holders=" | ".join(r["license_holders"]),
                          Manufacturers=" | ".join(r["manufacturers"]),
                          Marketing_Status=r["marketing_status"], License_Status=r["license_status"],
                          Registration_Type=r["registration_type"], Source_Page=r["source_page"],
                          Source_Row=r["source_row"], Source_URL=r["source_url"],
                          Validation_Status=r["validation_status"]))
        ingredients.extend(dict(**base, Ingredient_Order=x["ingredient_order"],
                                Active_Ingredient=x["active_ingredient"], Strength=x["strength"])
                           for x in r["ingredients"])
        companies.extend(dict(**base, Company_Name=x["company_name"],
                              Country=x["country"], Company_Type=x["company_type"])
                         for x in r["companies"])
        quality.extend(dict(**base, Issue=x, Review_Status="PENDING") for x in r["quality_issues"])
    base = ["Product_Key", "Registration_Number", "Drug_Name"]
    tables = {
        "Drugs": pd.DataFrame(drugs, columns=base+["Applicant","Dosage_Form","Ingredient_Count","License_Holders","Manufacturers","Marketing_Status","License_Status","Registration_Type","Source_Page","Source_Row","Source_URL","Validation_Status"]),
        "Drug_Ingredients": pd.DataFrame(ingredients, columns=base+["Ingredient_Order","Active_Ingredient","Strength"]),
        "Drug_Companies": pd.DataFrame(companies, columns=base+["Company_Name","Country","Company_Type"]),
        "Data_Quality": pd.DataFrame(quality, columns=base+["Issue","Review_Status"]),
        "Errors": pd.read_sql_query("SELECT * FROM errors", conn),
        "Summary": pd.DataFrame([("Completed Records",len(records)),("Total Ingredient Rows",len(ingredients)),
                                  ("Total Company Rows",len(companies)),("Quality Issues",len(quality))],
                                 columns=["Metric","Value"])
    }
    # Excel strings from external HTML must not become executable formulas.
    with pd.ExcelWriter(prefix.with_suffix(".xlsx"), engine="xlsxwriter",
                        engine_kwargs={"options":{"strings_to_formulas":False,
                                                   "strings_to_urls":False}}) as writer:
        for sheet, frame in tables.items():
            frame.to_excel(writer, sheet_name=sheet, index=False)
    logging.info("Export: %s | registrations=%d", prefix, len(records))


def main():
    from playwright.sync_api import sync_playwright
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--target", type=int, default=50)
    ap.add_argument("--max-pages", type=int, default=150)
    ap.add_argument("--delay", type=float, default=5)
    ap.add_argument("--root", type=Path, default=Path("eda_rebuilt_project"))
    args = ap.parse_args()
    if args.target < 1 or args.max_pages < 1 or args.delay < 5:
        ap.error("Positive target/max-pages and delay >= 5 seconds required")
    root = args.root.resolve()
    output = root / "data" / "raw"
    debug = root / "logs" / "debug"
    for folder in (output, debug, root / "database"):
        folder.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(root/"logs"/f"{run_id}.log", encoding="utf-8")])
    conn = connect(root / "database" / "eda_rebuilt.db")
    page_no, row_no, drug = 1, 0, ""
    status = "ERROR_STOPPED"
    block = []
    try:
        if count(conn) >= args.target:
            status = "TARGET_ALREADY_REACHED"
            return
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False)
            page = browser.new_page()
            page.set_default_timeout(60000)

            def on_response(response):
                if "edaegypt.gov.eg/" in response.url and response.status in (403, 429):
                    block.append(response.status)
            page.on("response", on_response)

            def permitted():
                if block:
                    raise RuntimeError(f"Access restriction HTTP {block[-1]}: stop and check authorization")

            try:
                page.goto(URL, wait_until="domcontentloaded", timeout=60000)
                input("Select Human Pharmaceutical; leave filters blank; solve CAPTCHA manually; search; "
                      "verify page 1; then press ENTER: ")
                permitted()
                rows, _ = wait_stable(page, parse_results, results_fingerprint)
                while page_no <= args.max_pages:
                    permitted()
                    signature = results_fingerprint(rows)
                    logging.info("Page %d | products=%d | saved=%d", page_no, len(rows), count(conn))
                    for row_no, listing in enumerate(rows, 1):
                        drug = listing["drug_name"]
                        permitted()
                        if conn.execute("SELECT 1 FROM visited_slots WHERE page_no=? AND page_signature=? AND row_no=?",
                                        (page_no, signature, row_no)).fetchone():
                            continue
                        time.sleep(args.delay)
                        permitted()
                        page.locator("#" + listing["view_id"]).click()
                        record, body = wait_stable(page, lambda s: parse_details(s, listing),
                                                   lambda r: digest([r["registration_number"],r["ingredients"],r["companies"]]))
                        permitted()
                        # Save pediatric or other fields exactly as shown; no clinical interpretation.
                        record.update(details_url=page.url, run_id=run_id)
                        snapshot = output / "details_html"
                        snapshot.mkdir(exist_ok=True)
                        # Use hash for safe unique filenames; HTML can contain session state, keep private.
                        (snapshot / (record["product_key"] + ".html")).write_text(body, encoding="utf-8")
                        save(conn, record, page_no, signature, row_no)
                        logging.info("Saved %s | registration=%s | progress=%d/%d",
                                     drug, record["registration_number"], count(conn), args.target)
                        if count(conn) >= args.target:
                            status = "TARGET_REACHED"
                            return
                        time.sleep(args.delay)
                        permitted()
                        page.go_back(wait_until="domcontentloaded", timeout=60000)
                        rows_again, _ = wait_stable(page, parse_results, results_fingerprint)
                        permitted()
                        if results_fingerprint(rows_again) != signature:
                            raise RuntimeError("Original results page changed; stop instead of selecting wrong drug")
                    if page_no == args.max_pages:
                        status = "MAX_PAGES_REACHED"
                        return
                    row_no, drug = 0, ""
                    next_link = page.locator(
                        f"#{RESULTS_ID} a[href$=\"'Page${page_no+1}')\"]"
                    )
                    # Exact Page$N from existing rendered pagination links, including an ellipsis.
                    if next_link.count() != 1:
                        status = "NEXT_LINK_UNAVAILABLE"
                        return
                    time.sleep(args.delay)
                    permitted()
                    next_link.click()
                    changed, _ = wait_stable(page, parse_results, results_fingerprint, reject=signature)
                    permitted()
                    rows = changed
                    page_no += 1
            except Exception as exc:
                # Do not make another request after an access block.
                with conn:
                    conn.execute("INSERT INTO errors VALUES(?,?,?,?,?)",(now(),page_no,row_no,drug,str(exc)))
                logging.exception("Stopped safely")
                if not page.is_closed():
                    try:
                        (debug/f"{run_id}.html").write_text(page.content(),encoding="utf-8")
                        page.screenshot(path=str(debug/f"{run_id}.png"), full_page=True,timeout=10000)
                    except Exception:
                        logging.warning("Debug snapshot unavailable")
            finally:
                browser.close()
    except KeyboardInterrupt:
        status = "USER_STOPPED"
    finally:
        logging.info("Status=%s | saved=%d | last page=%d row=%d",status,count(conn),page_no,row_no)
        try:
            export(conn, output, run_id)
        finally:
            conn.close()


if __name__ == "__main__":
    main()
