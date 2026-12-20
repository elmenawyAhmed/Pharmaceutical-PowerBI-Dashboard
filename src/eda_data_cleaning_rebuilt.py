"""Rebuild the original V2 master using the production export.
Default: preserve all pharmaceutical business values. Optional reviewed mapping
is an extension, not a transformation proven to have been used in December 2026.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path

import pandas as pd


WIDE = ["Drug_Name"] + [f"{c}_{n}" for n in range(1, 6)
                        for c in ("Active_Ingredient", "Strength")] + ["Owner_Company", "Manufacturer"]
KEY = "Registration_Number"
AUDIT_COLUMNS = ["Registration_Number", "Ingredient_Order", "Field", "Old_Value",
                 "New_Value", "Rule", "Evidence", "Reviewer", "Timestamp"]


def load(source):
    return pd.read_excel(source, sheet_name=["Drugs", "Drug_Ingredients", "Drug_Companies",
                                            "Data_Quality"], dtype=str, keep_default_na=False)


def event(reg, pos, field, old, new, rule, evidence="", reviewer=""):
    return dict(zip(AUDIT_COLUMNS, [reg, pos, field, old, new, rule, evidence,
                                    reviewer, datetime.now().astimezone().isoformat()]))


def validate(drugs, ingredients, companies, quality):
    if drugs[KEY].eq("").any() or drugs[KEY].duplicated().any():
        raise ValueError("Blank/duplicate registration numbers in Drugs")
    if drugs.Product_Key.eq("").any():
        raise ValueError("Blank Product_Key")
    # Verified collisions in legacy Product_Key; use Registration_Number as the unique key.
    keymap = drugs.set_index(KEY).Product_Key
    for name, detail in [("Drug_Ingredients", ingredients), ("Drug_Companies", companies),
                         ("Data_Quality", quality)]:
        if detail[KEY].eq("").any() or not detail[KEY].isin(drugs[KEY]).all():
            raise ValueError(f"Orphan registration in {name}")
        if not detail[KEY].map(keymap).eq(detail.Product_Key).all():
            raise ValueError(f"Registration/Product_Key conflicts in {name}")
    order = pd.to_numeric(ingredients.Ingredient_Order, errors="raise")
    if not ((order > 0) & (order % 1 == 0)).all():
        raise ValueError("Ingredient position must be a positive integer")
    if ingredients.assign(_position=order).duplicated([KEY, "_position"]).any():
        raise ValueError("Duplicate ingredient position in a registration")
    expected = drugs.set_index(KEY).Ingredient_Count.astype(int)
    observed = ingredients.groupby(KEY).size().reindex(expected.index, fill_value=0)
    if not expected.eq(observed).all():
        raise ValueError("Ingredient count mismatch; inspect raw export")


def apply_approved_map(ingredients, path, audit):
    """Optional extension. Exactly matched reviewed entries only; no fuzzy merge."""
    if path is None:
        return ingredients.copy()
    mapping = pd.read_csv(path, dtype=str, keep_default_na=False)
    required = ["Raw_Name", "Canonical_Name", "Status", "Evidence", "Reviewer"]
    if not all(c in mapping for c in required):
        raise ValueError("Missing approved-map columns: " + str(required))
    approved = mapping[mapping.Status.str.strip().str.casefold().eq("approved")].copy()
    if approved[required].apply(lambda s: s.str.strip().eq("")).any().any():
        raise ValueError("Approved mapping requires raw name, canonical name, evidence and reviewer")
    if approved.Raw_Name.duplicated().any():
        raise ValueError("Same raw name approved multiple times; resolve manually")
    lookup = approved.set_index("Raw_Name").to_dict("index")
    result = ingredients.copy()
    for idx, row in result.iterrows():
        old = row.Active_Ingredient
        rule = lookup.get(old)
        if rule is not None and old != rule["Canonical_Name"]:
            new = rule["Canonical_Name"]
            audit.append(event(row[KEY], row.Ingredient_Order, "Active_Ingredient",
                               old, new, "APPROVED_ALIAS_V1", rule["Evidence"], rule["Reviewer"]))
            result.at[idx, "Active_Ingredient"] = new
    return result


def build_master(source, mapping=None):
    frames = load(source)
    drugs, original, companies, quality = [frames[s] for s in
        ["Drugs", "Drug_Ingredients", "Drug_Companies", "Data_Quality"]]
    validate(drugs, original, companies, quality)
    audit = []
    for _, row in drugs[drugs.Product_Key.duplicated(keep=False)].iterrows():
        audit.append(event(row[KEY], "", "Product_Key", row.Product_Key,
                           row.Product_Key, "LEGACY_KEY_COLLISION_RETAINED",
                           "Use Registration_Number as key; original hash preserved"))
    ingredients = apply_approved_map(original, mapping, audit)
    groups = {reg: g.assign(_order=g.Ingredient_Order.astype(int)).sort_values("_order", kind="stable")
              for reg, g in ingredients.groupby(KEY, sort=False)}
    records = []
    for _, drug in drugs.iterrows():
        reg = drug[KEY]
        group = groups.get(reg)
        pairs = [] if group is None else list(zip(group.Active_Ingredient, group.Strength))
        r = dict(Drug_Name=drug.Drug_Name)
        for n in range(1, 6):
            name, strength = pairs[n-1] if n <= len(pairs) else ("", "")
            r[f"Active_Ingredient_{n}"] = name
            r[f"Strength_{n}"] = strength
        r.update(Owner_Company=drug.License_Holders,
                 Manufacturer=drug.Manufacturers,
                 Registration_Number=reg,
                 Ingredient_Count=len(pairs),
                 All_Ingredient_Names=" | ".join(str(name) for name, _ in pairs))
        if len(pairs) > 5:
            audit.append(event(reg, "", "Drug_Master", "Excluded by legacy preview",
                               "Included; full composition in All_Ingredients",
                               "PRESERVE_OVERFLOW_V1", "Drugs and Drug_Ingredients"))
        records.append(r)
    master = pd.DataFrame(records, columns=WIDE+[KEY,"Ingredient_Count","All_Ingredient_Names"])
    if len(master) != len(drugs) or len(ingredients) != len(original):
        raise ValueError("Row reconciliation failed")
    if set(master[KEY]) != set(drugs[KEY]):
        raise ValueError("Registration reconciliation failed")
    return master, ingredients, quality.copy(), drugs, companies, audit


def find_drugs(master, ingredients, term):
    term = term.strip()
    if not term:
        return master.iloc[:0]
    matching = ingredients.loc[ingredients.Active_Ingredient.str.contains(
        term, case=False, regex=False, na=False), KEY]
    return master[master[KEY].isin(set(matching))]


def compare_original_v2(master, reference):
    expected = pd.read_excel(reference, sheet_name="Drug_Master", dtype=str, keep_default_na=False)
    expected = expected.set_index(KEY)
    got = master.set_index(KEY)
    if set(expected.index) != set(got.index):
        raise ValueError("V2 registration mismatch")
    expected = expected.loc[got.index, WIDE]
    got = got[WIDE]
    mismatches = (expected != got).sum().sum()
    return int(mismatches), len(got)*len(WIDE)


def export(master, ingredients, quality, output):
    # Python code for the user's local machine, not an edit of the original.
    # xlsxwriter prevents source fields being accidentally interpreted as formulas.
    with pd.ExcelWriter(output, engine="xlsxwriter", engine_kwargs={"options":
         {"strings_to_formulas":False,"strings_to_urls":False}}) as writer:
        book = writer.book
        search = book.add_worksheet("Search")
        writer.sheets["Search"] = search
        master.to_excel(writer,sheet_name="Drug_Master",index=False)
        ingredients.to_excel(writer,sheet_name="All_Ingredients",index=False)
        quality.to_excel(writer,sheet_name="Data_Quality",index=False)
        dm = writer.sheets["Drug_Master"]
        n = len(master)
        end = n+1
        title = book.add_format({"bold":True,"font_size":16,"font_color":"#173B50"})
        header = book.add_format({"bold":True,"bg_color":"#173B50","font_color":"#FFFFFF","text_wrap":True})
        input_fmt = book.add_format({"bg_color":"#FFF0BC","border":1})
        search.hide_gridlines(2)
        search.write("A1","PHARMACEUTICAL INGREDIENT SEARCH",title)
        search.write("A3","Search ingredient")
        search.write("B3","",input_fmt)
        search.write("G3","Matches")
        search.write_formula("H3",f"=SUM(Drug_Master!Q{end})",None,0)
        search.write_row(8,0,WIDE,header)
        search.set_row(8,30)
        search.set_column("A:A",34)
        search.set_column("B:K",20)
        search.set_column("L:M",40)
        search.set_column("N:N",14,None,{"hidden":True})
        dm.write(0,16,"Running match count",header)
        dm.write(0,17,"Match rank",header)
        # Helper P: full composition. Q: cumulative count. R: rank.
        # SEARCH is case insensitive; escaped *, ? and ~ are literal.
        token = 'SUBSTITUTE(SUBSTITUTE(SUBSTITUTE(TRIM(Search!$B$3),"~","~~"),"*","~*"),"?","~?")'
        for r in range(2,end+1):
            hit = f'IF(TRIM(Search!$B$3)="",0,--(IFERROR(SEARCH({token},P{r}),0)>0))'
            dm.write_formula(r-1,16,("=" if r==2 else f"=Q{r-1}+")+hit,None,0)
            rank = f'=IF(Q{r}>0,Q{r},"")' if r==2 else f'=IF(Q{r}>Q{r-1},Q{r},"")'
            dm.write_formula(r-1,17,rank,None,"")
        for r in range(10,n+10):
            search.write_formula(r-1,13,
                f'=IF(ROW()-9>$H$3,"",IFERROR(MATCH(ROW()-9,Drug_Master!$R$2:$R${end},0),""))',None,"")
            for c in range(13):
                col = chr(65+c)
                ref=f"INDEX(Drug_Master!{col}$2:{col}${end},$N{r})"
                search.write_formula(r-1,c,f'=IF($N{r}="","",IF({ref}="","",{ref}))',None,"")
        dm.autofilter(0,0,n,15)
        dm.set_column("A:A",38)
        dm.set_column("B:K",20)
        dm.set_column("L:M",40)
        dm.set_column("N:O",18)
        dm.set_column("P:R",25,None,{"hidden":True})
        for name in ["All_Ingredients","Data_Quality"]:
            ws=writer.sheets[name]
            ws.set_column("A:A",20)
            ws.set_column("B:F",24)
            ws.hide()
        # No freeze panes in either visible sheet, matching user preference.
        search.activate()
        book.set_calc_mode("auto")


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source",type=Path)
    ap.add_argument("--output",type=Path,default=Path("Pharmaceutical_Master_Rebuilt.xlsx"))
    ap.add_argument("--approved-map",type=Path)
    ap.add_argument("--compare-v2",type=Path)
    ap.add_argument("--verify-only",action="store_true",help="Check data without writing an Excel workbook")
    args=ap.parse_args()
    if args.output.resolve()==args.source.resolve() or (args.compare_v2 and args.output.resolve()==args.compare_v2.resolve()):
        ap.error("Never overwrite original source or reference file")
    master, ingredients, quality, drugs, companies, audit=build_master(args.source,args.approved_map)
    stats=dict(products=len(master),unique_registrations=master[KEY].nunique(),
               ingredient_rows=len(ingredients),company_rows=len(companies),
               quality_observations=len(quality),legacy_distinct_product_keys=drugs.Product_Key.nunique(),
               legacy_key_collision_rows=int(drugs.Product_Key.duplicated(keep=False).sum()),
               legacy_key_collision_groups=drugs.loc[drugs.Product_Key.duplicated(keep=False),"Product_Key"].nunique(),overflow=int((master.Ingredient_Count>5).sum()),
               single=int((master.Ingredient_Count==1).sum()),multi=int((master.Ingredient_Count>1).sum()),
               max_ingredients=int(master.Ingredient_Count.max()),
               missing_manufacturers=int(drugs.Manufacturers.eq("").sum()),
               missing_license_holders=int(drugs.License_Holders.eq("").sum()),
               search_apixaban=len(find_drugs(master,ingredients,"APIXABAN")),
               search_paracetamol=len(find_drugs(master,ingredients,"Paracetamol")),
               source_sha256=hashlib.sha256(args.source.read_bytes()).hexdigest(),
               quality_breakdown=quality.Issue.value_counts().to_dict())
    if args.compare_v2:
        mismatches, cells=compare_original_v2(master,args.compare_v2)
        stats.update(v2_business_value_mismatches=mismatches,v2_business_cells_compared=cells)
        if mismatches:
            raise ValueError(f"V2 business value mismatches: {mismatches}; intentional approved mapping may cause this")
    print(json.dumps(stats,ensure_ascii=False,indent=2))
    if not args.verify_only:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        export(master,ingredients,quality,args.output)
        pd.DataFrame(audit,columns=AUDIT_COLUMNS).to_csv(args.output.with_suffix(".cleaning_log.csv"),
                                                           index=False,encoding="utf-8-sig")
        args.output.with_suffix(".validation.json").write_text(json.dumps(stats,ensure_ascii=False,indent=2),
                                                               encoding="utf-8")
        print("Saved:",args.output)


if __name__=="__main__":
    main()
