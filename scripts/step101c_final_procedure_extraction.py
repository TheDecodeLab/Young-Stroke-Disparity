#!/usr/bin/env python3
"""Step101C: single checkpointed procedure pass for approved public codebook.

Restricted workstation only. Preserve the primary cohort and original CPT14
masks exactly. PCS is accepted only on the indexed IMP encounter within its
recorded dates, applying the encounter end as a discharge-date proxy. Keep
date-quality flags, not a claim of verified discharge or performed imaging.
No medication, encounter, diagnosis or patient source table rescan.
"""
from __future__ import annotations
import argparse
from collections import Counter
from contextlib import closing
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3

try:
    from scripts import step88_paired_demographic_rule_contrasts as s88
    from scripts import step92_demographic_restriction_decomposition as s92
    from scripts import step101b_verify_public_releases as s101
except ModuleNotFoundError:
    import step88_paired_demographic_rule_contrasts as s88
    import step92_demographic_restriction_decomposition as s92
    import step101b_verify_public_releases as s101

FOLDER=s88.PRIVATE_ROOT/"step101c_final_procedure_private"
DB="step101c_procedure_LOCAL_ONLY.sqlite"
REPORT="step101c_extraction_receipt_LOCAL_ONLY.json"
POLICY="STEP101C_APPROVED_CODEBOOK_INDEX_PCS_CPT_RECONCILIATION_V1"
INTERIM={
 "2020-08-01":"CMS archive: 12 new COVID-19 therapeutic procedure codes",
 "2021-01-01":"CMS transmittal R10654CP: COVID-19 related code additions",
 "2022-04-01":"CMS ICD-10 page: nine new COVID-19 therapeutic/vaccine procedure codes",
 "2023-04-01":"CMS R11746CP: 34 new procedure codes; updated annual order file checked",
 "2024-04-01":"CMS R12384CP: 41 new procedure codes; updated annual order file checked",
 "2025-04-01":"Both FY2025 catalog versions checked by Step101B",
 "evidence_scope":"Published change scope and Step101B annual membership/title check, not exhaustive line-by-line interim or quarterly CPT audit",
 "sources":["https://www.cms.gov/medicare/coding-billing/icd-10-codes",
 "https://www.cms.gov/medicare/coding-billing/icd-10-codes/icd-10-cm-icd-10-pcs-gem-archive",
 "https://www.cms.gov/Regulations-and-Guidance/Guidance/Transmittals/Transmittals/r11746cp",
 "https://www.cms.gov/training-education/medicare-learning-network/newsletter/2023-12-07-mlnc"],
}
SCHEMA="""
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY,v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS progress(stage TEXT PRIMARY KEY,seen INTEGER NOT NULL,done INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS cpt(patient TEXT NOT NULL,modality TEXT NOT NULL,mask INTEGER NOT NULL,
 PRIMARY KEY(patient,modality));
CREATE TABLE IF NOT EXISTS earliest(patient TEXT NOT NULL,role TEXT NOT NULL,rule INTEGER NOT NULL,
 day TEXT NOT NULL,PRIMARY KEY(patient,role,rule));
CREATE TABLE IF NOT EXISTS counters(name TEXT PRIMARY KEY,n INTEGER NOT NULL);
"""


