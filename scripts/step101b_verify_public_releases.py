#!/usr/bin/env python3
"""Step101B: verify investigator-approved scope against PUBLIC CMS releases.

No TriNetX archive, database, source-derived candidate list or clinical rows
are read. This is a technical coding audit, not clinician validation.
Annual order files include interim additions for some FYs; audit the
published interim change scope and retain the limitation in the receipt.
"""
from __future__ import annotations
import argparse
import csv
from datetime import date
import hashlib
import io
import json
import os
from pathlib import Path
import re
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen
import zipfile

try:
    from scripts import step74_cms_pcs_codebook_review as s74
    from scripts import step88_paired_demographic_rule_contrasts as s88
    from scripts import step62_checkpointed_cohort as s62
except ModuleNotFoundError:
    import step74_cms_pcs_codebook_review as s74
    import step88_paired_demographic_rule_contrasts as s88
    import step62_checkpointed_cohort as s62

PRIVATE=s88.PRIVATE_ROOT/"step101_codebook_review_private"
CACHE=PRIVATE/"public_release_cache"
OUTPUT=PRIVATE/"step101b_public_release_audit_LOCAL_ONLY.json"
CMS="https://www.cms.gov"
PFS=CMS+"/medicare/payment/fee-schedules/physician/pfs-relative-value-files"
RULE="https://www.govinfo.gov/content/pkg/FR-2015-11-16/html/2015-28005.htm"
APPROVAL="I_CONFIRM_INVESTIGATOR_APPROVED_STEP101_SCOPE"
PCS_URLS={
 2016:CMS+"/medicare/coding/icd10/downloads/2016-pcs-long-abbrev-titles.zip",
 2017:CMS+"/medicare/coding/icd10/downloads/2017-pcs-long-abbrev-titles.zip",
 2018:CMS+"/medicare/coding/icd10/downloads/2018-icd-10-pcs-order-file.zip",
 2019:CMS+"/medicare/coding/icd10/downloads/2019-icd-10-pcs-order-file.zip",
 2020:CMS+"/medicare/coding/icd10/downloads/2020-icd-10-pcs-order.zip",
 2021:CMS+"/files/zip/2021-icd-10-pcs-order-file-long-and-abbreviated-titles-updated-december-1-2020.zip",
 2022:CMS+"/files/zip/2022-icd-10-pcs-order-file-long-and-abbreviated-titles-updated-december-1-2021.zip",
 2023:CMS+"/files/zip/2023-icd-10-pcs-order-file-long-and-abbreviated-titles-updated-01/11/2023.zip",
 2024:CMS+"/files/zip/2024-icd-10-pcs-order-file-long-and-abbreviated-titles-updated-12/19/2023.zip",
 2025:CMS+"/files/zip/2025-icd-10-pcs-order-file-long-and-abbreviated-titles.zip",
 "2025_april":CMS+"/files/zip/2025-icd-10-pcs-order-file-long-and-abbreviated-titles-april.zip",
}
# Explicit approved roles, not a prefix search of clinical source rows.
CT=("00Z","0ZZ","10Z","1ZZ","Y0Z","YZZ","ZZZ")
MR=("Y0Z","YZZ","ZZZ")
TARGETS=("5","8","G","R")
PCS={}
for prefix,suffixes,role in (
    ("B020",CT,"PCS_brain_core"),("B030",MR,"PCS_brain_core"),
    ("BW28",CT,"PCS_head_region_sensitivity"),
    ("BW38",MR,"PCS_head_region_sensitivity"),
):
    PCS.update({prefix+s:role for s in suffixes})
for target in TARGETS:
    PCS.update({"B32"+target+s:"PCS_arterial_sensitivity" for s in ("0ZZ","1ZZ","YZZ")})
    PCS.update({"B33"+target+s:"PCS_arterial_sensitivity" for s in MR})
PCS.update({c:"reperfusion_subgroup" for c in ("03CG3ZZ","03CG3Z6","03CG3Z7")})
FY_EXPECTED={c:set(range(2016,2026)) for c in PCS}
FY_EXPECTED["03CG3Z6"]=set(range(2017,2020))
FY_EXPECTED["03CG3Z7"]=set(range(2019,2026))


def fetch(url,limit=60000000):
    u=urlparse(url)
    if u.scheme!="https" or u.hostname!="www.cms.gov" or u.username or u.password:
        raise ValueError("Only official CMS HTTPS allowed")
    with urlopen(Request(url,headers={"User-Agent":"YoungStrokePublicCodingAudit/1.0"}),timeout=120) as r:
        if urlparse(r.geturl()).hostname!="www.cms.gov":
            raise ValueError("CMS download redirected off host")
        raw=r.read(limit+1)
    if len(raw)>limit:
        raise ValueError("Public file exceeds size cap")
    return raw


