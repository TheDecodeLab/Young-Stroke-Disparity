#!/usr/bin/env python3
"""Local-only source attribution for patients newly captured by Rule 2.

One checkpointed procedure pass and one checkpointed encounter pass.
The existing cohort and CPT14 definition do not change. Retains only the
matching patient/encounter keys for Rule 2 gains in a private SQLite file.
Source encounter types are descriptive labels, not validated care settings.
Do not transmit the database or source files. Review aggregate disclosure.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
import csv
import io
import json
import os
from pathlib import Path
import sqlite3

try:
    from scripts import step88_paired_demographic_rule_contrasts as s88
    from scripts import step92_demographic_restriction_decomposition as s92
except ModuleNotFoundError:
    import step88_paired_demographic_rule_contrasts as s88
    import step92_demographic_restriction_decomposition as s92

FOLDER = s88.PRIVATE_ROOT / "step94_same_day_attribution_private"
DB = "same_day_attribution_LOCAL_ONLY.sqlite"
REPORT = "same_day_attribution_LOCAL_ONLY.json"
POLICY = "STEP94_RULE2_GAIN_EXACT_CPT14_ENCOUNTER_KEY_V1"
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY,v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS progress(stage TEXT PRIMARY KEY,n INTEGER NOT NULL,done INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS target(patient TEXT PRIMARY KEY,idx TEXT NOT NULL,day TEXT NOT NULL,P INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS code_key(patient TEXT NOT NULL,encounter TEXT NOT NULL,PRIMARY KEY(patient,encounter));
CREATE TABLE IF NOT EXISTS evidence(patient TEXT NOT NULL,encounter TEXT NOT NULL,kind TEXT NOT NULL,span TEXT NOT NULL,PRIMARY KEY(patient,encounter,kind,span));
"""


def targets(db, primary, s68):
    rows = db.execute("""
      SELECT i.patient,i.encounter,i.start,i.principal,f.mask
      FROM idx i JOIN capture.flags f ON f.cohort=i.cohort AND f.patient=i.patient
      WHERE i.cohort=? ORDER BY i.patient
    """,(primary,))
    result={}
    previous=None
    mask=0
    info=None
    for patient,idx,day,P,m in rows:
        if patient != previous:
            if previous is not None and mask & s68.NONIMP_DAY0 and not mask & s68.IMP:
                result[previous]=info
            previous=patient
            info=(idx,day,int(P))
            mask=0
        mask |= int(m)
    if previous is not None and mask & s68.NONIMP_DAY0 and not mask & s68.IMP:
        result[previous]=info
    return result


def procedure_key(row, target, s62):
    patient=(row["patient_id"] or "").strip()
    info=target.get(patient)
    if info is None or (row["code_system"] or "").strip().upper()!="CPT":
        return None
    if (row["code"] or "").strip() not in s62.CPT:
        return None
    encounter=(row["encounter_id"] or "").strip()
    day=s62.parsedate(row["date"])
    if not encounter or encounter==info[0] or day!=info[1]:
        return None
    return patient,encounter


def encounter_evidence(row, target, wanted, s62):
    patient=(row["patient_id"] or "").strip()
    encounter=(row["encounter_id"] or "").strip()
    if patient not in target or encounter not in wanted.get(patient,()):
        return None
    kind=(row["type"] or "").strip().upper()
    # Preserve source code rather than infer clinical role. Bound malformed values.
    if not kind or len(kind)>40 or not kind.isascii() or not all(c.isalnum() or c in "_-" for c in kind):
        kind="UNCLASSIFIED_SOURCE_TYPE"
    start=s62.parsedate(row["start_date"])
    end=s62.parsedate(row["end_date"])
    day=target[patient][1]
    span=("invalid_span" if not start or not end or end<start else
          "contains_code_date" if start<=day<=end else "outside_code_date")
    return patient,encounter,kind,span


def scan(db, archive, member, prior, stage, handler, insert, chunk):
    name=stage+".csv"
    expected=int(prior["relevant_manifest_counts"][name]["row_count"])
    old=db.execute("SELECT n,done FROM progress WHERE stage=?",(stage,)).fetchone()
    seen,done=old or (0,0)
    if seen>expected or (done and seen!=expected):
        raise ValueError("Invalid source checkpoint")
    if done:
        return
    with archive.open(member,"r") as raw, io.TextIOWrapper(raw,encoding="utf-8-sig",newline="") as txt:
        reader=csv.reader(txt)
        header=next(reader)
        if header!=prior["files"][name]["headers"]:
            raise ValueError("Source header mismatch")
        required=("patient_id","encounter_id","code_system","code","date") if stage=="procedure" else ("patient_id","encounter_id","type","start_date","end_date")
        positions={key:header.index(key) for key in required}
        for _ in range(seen):
            if next(reader,None) is None:
                raise ValueError("Source shorter than checkpoint")
        batch=[]
        count=0
        for values in reader:
            if len(values)!=len(header):
                raise ValueError("Malformed source record")
            # Avoid allocating dictionaries for all non-target rows.
            if values[positions["patient_id"]].strip() in handler.target:
                hit=handler({k:values[i] for k,i in positions.items()})
                if hit is not None:
                    batch.append(hit)
            count+=1
            if count>=chunk:
                with db:
                    db.executemany(insert,batch)
                    seen+=count
                    db.execute("INSERT OR REPLACE INTO progress VALUES(?,?,0)",(stage,seen))
                batch=[];count=0
                if seen%10000000<chunk:
                    print(stage,"source rows:",seen,flush=True)
        if count:
            with db:
                db.executemany(insert,batch)
                seen+=count
                db.execute("INSERT OR REPLACE INTO progress VALUES(?,?,0)",(stage,seen))
    if seen!=expected:
        raise ValueError("Source row count failed reconciliation")
    with db:
        db.execute("INSERT OR REPLACE INTO progress VALUES(?,?,1)",(stage,seen))