def codebook():
    path=s101.OUTPUT
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing Step101B audit receipt")
    raw=path.read_bytes()
    r=json.loads(raw)
    if (r.get("stage")!="STEP101B_ANNUAL_RELEASE_AUDIT_PRIVATE" or
        r.get("annual_catalog_membership_and_title_check")!="PASS" or
        r.get("CPT_January_release_active_check")!="PASS" or
        r.get("original_CPT14")!=s101.s62.CPT):
        raise ValueError("Wrong Step101B audit")
    if set(r["PCS_catalog_receipts"])!={str(k) for k in s101.PCS_URLS} or set(r["CPT_PFS_receipts"])!={str(y) for y in range(2016,2025)}:
        raise ValueError("Incomplete public release receipt")
    expected={(x["system"],x["code"]):x for x in s101.periods()}
    rows=r["proposed_periods"]
    if len(rows)!=len(expected) or {(x["system"],x["code"]) for x in rows}!=set(expected):
        raise ValueError("Approved exact code set changed")
    for x in rows:
        old=expected[x["system"],x["code"]]
        if any(x.get(k)!=v for k,v in old.items()):
            raise ValueError("Approved code period or role changed")
        if x["system"]=="ICD-10-PCS" and not x.get("official_title"):
            raise ValueError("Missing official title")
    return {(x["system"],x["code"]):(x["role"],x["effective_from"].replace("-",""),
           x["effective_to"].replace("-","")) for x in rows},hashlib.sha256(raw).hexdigest()


def rule_bits(s68):
    return (s68.IMP,s68.IMP|s68.NONIMP_DAY0,s68.IMP|s68.ED,
            s68.IMP|s68.ED|s68.NONIMP_DAY0|s68.NONIMP_PRE2)


def subject_map(main,s68,primary):
    subjects={}
    for person,episodes in s68._subjects(main).items():
        for ep in episodes:
            if ep["cohort"]==primary:
                if person in subjects:
                    raise ValueError("Duplicate primary index")
                subjects[person]=ep
    # Match source endpoint flags to index key and dates. Unknown/derived end
    # remains eligible in proxy-date analysis but not the recorded-end subset.
    for person,encounter,start,end,flag in main.execute("""
      SELECT i.patient,e.encounter,e.start,e.end,e.end_derived
      FROM idx i LEFT JOIN evt e ON i.patient=e.patient AND i.encounter=e.encounter
      WHERE i.cohort=?""",(primary,)):
        ep=subjects[person]
        ep["recorded_end"]=(encounter==ep["imp"] and
            str(start).replace("-","")==ep["start"] and
            str(end).replace("-","")==ep["end"] and str(flag).strip().upper()=="F")
    return subjects


def collect(row,subjects,book,s62,s68,flags,dates,audit):
    system=(row.get("code_system") or "").strip().upper()
    code=(row.get("code") or "").strip()
    modality=s62.CPT.get(code) if system=="CPT" else None
    entry=book.get((system,code))
    if not modality and entry is None:
        return
    person=(row.get("patient_id") or "").strip()
    ep=subjects.get(person)
    if ep is None:
        return
    e=(row.get("encounter_id") or "").strip()
    day=s62.parsedate(row.get("date"))
    if not e or not day:
        audit["eligible_code_rows_missing_date_or_encounter"]+=1
        return
    mask=s68._flags(ep,e,day)
    def put(role,rule):
        k=(person,role,rule)
        dates[k]=min(dates.get(k,day),day)
    if modality:
        if mask:
            k=(person,modality)
            flags[k]=flags.get(k,0)|mask
        role="CPT_brain" if modality in ("CT_HEAD","MRI_BRAIN") else "CPT_vascular"
        for j,bits in enumerate(rule_bits(s68),1):
            if mask&bits:
                put(role,j)
        return
    role,lo,hi=entry
    if system=="ICD-10-PCS":
        if not mask&s68.IMP:
            if mask&rule_bits(s68)[3]:
                audit["PCS_candidate_rows_other_encounter_excluded"]+=1
            return
        if not lo<=ep["end"]<=hi:
            audit["PCS_rows_outside_approved_end_date_proxy_interval"]+=1
            return
        target="PCS_reperfusion" if role=="reperfusion_subgroup" else role
        # PCS is index-only; its presence carries into every nested rule.
        # Save an extra quality subset only for recorded, matching end dates.
        put(target,1)
        if ep.get("recorded_end",False):
            put(target+"_recorded_end",1)
        if not lo<=day<=hi:
            audit["PCS_accepted_rows_service_date_outside_end_date_interval"]+=1
    elif system=="CPT" and code=="61645":
        # Index and reciprocally linked ED only, never loose same-day linkage.
        if not mask&(s68.IMP|s68.ED):
            return
        if not lo<=day<=hi:
            audit["CPT_reperfusion_rows_outside_verified_service_period"]+=1
            return
        if mask&s68.IMP:
            put("CPT_reperfusion",1)
        if mask&(s68.IMP|s68.ED):
            put("CPT_reperfusion",3)