def cached_zip(url,name):
    if not s74.valid_cms(url):
        raise ValueError("Invalid official CMS ZIP URL")
    CACHE.mkdir(mode=0o700,parents=True,exist_ok=True)
    if CACHE.is_symlink():
        raise ValueError("Symlinked cache")
    p=CACHE/(name+".zip")
    receipt=CACHE/(name+".json")
    if p.is_symlink() or receipt.is_symlink():
        raise ValueError("Symlinked cache entry")
    if p.exists() or receipt.exists():
        if not p.is_file() or not receipt.is_file():
            raise ValueError("Incomplete cache receipt")
        raw=p.read_bytes()
        record=json.loads(receipt.read_text())
        if record!={"url":url,"sha256":hashlib.sha256(raw).hexdigest()}:
            raise ValueError("Cached public file provenance mismatch")
    else:
        raw=fetch(url)
        if not zipfile.is_zipfile(io.BytesIO(raw)):
            raise ValueError("CMS file not a ZIP")
        record={"url":url,"sha256":hashlib.sha256(raw).hexdigest()}
        for q,data in ((p,raw),(receipt,json.dumps(record).encode())):
            fd=os.open(q,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,"wb") as f:
                f.write(data)
    return raw,record


def normalize(title):
    return " ".join(title.casefold().split())


def parse_order(raw):
    """CMS order file: code cols 7-13, valid flag col 15, long title col 78+."""
    candidates=[]
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for member in z.infolist():
            name=member.filename.lower()
            if member.is_dir() or not name.endswith(".txt") or member.file_size>60000000:
                continue
            if "order" not in name and "title" not in name:
                continue
            titles={}
            for line in z.read(member).decode("latin-1").splitlines():
                if len(line)<78 or not line[:5].isdigit() or line[14]!="1":
                    continue
                code=line[6:13]
                if not re.fullmatch(r"[0-9A-HJ-NP-Z]{7}",code):
                    continue
                title=line[77:].strip()
                if not title:
                    raise ValueError("Empty long title")
                if code in titles:
                    raise ValueError("Duplicate valid code in CMS order file")
                titles[code]=title
            if len(titles)>40000:
                candidates.append((member.filename,titles))
    if len(candidates)!=1:
        raise ValueError("Expected one full valid-code CMS order file")
    return candidates[0]


def checked_titles(titles,fy):
    expected={c for c in PCS if fy in FY_EXPECTED[c]}
    actual=set(PCS)&set(titles)
    if actual!=expected:
        raise ValueError(f"FY{fy} membership mismatch: missing={sorted(expected-actual)}, unexpected={sorted(actual-expected)}")
    for c in actual:
        t=normalize(titles[c])
        if c.startswith(("B020","BW28")) and ("computerized tomography" not in t or ("brain" if c.startswith("B020") else "head") not in t):
            raise ValueError("Unexpected brain/head CT title: "+c)
        if c.startswith(("B030","BW38")) and ("magnetic resonance imaging" not in t or ("brain" if c.startswith("B030") else "head") not in t):
            raise ValueError("Unexpected brain/head MRI title: "+c)
        if c.startswith(("B32","B33")):
            anatomy={"5":"common carotid","8":"internal carotid","G":"vertebral","R":"intracranial"}[c[3]]
            method="computerized tomography" if c.startswith("B32") else "magnetic resonance imaging"
            if anatomy not in t or method not in t or "optical coherence" in t or (c.startswith("B32") and "contrast" not in t):
                raise ValueError("Unexpected arterial imaging title: "+c)
        if c.startswith("03CG") and not all(w in t for w in ("extirpation","intracranial artery","percutaneous")):
            raise ValueError("Unexpected reperfusion title: "+c)
        if c=="03CG3Z6" and "bifurcation" not in t:
            raise ValueError("Missing bifurcation qualifier")
        if c=="03CG3Z7" and "stent retriever" not in t:
            raise ValueError("Missing stent-retriever qualifier")
    return {c:titles[c] for c in sorted(actual)}


def links(url):
    p=s74.Anchors()
    p.feed(fetch(url,limit=6000000).decode("utf-8",errors="replace"))
    return [(urljoin(url,h)," ".join(t.split())) for h,t in p.items]


def pfs_urls():
    index=links(PFS)
    out={}
    for year in range(2016,2025):
        tag=f"RVU{year%100:02d}A"
        pages={u for u,t in index if t.upper()==tag}
        if len(pages)!=1:
            raise ValueError("Missing or ambiguous CMS PFS release "+tag)
        page=next(iter(pages))
        downloads={u for u,t in links(page) if t.upper().startswith(tag) and s74.valid_cms(u)}
        if len(downloads)!=1:
            raise ValueError("Missing or ambiguous CMS PFS ZIP "+tag)
        out[year]=next(iter(downloads))
    return out


def cpt_active(raw):
    # Physician RVU CSVs: find exact code, blank modifier and status A.
    # Accept explicit header mapping, or documented first 4 columns
    # (HCPCS, modifier, description, status) if header is multirow.
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        matches=[]
        for m in z.infolist():
            name=m.filename.lower()
            if not name.endswith(".csv") or "pprrvu" not in name or m.file_size>60000000:
                continue
            rows=csv.reader(io.StringIO(z.read(m).decode("latin-1")))
            for row in rows:
                if len(row)>=4 and row[0].strip()=="61645" and not row[1].strip():
                    matches.append((m.filename,row[3].strip().upper()))
        if len(matches)!=1 or matches[0][1]!="A":
            raise ValueError("Cannot establish CPT 61645 active status in CMS PFS CSV")
        return matches[0][0]