def key_class(evidence):
    if not evidence:
        return "UNMATCHED_ENCOUNTER_KEY"
    kinds={k for k,_ in evidence}
    spans={s for _,s in evidence}
    if len(kinds)!=1:
        return "CONFLICTING_SOURCE_TYPES"
    if spans!={"contains_code_date"}:
        return "UNRESOLVED_OR_DISCORDANT_ENCOUNTER_DATES"
    return "TYPE_"+next(iter(kinds))


def summarize(db,target):
    # A key with conflicting date/type evidence is not assigned a clinical type.
    evidence=defaultdict(set)
    for patient,encounter,kind,span in db.execute("SELECT * FROM evidence"):
        evidence[(patient,encounter)].add((kind,span))
    people=defaultdict(set)
    key_counts=Counter()
    for patient,encounter in db.execute("SELECT * FROM code_key"):
        category=key_class(evidence[(patient,encounter)])
        people[patient].add(category)
        key_counts[category]+=1
    if set(people)!=set(target):
        raise ValueError("Exact Rule 2 gain patient reconciliation failed")
    overlaps=Counter()
    exclusive=Counter()
    for labels in people.values():
        overlaps.update(labels)
        exclusive[next(iter(labels)) if len(labels)==1 else "MULTIPLE_KEY_CATEGORIES"]+=1
    if sum(exclusive.values())!=len(target):
        raise ValueError("Mutually exclusive partition failed")
    return {
        "n":len(target),
        "distinct_code_bearing_patient_encounter_keys":sum(key_counts.values()),
        "key_counts":dict(sorted(key_counts.items())),
        "patient_overlapping_categories":dict(sorted(overlaps.items())),
        "patient_exclusive_categories":dict(sorted(exclusive.items())),
    }


