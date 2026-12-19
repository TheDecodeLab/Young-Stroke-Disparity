#!/usr/bin/env python3
"""Step101A: independent public codebook review gate; NO clinical source scan.

Generate a review queue using ALL public CMS imaging titles in four relevant
families, not the set observed in TriNetX. Read only cached public catalog
files and their existing hash receipts. CPT 61645 is an endovascular
reperfusion-code candidate, not proof of mechanical thrombectomy.
Do not use the review queue as an extraction codebook.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re

try:
    from scripts import step74_cms_pcs_codebook_review as s74
    from scripts import step75_pcs_section_denominator_audit as s75
    from scripts import step88_paired_demographic_rule_contrasts as s88
except ModuleNotFoundError:
    import step74_cms_pcs_codebook_review as s74
    import step75_pcs_section_denominator_audit as s75
    import step88_paired_demographic_rule_contrasts as s88

PRIVATE = s88.PRIVATE_ROOT / "step101_codebook_review_private"
REVIEW = PRIVATE / "public_catalog_review_PENDING.csv"
FIELDS = ("system","code","public_title","catalog_years","proposed_class",
          "source","decision","approved_class","effective_from","effective_to",
          "effective_date_evidence","reviewer","review_date","rationale")
FAMILIES = {"B02":"brain","B03":"brain","B32":"vascular","B33":"vascular"}
CPT_SOURCE = "https://www.govinfo.gov/content/pkg/FR-2015-11-16/html/2015-28005.htm"
CMS_SOURCE = "https://www.cms.gov/medicare/coding-billing/icd-10-codes"
CPT_TITLE = "Intracranial arterial endovascular thrombectomy and/or thrombolysis (summary)"
PERMITTED = {"brain","vascular","endovascular_reperfusion"}


def catalog_rows(titles):
    """Group unchanged exact code/title combinations across public FY files."""
    grouped=defaultdict(list)
    for fy,catalog in sorted(titles.items()):
        for code,title in catalog.items():
            if code[:3] in FAMILIES and s75.VALID_PCS.fullmatch(code):
                grouped[(code,title)].append(fy)
    rows=[]
    for (code,title),years in sorted(grouped.items()):
        # This is an anatomical SCREEN, not a clinical decision. Include
        # every title in the families so the reviewer can identify omissions.
        candidate=s74.candidate(code,title)
        proposed=FAMILIES[code[:3]] if candidate else "review_non_target"
        rows.append(dict(system="ICD-10-PCS",code=code,public_title=title,
                         catalog_years=";".join(map(str,years)),
                         proposed_class=proposed,source=CMS_SOURCE))
    rows.append(dict(system="CPT",code="61645",public_title=CPT_TITLE,
                     catalog_years="2016;2017;2018;2019;2020;2021;2022;2023;2024",
                     proposed_class="endovascular_reperfusion",source=CPT_SOURCE))
    return rows


def pending(rows):
    return [{**r,**{f:"" for f in FIELDS if f not in r},"decision":"PENDING"}
            for r in rows]


def write_queue(path,rows):
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError("Symlinked review location")
    # No overwriting of review work.
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def key(r):
    return tuple(r[f] for f in FIELDS[:6])


def checked(rows,expected):
    """Validate review completeness and explicit effective dates.

    This checks format and catalog coverage, not the truth of reviewer
    assertions. For gaps/interim releases, duplicate a candidate row with
    separate nonoverlapping effective periods. Exclude/uncertain rows are
    never eligible. An effective date source must be independently checked.
    """
    expected_keys={key(r) for r in expected}
    if {key(r) for r in rows}!=expected_keys:
        raise ValueError("Review must cover exact public catalog queue")
    seen=defaultdict(list)
    dispositions=defaultdict(set)
    approved=[]
    for row in rows:
        k=key(row)
        decision=row["decision"].strip().upper()
        if decision not in ("INCLUDE","EXCLUDE","UNCERTAIN"):
            raise ValueError("Pending or invalid clinical decision")
        if not all(row[f].strip() for f in ("reviewer","review_date","rationale")):
            raise ValueError("Missing reviewer provenance")
        date.fromisoformat(row["review_date"])
        dispositions[k].add(decision)
        if decision!="INCLUDE":
            if any(row[f].strip() for f in ("approved_class","effective_from","effective_to")):
                raise ValueError("Nonincluded code has eligibility fields")
            continue
        label=row["approved_class"]
        required=(FAMILIES[row["code"][:3]] if row["system"]=="ICD-10-PCS"
                  else "endovascular_reperfusion")
        if label!=required or label not in PERMITTED:
            raise ValueError("Incompatible approved outcome class")
        if not row["effective_date_evidence"].strip():
            raise ValueError("Missing official effective-date evidence")
        start,end=map(date.fromisoformat,(row["effective_from"],row["effective_to"]))
        if start>end or start<date(2015,10,1) or end>date(2025,9,30):
            raise ValueError("Unsupported or reversed validity interval")
        if row["system"]=="CPT":
            if start<date(2016,1,1) or end>date(2024,12,31):
                raise ValueError("CPT interval outside study years")
            years=set(range(start.year,end.year+1))
        else:
            fy=lambda d:d.year+int(d.month>=10)
            years=set(range(fy(start),fy(end)+1))
        if not years<=set(map(int,row["catalog_years"].split(";"))):
            raise ValueError("Approved period extends outside cached catalog title years")
        group=(row["system"],row["code"])
        if any(start<=b and a<=end for a,b in seen[group]):
            raise ValueError("Overlapping approved periods")
        seen[group].append((start,end))
        approved.append({f:row[f] for f in FIELDS})
    if any(len(v)>1 for v in dispositions.values()):
        raise ValueError("Conflicting decisions for the same title/version candidate")
    if not approved:
        raise ValueError("No approved code periods")
    return approved


def self_test():
    titles={2016:{"B020ZZZ":"CT of Brain","B32A0ZZ":"CT of Arm"},
            2017:{"B020ZZZ":"CT of Brain"}}
    rows=pending(catalog_rows(titles))
    assert len(rows)==3 and rows[0]["catalog_years"]=="2016;2017"
    for r in rows:
        r.update(decision="EXCLUDE",reviewer="synthetic",review_date="2026-12-16",
                 rationale="fabricated test")
    rows[0].update(decision="INCLUDE",approved_class="brain",
                   effective_from="2015-10-01",effective_to="2017-09-30",
                   effective_date_evidence="fabricated test only")
    assert len(checked(rows,catalog_rows(titles)))==1
    for field,value in (("decision","PENDING"),("effective_to","2018-09-30"),
                        ("reviewer",""),("effective_date_evidence","")):
        bad=[dict(r) for r in rows]
        bad[0][field]=value
        try:
            checked(bad,catalog_rows(titles))
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid review passed")
    print("Step101A synthetic public queue and review gate: PASS")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--acknowledge")
    p.add_argument("--validate-review",type=Path,
                   help="Explicitly reviewed copy of the public-only CSV")
    a=p.parse_args()
    if a.self_test:
        self_test()
        return
    if a.acknowledge!=s88.ACK:
        p.error("Internal review acknowledgement required")
    # Reuse completed CMS cache receipts. No clinical DB/ZIP opened.
    titles,receipt=s75.load_cached()
    rows=catalog_rows(titles)
    if a.validate_review is None:
        write_queue(REVIEW,pending(rows))
        print("Step101A public-catalog review queue:",REVIEW)
        print("All decisions PENDING. No source scan authorized.")
        return
    path=a.validate_review
    if path.is_symlink() or not path.is_file():
        raise ValueError("Reviewed CSV missing or symlinked")
    raw=path.read_bytes()
    with path.open(encoding="utf-8-sig",newline="") as f:
        reader=csv.DictReader(f)
        if tuple(reader.fieldnames or ())!=FIELDS:
            raise ValueError("Review columns changed")
        reviewed=list(reader)
    approved=checked(reviewed,rows)
    out=PRIVATE/"reviewed_codebook_LOCAL_ONLY.json"
    s88.save_private(out,{
        "stage":"STEP101A_REVIEW_FORMAT_CHECKED_NOT_SCAN_AUTHORIZED",
        "review_sha256":hashlib.sha256(raw).hexdigest(),
        "public_catalog_metadata":receipt["official_catalog_fy_metadata"],
        "approved_periods":approved,
        "limitations":"Reviewer assertions not independently verified; no clinical source scan authorized. Require explicit investigator approval, source-date eligibility and extraction reconciliation.",
    })
    print("Step101A review format and catalog coverage: PASS")
    print("Review receipt:",out)
    print("Clinical approval and scan go/no-go remain investigator decisions.")

if __name__=="__main__":
    main()