def periods():
    rows=[]
    for code,role in sorted(PCS.items()):
        years=sorted(FY_EXPECTED[code])
        rows.append({"system":"ICD-10-PCS","code":code,"role":role,
                     "effective_from":f"{years[0]-1}-10-01",
                     "effective_to":f"{years[-1]}-09-30",
                     "date_basis":"indexed encounter end date as unvalidated discharge-date proxy"})
    rows.append({"system":"CPT","code":"61645","role":"reperfusion_subgroup",
                 "effective_from":"2016-01-01","effective_to":"2024-12-31",
                 "date_basis":"procedure service date"})
    return rows


def self_test():
    from collections import Counter
    assert Counter(PCS.values())=={"PCS_brain_core":10,"PCS_head_region_sensitivity":10,
                                  "PCS_arterial_sensitivity":24,"reperfusion_subgroup":3}
    p={r["code"]:r for r in periods()}
    assert p["03CG3Z6"]["effective_to"]=="2019-09-30"
    assert p["03CG3Z7"]["effective_from"]=="2018-10-01"
    assert len(p)==48 and len(s62.CPT)==14
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w") as z:
        z.writestr("PPRRVUtest.csv","HCPCS,MOD,DESCRIPTION,STATUS\n61645,,test,A\n61645,26,test,N\n")
    assert cpt_active(buf.getvalue())=="PPRRVUtest.csv"
    print("Step101B synthetic code-set and date-window tests: PASS")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--acknowledge")
    a=p.parse_args()
    if a.self_test:
        self_test()
        return
    if a.acknowledge!=APPROVAL:
        p.error("Explicit investigator scope acknowledgement required")
    if OUTPUT.exists() or OUTPUT.is_symlink():
        p.error("Audit receipt already exists")
    receipts={}
    official={}
    for release,url in PCS_URLS.items():
        raw,receipt=cached_zip(url,"PCS_"+str(release))
        member,titles=parse_order(raw)
        fy=int(str(release)[:4])
        selected=checked_titles(titles,fy)
        for code,t in selected.items():
            if code in official and normalize(official[code])!=normalize(t):
                raise ValueError("Official title changed between releases: "+code)
            official[code]=t
        receipts[str(release)]={**receipt,"member":member,
                                "valid_catalog_codes":len(titles),"approved_codes_present":len(selected)}
        print("PCS release",release,"exact membership and titles: PASS",flush=True)
    cpt_receipts={}
    for year,url in pfs_urls().items():
        raw,receipt=cached_zip(url,f"RVU{year%100:02d}A")
        member=cpt_active(raw)
        cpt_receipts[str(year)]={**receipt,"member":member,"61645_status":"A"}
        print("CPT",year,"January PFS active: PASS",flush=True)
    rows=periods()
    for r in rows:
        if r["system"]=="ICD-10-PCS":
            r["official_title"]=official[r["code"]]
    # CMS updated combined files do not by themselves prove every pre/post
    # interim release. Separate explicit evidence is retained and the
    # receipt does NOT authorize extraction automatically.
    s88.save_private(OUTPUT,{
      "stage":"STEP101B_ANNUAL_RELEASE_AUDIT_PRIVATE",
      "scope_approval":"Investigator approved analytical scope; AI-assisted technical review, no clinician adjudication",
      "annual_catalog_membership_and_title_check":"PASS",
      "CPT_January_release_active_check":"PASS",
      "interim_release_status":"REQUIRES_FINAL_CHANGE_SCOPE_REVIEW",
      "interim_notes":{
        "2020-08-01":"CMS announced 12 new COVID-19 treatment codes.",
        "2021-01-01":"CMS announced 21 new COVID-19 treatment codes.",
        "2022-04-01":"CMS announced nine new COVID-19 procedure codes.",
        "2023-04-01":"CMS announced 34 new PCS codes; combined updated order file checked.",
        "2024-04-01":"CMS announced 41 new PCS codes; combined updated order file checked.",
        "2025-04-01":"Separate October and April order files checked.",
        "source_pages":list(s74.CMS_PAGES),
      },
      "CPT_61645_definition_source":RULE,
      "PCS_catalog_receipts":receipts,"CPT_PFS_receipts":cpt_receipts,
      "proposed_periods":rows,"original_CPT14":s62.CPT,
      "limitations":"Annual PFS January status is not an exhaustive quarterly CPT audit. Combined updated PCS catalogs do not alone certify all interim effective dates. Encounter end is not independently validated discharge date. No extraction authorized.",
    })
    print("Step101B annual public catalog and January PFS audit: PASS")
    print("Receipt:",OUTPUT)
    print("Final interim change-scope review pending. No clinical source scan.")

if __name__=="__main__":
    main()