def self_test(s62):
    p={"a":("idx","20200101",1),"b":("idx","20200101",0)}
    row={"patient_id":"a","encounter_id":"e","code_system":"CPT","code":"70450","date":"20200101"}
    assert procedure_key(row,p,s62)==("a","e")
    assert procedure_key(dict(row,encounter_id="idx"),p,s62) is None
    assert procedure_key(dict(row,code_system="HCPCS"),p,s62) is None
    assert procedure_key(dict(row,date="20200102"),p,s62) is None
    r={"patient_id":"a","encounter_id":"e","type":"EMER","start_date":"20191231","end_date":"20200101"}
    assert encounter_evidence(r,p,{"a":{"e"}},s62)==("a","e","EMER","contains_code_date")
    assert key_class(set())=="UNMATCHED_ENCOUNTER_KEY"
    assert key_class({("EMER","contains_code_date"),("AMB","contains_code_date")})=="CONFLICTING_SOURCE_TYPES"
    assert key_class({("EMER","outside_code_date")})=="UNRESOLVED_OR_DISCORDANT_ENCOUNTER_DATES"
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(SCHEMA)
        db.executemany("INSERT INTO code_key VALUES(?,?)",[("a","e"),("a","f"),("b","g")])
        db.execute("INSERT INTO evidence VALUES(?,?,?,?)",("a","e","EMER","contains_code_date"))
        result=summarize(db,p)
    assert result["n"]==2
    assert result["patient_exclusive_categories"]=={"MULTIPLE_KEY_CATEGORIES":1,"UNMATCHED_ENCOUNTER_KEY":1}
    assert result["patient_overlapping_categories"]["UNMATCHED_ENCOUNTER_KEY"]==2
    print("Step94 synthetic target matching and attribution checks: PASS")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--zip",type=Path)
    p.add_argument("--stage",choices=("preflight","procedure","encounter","report"),default="preflight")
    p.add_argument("--acknowledge")
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--chunk",type=int,default=100000)
    a=p.parse_args()
    s62,s63,s64,s68,s82=s88.dependencies()
    if a.self_test:
        self_test(s62)
        return
    if a.acknowledge!=s62.ACK or a.zip is None or not 1<=a.chunk<=200000:
        p.error("Verified source ZIP and existing protocol acknowledgement required")
    s92.load()  # Read-only cohort, signature, and four-rule verification.
    d63=(s63.PRIVATE/s63.DATABASE).resolve()
    d68=(s68.PRIVATE/s68.DB).resolve()
    ref=json.loads((s68.PRIVATE/s68.REPORT).read_text())
    expected=ref["patient_cohort_aggregates"]["COHORT|"+s82.PRIMARY]
    with closing(sqlite3.connect(d63.as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("ATTACH DATABASE ? AS capture",(d68.as_uri()+"?mode=ro",))
        db.execute("PRAGMA query_only=ON")
        target=targets(db,s82.PRIMARY,s68)
        meta=json.loads(db.execute("SELECT v FROM capture.meta WHERE k='frozen'").fetchone()[0])
    if len(target)!=int(expected["new_day0_other"]):
        raise ValueError("Rule 2 gain cohort mismatch")
    archive,members,prior,fingerprint=s62.verified_zip(a.zip,s62.PREFLIGHT)
    with closing(archive):
        if meta.get("zip")!=fingerprint:
            raise ValueError("Source ZIP fingerprint differs from frozen Step68")
        if a.stage=="preflight":
            print("Step94: verified source and gain population: PASS; no clinical source rows scanned")
            for name in ("procedure.csv","encounter.csv"):
                print(name,"manifest rows:",prior["relevant_manifest_counts"][name]["row_count"])
            return
        if FOLDER.is_symlink():
            raise ValueError("Symlinked private folder")
        folder=s62._private_dir(FOLDER)
        with s62.single_writer(folder):
            path=folder/DB
            if path.is_symlink():
                raise ValueError("Symlinked checkpoint")
            previous=os.umask(0o077)
            try:db=sqlite3.connect(path)
            finally:os.umask(previous)
            with closing(db):
                os.chmod(path,0o600)
                db.execute("PRAGMA journal_mode=DELETE")
                db.execute("PRAGMA synchronous=FULL")
                db.executescript(SCHEMA)
                frozen=json.dumps({"policy":POLICY,"zip":fingerprint,"step68":s68._snapshot(d68),"step63":s68._snapshot(d63)},sort_keys=True)
                old=db.execute("SELECT v FROM meta WHERE k='frozen'").fetchone()
                if old and old[0]!=frozen:
                    raise ValueError("Private checkpoint source changed")
                if not old:
                    with db:
                        db.execute("INSERT INTO meta VALUES('frozen',?)",(frozen,))
                        db.executemany("INSERT INTO target VALUES(?,?,?,?)",((k,*v) for k,v in target.items()))
                if dict((patient,(idx,day,P)) for patient,idx,day,P in db.execute("SELECT * FROM target"))!=target:
                    raise ValueError("Frozen gain population changed")
                if a.stage=="procedure":
                    def handler(row):return procedure_key(row,target,s62)
                    handler.target=target
                    scan(db,archive,members["procedure.csv"],prior,"procedure",handler,
                         "INSERT OR IGNORE INTO code_key VALUES(?,?)",a.chunk)
                    if db.execute("SELECT COUNT(DISTINCT patient) FROM code_key").fetchone()[0]!=len(target):
                        raise ValueError("Procedure pass failed gain reconciliation")
                    print("Step94 procedure gain reconciliation: PASS")
                    return
                if db.execute("SELECT done FROM progress WHERE stage='procedure'").fetchone()!=(1,):
                    raise ValueError("Complete procedure stage first")
                if db.execute("SELECT COUNT(DISTINCT patient) FROM code_key").fetchone()[0]!=len(target):
                    raise ValueError("Procedure pass failed gain reconciliation")
                if a.stage=="encounter":
                    wanted=defaultdict(set)
                    for patient,encounter in db.execute("SELECT * FROM code_key"):
                        wanted[patient].add(encounter)
                    def handler(row):return encounter_evidence(row,target,wanted,s62)
                    handler.target=wanted
                    scan(db,archive,members["encounter.csv"],prior,"encounter",handler,
                         "INSERT OR IGNORE INTO evidence VALUES(?,?,?,?)",a.chunk)
                    print("Step94 encounter source pass: COMPLETE")
                    return
                if db.execute("SELECT done FROM progress WHERE stage='encounter'").fetchone()!=(1,):
                    raise ValueError("Complete encounter stage first")
                report=summarize(db,target)
                s88.save_private(folder/REPORT,{
                    "stage":POLICY,"reconciliation":"PASS",
                    "disclosure_status":"REVIEW_REQUIRED_EXACT_INTERNAL_COUNTS",
                    "interpretation":"Recorded source-type codes only. No proof of same HCO, episode, or performed imaging. Multiple categories overlap in the overlapping table.",
                    "analysis":report,
                })
                print("Step94 exact gain attribution: PASS")
                print("Private aggregate report:",folder/REPORT)
                print("Do not share private SQLite or unreviewed aggregate cells.")

if __name__=="__main__":
    main()