def store(db,flags,dates,audit):
    db.executemany("""INSERT INTO cpt VALUES(?,?,?)
        ON CONFLICT(patient,modality) DO UPDATE SET mask=(cpt.mask|excluded.mask)""",
        ((*k,v) for k,v in flags.items()))
    db.executemany("""INSERT INTO earliest VALUES(?,?,?,?)
        ON CONFLICT(patient,role,rule) DO UPDATE SET day=MIN(earliest.day,excluded.day)""",
        ((*k,v) for k,v in dates.items()))
    db.executemany("""INSERT INTO counters VALUES(?,?)
        ON CONFLICT(name) DO UPDATE SET n=n+excluded.n""",audit.items())


def scan(db,archive,member,prior,subjects,book,s62,s68,chunk):
    expected=int(prior["relevant_manifest_counts"]["procedure.csv"]["row_count"])
    seen,done=s62.progress(db,"procedure")
    if done:
        if seen!=expected:
            raise ValueError("Completed checkpoint count mismatch")
        return seen
    if seen>expected:
        raise ValueError("Checkpoint beyond source")
    with archive.open(member) as raw,io.TextIOWrapper(raw,encoding="utf-8-sig",newline="") as txt:
        reader=csv.reader(txt)
        header=next(reader,None)
        if header!=prior["files"]["procedure.csv"]["headers"] or len(set(header))!=len(header):
            raise ValueError("Procedure header changed")
        cols={k:header.index(k) for k in ("patient_id","encounter_id","code_system","code","date")}
        allowed=set(book)|{("CPT",c) for c in s62.CPT}
        for _ in range(seen):
            if next(reader,None) is None:
                raise ValueError("Source shorter than checkpoint")
        while True:
            flags={};dates={};audit=Counter();n=0
            for _ in range(chunk):
                row=next(reader,None)
                if row is None:
                    break
                if len(row)!=len(header):
                    raise ValueError("Malformed source row")
                n+=1
                k=(row[cols["code_system"]].strip().upper(),row[cols["code"]].strip())
                if k not in allowed:
                    continue
                if row[cols["patient_id"]].strip() not in subjects:
                    continue
                collect({f:row[i] for f,i in cols.items()},subjects,book,s62,s68,flags,dates,audit)
            if not n:
                break
            if seen+n>expected:
                raise ValueError("Source exceeds manifest")
            with db:
                store(db,flags,dates,audit)
                seen+=n
                db.execute("""INSERT INTO progress VALUES('procedure',?,0)
                    ON CONFLICT(stage) DO UPDATE SET seen=excluded.seen,done=0""",(seen,))
            if seen%10000000<chunk:
                print("Step101C procedure source rows processed:",seen,flush=True)
    if seen!=expected:
        raise ValueError("Procedure manifest count mismatch")
    with db:
        db.execute("UPDATE progress SET done=1 WHERE stage='procedure'")
    return seen


