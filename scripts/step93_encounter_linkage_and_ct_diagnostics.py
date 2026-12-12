#!/usr/bin/env python3
"""Local-only ED linkage attrition and head CT capture diagnostics.

Reads verified frozen checkpoints, not the raw procedure archive.
All reported quantities describe recorded codes or encounter records,
not imaging receipt, clinical linkage, or actual ED utilization.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3

try:
    from scripts import step88_paired_demographic_rule_contrasts as s88
    from scripts import step91_four_rule_sensitivity as s91
    from scripts import step92_demographic_restriction_decomposition as s92
except ModuleNotFoundError:
    import step88_paired_demographic_rule_contrasts as s88
    import step91_four_rule_sensitivity as s91
    import step92_demographic_restriction_decomposition as s92

OUTPUT = s88.PRIVATE_ROOT / "step93_encounter_diagnostics_private/encounter_ct_diagnostics_LOCAL_ONLY.json"
SOURCE = s88.PRIVATE_ROOT / "step91_four_rule_private/four_rule_b1999_LOCAL_ONLY.json"

STATUS = (
    "held_ambiguous_encounter",
    "no_retained_ED_record",
    "ED_record_but_no_eligible_index_pair",
    "multiple_ED_candidates_for_index",
    "one_ED_candidate_with_competing_admissions",
    "reciprocally_unique_ED_link",
)


def classify(held, has_ed, candidate_n, max_ed_degree, linked):
    if candidate_n < 0 or max_ed_degree < 0:
        raise ValueError("Negative candidate count")
    if held:
        if candidate_n or linked:
            raise ValueError("Quarantined patient entered linkage")
        return STATUS[0]
    if not candidate_n:
        if linked or max_ed_degree:
            raise ValueError("Link without candidate")
        return STATUS[2] if has_ed else STATUS[1]
    if not has_ed or max_ed_degree < 1:
        raise ValueError("Candidate without retained ED")
    if candidate_n > 1:
        if linked:
            raise ValueError("Nonunique index linked")
        return STATUS[3]
    if max_ed_degree > 1:
        if linked:
            raise ValueError("Nonunique ED linked")
        return STATUS[4]
    if not linked:
        raise ValueError("Unique reciprocal pair missing link")
    return STATUS[5]


def records(db, primary):
    """Stream one patient at a time; identifiers never returned."""
    sql = """
    WITH cohort AS (
      SELECT patient,encounter,principal FROM main.idx WHERE cohort=?
    ), ed_degree AS (
      SELECT p.patient,p.ed,COUNT(*) AS degree
      FROM main.pair p JOIN cohort c ON c.patient=p.patient
      GROUP BY p.patient,p.ed
    ), candidates AS (
      SELECT p.patient,COUNT(*) AS n,MAX(d.degree) AS max_degree
      FROM main.pair p JOIN cohort c ON c.patient=p.patient AND c.encounter=p.imp
      JOIN ed_degree d ON d.patient=p.patient AND d.ed=p.ed
      GROUP BY p.patient
    )
    SELECT c.patient,c.principal,
      EXISTS(SELECT 1 FROM main.ambiguous a WHERE a.patient=c.patient),
      EXISTS(SELECT 1 FROM main.evt e WHERE e.patient=c.patient AND e.kind='EMER'),
      COALESCE(q.n,0),COALESCE(q.max_degree,0),
      EXISTS(SELECT 1 FROM main.linked l WHERE l.cohort=? AND l.patient=c.patient AND l.imp=c.encounter),
      f.modality,f.mask
    FROM cohort c LEFT JOIN candidates q ON q.patient=c.patient
      LEFT JOIN capture.flags f ON f.cohort=? AND f.patient=c.patient
    ORDER BY c.patient
    """
    prior = None
    info = None
    mods = {}
    for person,P,held,has_ed,n,degree,linked,modality,mask in db.execute(sql,(primary,)*3):
        if person != prior:
            if info is not None:
                yield info,mods
            prior=person
            info=(int(P),classify(bool(held),bool(has_ed),int(n),int(degree),bool(linked)))
            mods={}
        if modality is not None:
            if modality in mods:
                raise ValueError("Duplicate patient modality")
            mods[modality]=int(mask)
    if info is not None:
        yield info,mods


def summarize(rows,s68):
    groups=defaultdict(Counter)
    ct=defaultdict(Counter)
    for (P,status),mods in rows:
        if P not in (0,1):
            raise ValueError("Unexpected P flag")
        mask=0
        for value in mods.values():
            mask |= value
        imp=bool(mask & s68.IMP)
        ed=bool(mask & s68.ED)
        day0=bool(mask & s68.NONIMP_DAY0)
        linked=status==STATUS[-1]
        if ed and not linked:
            raise ValueError("Strict ED code without a strict ED link")
        for scope in ("full","principal_I63" if P else "not_principal_or_unmarked"):
            c=groups[(scope,status)]
            c["n"]+=1
            c["rule1"]+=int(imp)
            c["new_same_day"]+=int(not imp and day0)
            c["new_strict_ED"]+=int(not imp and ed)
            c["new_both_windows"]+=int(not imp and ed and day0)
            c["inpatient_negative"]+=int(not imp)
            c["rule4"]+=int(bool(mask & (s68.IMP|s68.ED|s68.NONIMP_DAY0|s68.NONIMP_PRE2)))
            for name,bits in (
                ("rule1",s68.IMP),
                ("rule2",s68.IMP|s68.NONIMP_DAY0),
                ("rule3",s68.IMP|s68.ED),
                ("rule4",s68.IMP|s68.ED|s68.NONIMP_DAY0|s68.NONIMP_PRE2),
            ):
                anycode=bool(mask & bits)
                headct=bool(mods.get("CT_HEAD",0)&bits)
                mri=bool(mods.get("MRI_BRAIN",0)&bits)
                if (headct or mri) and not anycode:
                    raise ValueError("Modality outside any-code union")
                d=ct[(scope,name)]
                d["n"]+=1
                d["any_code"]+=int(anycode)
                d["head_CT_code"]+=int(headct)
                d["head_CT_and_brain_MRI_codes"]+=int(headct and mri)
                d["brain_MRI_without_head_CT_code"]+=int(mri and not headct)
                d["other_eligible_code_without_head_CT_or_MRI"]+=int(anycode and not headct and not mri)
                d["no_eligible_code"]+=int(not anycode)
    out={}
    for scope in ("full","principal_I63","not_principal_or_unmarked"):
        g={st:dict(groups[(scope,st)]) for st in STATUS}
        c={r:dict(ct[(scope,r)]) for r in s91.RULES}
        n=sum(v.get("n",0) for v in g.values())
        if not n:
            raise ValueError("Empty scope")
        for rule,d in c.items():
            if d["n"]!=n or sum(d[k] for k in ("head_CT_code","brain_MRI_without_head_CT_code",
                "other_eligible_code_without_head_CT_or_MRI","no_eligible_code"))!=n:
                raise ValueError("CT partition failed")
        a=Counter()
        for v in g.values():a.update(v)
        expected=[a["rule1"],a["rule1"]+a["new_same_day"],a["rule1"]+a["new_strict_ED"],a["rule4"]]
        if [c[r]["any_code"] for r in s91.RULES]!=expected:
            raise ValueError("Linkage and modality totals differ")
        if any(g[st].get("new_strict_ED",0) for st in STATUS[:-1]):
            raise ValueError("Strict ED recovery outside linked group")
        out[scope]={"n":n,"linkage_status":g,"modality_partition":c,
            "same_day_gains_without_unique_ED_link":sum(g[st].get("new_same_day",0) for st in STATUS[:-1]),
            "same_day_gains_with_unique_ED_link":g[STATUS[-1]].get("new_same_day",0),
            "strict_ED_gain_also_same_day_gain":a["new_both_windows"],
            "strict_ED_maximum_additional_capture":g[STATUS[-1]].get("inpatient_negative",0)}
    for rule in s91.RULES:
        if out["full"]["modality_partition"][rule]["any_code"] != sum(out[s]["modality_partition"][rule]["any_code"] for s in ("principal_I63","not_principal_or_unmarked")):
            raise ValueError("P partition failed")
    return out


def self_test():
    from types import SimpleNamespace
    bits=SimpleNamespace(IMP=1,ED=2,NONIMP_DAY0=16,NONIMP_PRE2=8)
    for args, expected in (
        ((True,False,0,0,False),STATUS[0]),
        ((False,False,0,0,False),STATUS[1]),
        ((False,True,0,0,False),STATUS[2]),
        ((False,True,2,1,False),STATUS[3]),
        ((False,True,1,2,False),STATUS[4]),
        ((False,True,1,1,True),STATUS[5]),
    ):
        assert classify(*args)==expected
    for args in ((True,True,1,1,False),(False,True,2,1,True),(False,True,1,1,False)):
        try:classify(*args)
        except ValueError:pass
        else:raise AssertionError("Invalid linkage not rejected")
    # Exercise the actual SQL against fabricated checkpoint rows.
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
        ATTACH DATABASE ':memory:' AS capture;
        CREATE TABLE idx(cohort,patient,encounter,principal);
        CREATE TABLE ambiguous(patient,encounter);
        CREATE TABLE evt(patient,encounter,kind);
        CREATE TABLE pair(patient,ed,imp);
        CREATE TABLE linked(cohort,patient,imp);
        CREATE TABLE capture.flags(cohort,patient,modality,mask);
        INSERT INTO idx VALUES ('c','a','ia',1),('c','b','ib',0),('c','d','id',0);
        INSERT INTO evt VALUES ('a','ea','EMER'),('d','ed','EMER');
        INSERT INTO pair VALUES ('a','ea','ia'),('d','ed','id'),('d','ed','other');
        INSERT INTO linked VALUES ('c','a','ia');
        INSERT INTO capture.flags VALUES ('c','a','MRI_BRAIN',18),('c','b','CT_HEAD',1);
        """)
        result=summarize(records(db,"c"),bits)
    f=result["full"]
    assert f["n"]==3
    assert f["strict_ED_maximum_additional_capture"]==1
    assert f["strict_ED_gain_also_same_day_gain"]==1
    assert f["modality_partition"]["rule2"]["any_code"]==2
    assert f["modality_partition"]["rule2"]["brain_MRI_without_head_CT_code"]==1
    assert f["linkage_status"][STATUS[4]]["n"]==1
    print("Step93 synthetic linkage, SQL and CT partition checks: PASS")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--acknowledge")
    p.add_argument("--output",type=Path,default=OUTPUT)
    a=p.parse_args()
    if a.self_test:
        self_test()
        return
    if a.acknowledge!=s88.ACK:
        p.error("Internal review acknowledgement required")
    if a.output.exists() or a.output.is_symlink():
        p.error("Output already exists")
    if SOURCE.is_symlink() or not SOURCE.is_file():
        p.error("Final Step91 reference missing")
    old=json.loads(SOURCE.read_text())
    if old.get("stage")!="STEP91_FOUR_RULE_PRIVATE" or old.get("step88_reconciliation")!="PASS":
        raise ValueError("Wrong Step91 reference")
    # Reuse Step92's complete read-only checkpoint and source-signature verification.
    s92.load()
    s62,s63,s64,s68,s82=s88.dependencies()
    d63=(s63.PRIVATE/s63.DATABASE).resolve()
    d68=(s68.PRIVATE/s68.DB).resolve()
    with closing(sqlite3.connect(d63.as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("ATTACH DATABASE ? AS capture",(d68.as_uri()+"?mode=ro",))
        db.execute("PRAGMA query_only=ON")
        out=summarize(records(db,s82.PRIMARY),s68)
    for scope,reference in (("full","quality"),("principal_I63","principal_I63")):
        prev=old["analysis"][reference]
        if prev["valid_bootstraps"]!=1999 or prev["n"]!=out[scope]["n"]:
            raise ValueError("Step91 reference population mismatch")
        if any(out[scope]["modality_partition"][r]["any_code"]!=prev["counts"][r] for r in s91.RULES):
            raise ValueError("Step91 reference counts mismatch")
    s88.save_private(a.output,{
        "stage":"STEP93_ENCOUNTER_CT_DIAGNOSTICS_PRIVATE",
        "step91_reconciliation":"PASS",
        "disclosure_status":"REVIEW_REQUIRED_COMPLETE_PAPER_EXACT_INTERNAL_COUNTS",
        "interpretation":"Date-only linkage categories and recorded CPT14 markers. No exact other-encounter type, same-hospital validation, or performed imaging verification.",
        "analysis":out,
    })
    print("Step93: linkage and CT partitions; Step91 count reconciliation: PASS")
    print("Internal-only output:",a.output)
    print("Contains exact internal counts. Do not share small cells or reconstructable counts without disclosure review.")

if __name__=="__main__":
    main()