def reconcile(db,main,primary,s68):
    """Exact full-mask equivalence, not merely count agreement."""
    frozen={(p,m):int(b) for p,m,b in main.execute(
        "SELECT patient,modality,mask FROM capture.flags WHERE cohort=?",(primary,))}
    current={(p,m):int(b) for p,m,b in db.execute("SELECT patient,modality,mask FROM cpt")}
    if current!=frozen:
        raise ValueError("Original CPT patient-modality masks fail Step68 reconciliation")
    # Earliest CPT dates must exactly reproduce each rule's binary presence.
    dates={(p,r,j):day for p,r,j,day in db.execute("SELECT * FROM earliest")}
    combined={}
    for (p,m),b in current.items():
        role="CPT_brain" if m in ("CT_HEAD","MRI_BRAIN") else "CPT_vascular"
        combined[p,role]=combined.get((p,role),0)|b
    expected={(p,r,j) for (p,r),b in combined.items()
              for j,bits in enumerate(rule_bits(s68),1) if b&bits}
    actual={k for k in dates if k[1] in ("CPT_brain","CPT_vascular")}
    if actual!=expected:
        raise ValueError("Earliest-date flags fail original CPT rule reconciliation")
    return True


def self_test():
    from datetime import date
    from types import SimpleNamespace
    from scripts import step68_joint_imaging_window_scan as s68
    s62=s101.s62
    ep={"imp":"i","start":"20180930","end":"20181002","date":date(2018,9,30),
        "ed":None,"ed_f":False,"recorded_end":True}
    subjects={"p":ep}
    book={(r["system"],r["code"]):(r["role"],r["effective_from"].replace("-",""),
            r["effective_to"].replace("-","")) for r in s101.periods()}
    flags={};dates={};audit=Counter()
    row={"patient_id":"p","encounter_id":"i","date":"20180930","code_system":"CPT","code":"70450"}
    collect(row,subjects,book,s62,s68,flags,dates,audit)
    collect(dict(row,code_system="ICD-10-PCS",code="03CG3Z7"),subjects,book,s62,s68,flags,dates,audit)
    collect(dict(row,code_system="ICD-10-PCS",code="B020ZZZ",encounter_id="other"),subjects,book,s62,s68,flags,dates,audit)
    assert dates["p","CPT_brain",1]=="20180930"
    assert dates["p","PCS_reperfusion",1]=="20180930"
    assert dates["p","PCS_reperfusion_recorded_end",1]=="20180930"
    assert ("p","PCS_brain_core",1) not in dates
    assert audit["PCS_accepted_rows_service_date_outside_end_date_interval"]==1
    assert audit["PCS_candidate_rows_other_encounter_excluded"]==1
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(SCHEMA)
        store(db,flags,dates,audit)
        store(db,flags,{("p","CPT_brain",1):"20181001"},Counter())
        assert db.execute("SELECT day FROM earliest WHERE role='CPT_brain' AND rule=1").fetchone()[0]=="20180930"
    print("Step101C synthetic extraction, discharge-proxy boundary and deduplication: PASS")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--zip",type=Path)
    p.add_argument("--stage",choices=("preflight","scan"),default="preflight")
    p.add_argument("--acknowledge")
    p.add_argument("--chunk",type=int,default=100000)
    a=p.parse_args()
    if a.self_test:
        self_test()
        return
    s62,s63,s64,s68,s82=s88.dependencies()
    if a.acknowledge!=s62.ACK or a.zip is None or not 1<=a.chunk<=200000:
        p.error("Existing protocol acknowledgement, source ZIP and valid chunk required")
    book,digest=codebook()
    s92.load()
    paths=(s62.DB,s63.PRIVATE/s63.DATABASE,s68.PRIVATE/s68.DB)
    if any(q.is_symlink() or not q.is_file() for q in paths):
        raise ValueError("Frozen checkpoint absent or symlinked")
    d62,d63,d68=[q.resolve() for q in paths]
    if a.zip.is_symlink() or not a.zip.is_file():
        raise ValueError("Source absent or symlinked")
    archive,members,prior,fingerprint=s62.verified_zip(a.zip,s62.PREFLIGHT)
    with closing(archive),closing(sqlite3.connect(d63.as_uri()+"?mode=ro",uri=True)) as main:
        main.execute("ATTACH DATABASE ? AS baseline",(d62.as_uri()+"?mode=ro",))
        main.execute("ATTACH DATABASE ? AS capture",(d68.as_uri()+"?mode=ro",))
        main.execute("PRAGMA query_only=ON")
        s64.verify(main,d62,d63)
        frozen=json.loads(main.execute("SELECT v FROM capture.meta WHERE k='frozen'").fetchone()[0])
        if frozen.get("zip")!=fingerprint or frozen.get("s62")!=s68._snapshot(d62) or frozen.get("s63")!=s68._snapshot(d63):
            raise ValueError("Original source fingerprint mismatch")
        expected=int(prior["relevant_manifest_counts"]["procedure.csv"]["row_count"])
        if expected!=s82.EXPECTED_PROCEDURE_ROWS:
            raise ValueError("Unexpected procedure manifest count")
        subjects=subject_map(main,s68,s82.PRIMARY)
        ref=json.loads((s68.PRIVATE/s68.REPORT).read_text())
        if len(subjects)!=ref["patient_cohort_aggregates"]["COHORT|"+s82.PRIMARY]["n"]:
            raise ValueError("Primary population mismatch")
        if a.stage=="preflight":
            print("Step101C preflight: approved public scope, frozen source and cohort: PASS")
            print("No clinical source rows read. Procedure manifest rows:",expected)
            return
        if FOLDER.is_symlink():
            raise ValueError("Symlinked stage folder")
        folder=s62._private_dir(FOLDER)
        with s62.single_writer(folder):
            path=folder/DB
            if path.is_symlink():
                raise ValueError("Symlinked private checkpoint")
            old_umask=os.umask(0o077)
            try:
                db=sqlite3.connect(path)
            finally:
                os.umask(old_umask)
            with closing(db):
                os.chmod(path,0o600)
                db.execute("PRAGMA journal_mode=DELETE")
                db.execute("PRAGMA synchronous=FULL")
                db.executescript(SCHEMA)
                metadata={"policy":POLICY,"zip":fingerprint,"s62":s68._snapshot(d62),
                    "s63":s68._snapshot(d63),"s68":s68._snapshot(d68),
                    "codebook_audit_sha256":digest,"interim_review":INTERIM}
                stamp=json.dumps(metadata,sort_keys=True)
                old=db.execute("SELECT v FROM meta WHERE k='frozen'").fetchone()
                if old and old[0]!=stamp:
                    raise ValueError("Private checkpoint provenance changed")
                if not old:
                    with db:
                        db.execute("INSERT INTO meta VALUES('frozen',?)",(stamp,))
                seen=scan(db,archive,members["procedure.csv"],prior,subjects,book,s62,s68,a.chunk)
                reconcile(db,main,s82.PRIMARY,s68)
                with db:
                    db.execute("INSERT OR REPLACE INTO meta VALUES('reconciled','PASS')")
                if not (folder/REPORT).exists():
                    s88.save_private(folder/REPORT,{
                        "stage":POLICY,"procedure_source_rows_read":seen,
                        "primary_cohort_n":len(subjects),"CPT14_patient_modality_mask_reconciliation":"PASS",
                        "earliest_CPT_date_presence_reconciliation":"PASS",
                        "metadata":metadata,"audit_source_rows_NOT_patients":dict(db.execute("SELECT * FROM counters")),
                        "disclosure_status":"REVIEW_REQUIRED_LOCAL_ONLY",
                        "limitations":"Recorded codes only. PCS uses unvalidated index encounter end as discharge proxy; separate recorded-end subset retained. Day resolution cannot establish same-day order. No HCO linkage or performed imaging validation.",
                    })
                print("Step101C exact CPT14 mask and date-presence reconciliation: PASS")
                print("Private extraction receipt:",folder/REPORT)
                print("Keep the checkpoint and source-derived counts on approved workstation.")

if __name__=="__main__":
    main()
