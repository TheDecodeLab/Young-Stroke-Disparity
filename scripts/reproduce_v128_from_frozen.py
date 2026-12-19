#!/usr/bin/env python3
"""Render v1.28 figures from frozen aggregate JSONs without Word files.

Print only table fingerprints for cross-checking against the manuscript held
elsewhere. No source data scan, fit, or historical cohort rerun. The optional
Diamond panel requires investigator-supplied archived counts, not fresh data.
"""
from __future__ import annotations

import argparse
from decimal import Decimal
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace as NS

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

if __package__:
    from . import reproduce_manuscript_v128 as audit
else:
    import reproduce_manuscript_v128 as audit

fig, mod, rd = audit.fig, audit.mod, audit.rd
CAP = ["Search rule","Overall n/N (%)","95% Wilson CI (%)","Gain vs index only"]
MAIN2 = ["Demographic contrast","Rule 1 RD (95% CI)","Rule 2 RD (95% CI)","Rule 2 minus Rule 1"]
S4 = ["Modality","I63 flag","Rule 1: Admission only","Rule 2: Expanded search"]
S8 = ["Model sample","Demographic contrast","Rule 1 RD (95% CI)","Rule 2 RD (95% CI)","Paired change (95% CI)"]
S18 = ["Contrast","Recognized categories required","Crude change","Adjusted change"]
S19 = ["Fitting sample / model","Target population","Rule 1","Rule 2","Paired change"]
S20 = ["Sample","Contrast","Model","Brain change","Vascular change","Difference"]
S21 = ["Outcome","Rule 1","Rule 2"]
S22 = ["Sample","Rule","Contrast","CPT RD","Expanded RD","Change"]
S23 = ["Treatment code definition","Patients","Rule 1","Rule 4"]
S25 = ["Definition","Recorded capture (%)"]
S26 = ["Contrast","Rule 1","Rule 2","Paired change"]
S27 = ["Window around diagnosis date","Patients with code","Percent"]
RULES = ("Rule 1: Index inpatient","Rule 2: Index or other same day",
         "Rule 3: Index or uniquely linked ED","Rule 4: Broader near-admission")
WINDOW_NAMES = ("Rule 1: Index inpatient encounter, full stay",
                "Rule 2: Rule 1 or other encounter on admission date",
                "Any eligible encounter on admission date",
                "Any eligible encounter within ±2 days of admission")
KEYCOLS = {"Table1":1,"Table2":1,"S4":2,"S8A":2,"S8B":2,"S14":3,
           "S18":2,"S19":2,"S20":3,"S21":1,"S22":3,"S23":1,"S25":1,"S26":1,"S27":1}
SCOPES = ("quality","complete_demographics","principal_I63")
MODALITIES = dict((v,k) for k,v in mod.MODALITIES)
MODALITIES.update({"Neck CTA":"CTA_NECK","Neck MRA":"MRA_NECK"})
VOCAB = dict(zip(("Any: CPT","Any: CPT + core PCS","Any: CPT + all 44 PCS",
                  "Brain: CPT","Brain: CPT + brain PCS","Brain: CPT + brain/head PCS",
                  "Vascular: CPT","Vascular: CPT + arterial PCS"),
                 ("any_CPT","any_core","any_head","brain_CPT","brain_core","brain_head",
                  "vascular_CPT","vascular_expanded")))
TREAT = {"CPT 61645":"CPT_index","PCS extirpation":"PCS_index",
         "Both systems":"both_index","Either system":"either_index"}


def fmt(x, digits=2):
    if not math.isfinite(float(x)):
        raise audit.CheckError("Nonfinite display value")
    return f"{float(x):.{digits}f}"


def estimate(row):
    if row is None:
        return "Withheld"
    e,lo,hi = audit.triple(row)
    if lo is None and hi is None:
        return f"{e:+.2f} (CI withheld)"
    audit.require(lo is not None and hi is not None and lo<=e<=hi,"Invalid interval")
    return f"{e:+.2f} ({lo:+.2f}, {hi:+.2f})"


def wilson(k,n):
    p,z=k/n,1.959963984540054
    d=1+z*z/n
    c=(p+z*z/(2*n))/d
    h=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/d
    return fmt(100*(c-h)),fmt(100*(c+h))


def fingerprint(rows, keycols):
    """Canonical rounded displayed values; punctuation/sign formatting ignored."""
    def norm_cell(s):
        s=str(s).replace("−","-").replace("–"," ").replace(",","")
        nums=re.findall(r"[-+]?\d+(?:\.\d+)?",s)
        if not nums:
            return s.strip().lower()
        return [str(Decimal(n).normalize()) if Decimal(n)!=0 else "0" for n in nums]
    values=sorted([list(row[:keycols])+[norm_cell(v) for v in row[keycols:]]
                   for row in rows],key=lambda z:tuple(z[:keycols]))
    return hashlib.sha256(json.dumps(values,ensure_ascii=True,separators=(",",":")).encode()).hexdigest()


def proxy(*tables):
    return NS(tables=[NS(rows=[NS(cells=[NS(text=str(c)) for c in row])
                             for row in [head,*rows]]) for head,rows in tables])


def document_rows(m,s):
    """Use only on the machine holding v1.28 Word documents."""
    result={"Table1":fig.table(m,CAP),"Table2":fig.table(m,MAIN2)}
    for key,head in (("S4",S4),("S18",S18),("S19",S19),("S20",S20),("S21",S21),
                     ("S22",S22),("S23",S23),("S25",S25),("S26",S26),("S27",S27)):
        result[key]=fig.table(s,head)
    panels=[t for t in s.tables if [c.text for c in t.rows[0].cells]==S8]
    audit.require(len(panels)==2,"S8 panels")
    for key,t in zip(("S8A","S8B"),panels):
        result[key]=[[c.text for c in row.cells] for row in t.rows[1:]]
    result["S14"]=[]
    for change in (False,True):
        heads=(["Comparison","Rule 2 − Rule 1","Rule 3 − Rule 1","Rule 4 − Rule 1"]
               if change else ["Comparison","Rule 1","Rule 2","Rule 3","Rule 4"])
        tables=[t for t in s.tables if [c.text for c in t.rows[0].cells]==heads]
        audit.require(len(tables)==3,"S14 panels")
        for scope,t in zip(SCOPES,tables):
            for row in t.rows[1:]:
                name,*cells=[c.text for c in row.cells]
                result["S14"].append([scope,"change" if change else "rule",
                                      name.replace(" − "," minus "),*cells])
    return result


def source_rows(reports, rdrows, diamond):
    out={}
    a=reports["68"]["patient_cohort_aggregates"]
    r=a["COHORT|uniform_18_50"]
    n,base=r["n"],r["imp"]
    counts=[base]+[base+r[k] for k in ("new_day0_other","new_ed","new_ed_or_pre2_day0")]
    q=reports["91"]["analysis"]["quality"]
    audit.require(n==q["n"] and counts==[q["counts"][f"rule{i}"] for i in range(1,5)],
                  "Step68/91 main counts")
    out["Table1"]=[]
    for i,(label,k) in enumerate(zip(RULES,counts)):
        lo,hi=wilson(k,n)
        out["Table1"].append([label,f"{k:,}/{n:,} ({100*k/n:.2f})",f"{lo}–{hi}",
            "Reference" if i==0 else f"+{k-base:,} (+{100*(k-base)/n:.2f} pp)"])
    out["Table2"]=[[name,*[estimate(dict(zip(("estimate","ci_low","ci_high"),v)))
                           for v in rdrows[("Full",name)]]] for name in rd.FIELDS]
    out["S4"]=[]
    for label,code in MODALITIES.items():
        for group in ("P=0","P=1","Overall"):
            rows=[a[f"MODALITY_P|uniform_18_50|P={p}|{code}"]
                  for p in ((0,1) if group=="Overall" else (int(group[-1]),))]
            n=sum(x["n"] for x in rows)
            k=sum(x["imp"] for x in rows)
            both=k+sum(x["new_day0_other"] for x in rows)
            cells=[]
            for v in (k,both):
                lo,hi=wilson(v,n)
                cells.append(f"{v:,} ({100*v/n:.2f}) [{lo}, {hi}]" if group=="Overall" else fmt(100*v/n))
            out["S4"].append([label,group,*cells])
    for key,endpoint in (("S8A","any"),("S8B","advanced")):
        out[key]=[]
        for sample,scope in (("Full","quality"),("Recognized","complete_demographics")):
            item,=[a for a in reports["88"]["analysis"] if a["scope"]==scope and a["outcome"]==endpoint]
            audit.require(item["requested_bootstraps"]==1999,"Step88 bootstrap")
            for label,field in rd.FIELDS.items():
                row,=[r for r in item["comparisons"] if r["field"]==field]
                audit.require((row["reference"],row["target"])==rd.LEVELS[field],"Step88 direction")
                out[key].append([sample,label,*[estimate(row[k]) for k in rd.KEYS]])
    out["S14"]=[]
    for scope in SCOPES:
        a=reports["91"]["analysis"][scope]
        audit.require(a["requested_bootstraps"]==1999,"Step91 bootstrap")
        for label,field in audit.FIELDS.items():
            v=a["contrasts"][field]
            for group,keys in (("rule",[f"rule{i}" for i in range(1,5)]),
                               ("change",[f"rule{i}_minus_rule1" for i in range(2,5)])):
                out["S14"].append([scope,group,label,*[estimate(v.get(k)) for k in keys]])
    a=reports["99"]["analysis"]
    crude=reports["97"]
    audit.require(a["requested_bootstraps"]==1999 and crude["requested_bootstraps"]==1999,
                  "Step97/99 bootstrap")
    out["S18"]=[[label,scope,
                 estimate(crude["analysis"][key]["comparisons"][field]["crude_RD_pp"][audit.LABELS[2]]),
                 estimate(a["restriction"][key][field][audit.LABELS[2]])]
                for label,field in audit.FIELDS.items() for scope,key in audit.RESTRICTIONS.items()]
    trains={v:k for k,v in audit.TRAIN.items()}
    variants={v:k for k,v in audit.VARIANTS.items()}
    targets={v:k for k,v in audit.TARGETS.items()}
    out["S19"]=[]
    for key,values in a["model"].items():
        sample,variant=key.split("__")
        for target,item in values.items():
            out["S19"].append([trains[sample]+" / "+variants[variant],targets[target],
                               *[estimate(item[k]) for k in audit.LABELS]])
    for target,item in a["direct"]["direct_standardization"].items():
        out["S19"].append(["Direct standardization",targets[target],*[estimate(item[k]) for k in audit.LABELS]])
    audit.require(len(out["S19"])==42,"Step99 model coverage")
    sizes=reports["98"]["analysis"]["target_sizes"]
    audit.require(sizes["recognized_ethnicity"]==48711 and sizes["exact_overlap"]==22025 and
                  sizes["recognized_demographics_exact_overlap"]==19935,"Step98 target sizes")
    a=reports["100"]
    audit.require(a["requested_bootstraps"]==1999,"Step100 bootstrap")
    out["S20"]=[]
    for sample,scope in (("Full","full"),("Ethnicity","recognized_ethnicity"),
                         ("Recognized demographics","complete_demographics")):
        for label,field in audit.FIELDS.items():
            for kind in ("Adjusted","Crude"):
                vals=[estimate(a["analysis"][scope]["outcomes"][o]["contrasts"][field][kind.lower()][audit.LABELS[2]])
                      for o in ("brain","vascular","vascular_minus_brain")]
                out["S20"].append([sample,label,kind,*vals])
    a=reports["101D"]
    audit.require(a["requested_bootstraps"]==1999,"Step101D bootstrap")
    out["S21"]=[[label,*[fmt(a["capture"]["full"]["rules"][k]["capture"][key]["pct"])+"%"
                          for k in ("rule1","rule2")]] for label,key in VOCAB.items()]
    out["S22"]=[]
    for sample,scope in (("Full","full"),("Recognized demographics","complete_demographics")):
        for rule in ("1","2"):
            for label,field in audit.FIELDS.items():
                item=a["vocabulary_contrasts"][scope]["rule"+rule]["any_CPT_to_any_head"]["contrasts"][field]["adjusted"]
                out["S22"].append([sample,rule,label,*[estimate(item[k]) for k in
                    ("baseline_RD_pp","expanded_RD_pp","expansion_change_pp")]])
    out["S23"]=[]
    for label,key in TREAT.items():
        item=a["reperfusion_plausibility"][key]
        out["S23"].append([label,f"{item['n']:,}",*[fmt(item["rules"][k]["brain_CPT"]["any_recorded"]["pct"],1)+"%"
                                                  for k in ("rule1","rule4")]])
    a=reports["102"]
    audit.require(a["seed"]==20261218 and a["n"]==4320 and a["adjusted"]["requested"]==1999
                  and a["adjusted"]["status"]=="ok","Step102 metadata")
    out["S25"]=[]
    for label,k in zip(WINDOW_NAMES,audit.WINDOWS):
        item=a["cpt14"][k]
        audit.equal_display(100*item["n_with_code"]/a["n"],item["percent"],"Step102 arithmetic")
        out["S25"].append([label,fmt(item["percent"])])
    out["S26"]=[]
    for label,field in audit.FIELDS.items():
        v=a["adjusted"]["contrasts_pp"][field]
        out["S26"].append([label,*[estimate(dict(estimate=v[k]["estimate"],
                  ci_low=v[k]["ci95"][0],ci_high=v[k]["ci95"][1])) for k in audit.LABELS]])
    if diamond:
        audit.require(len(diamond)==4 and all(0<=v<=86902 for v in diamond)
                      and sorted(diamond)==list(diamond),"Invalid archived Diamond counts")
        out["S27"]=[[label,f"{k:,}",fmt(100*k/86902)] for label,k in
                    zip(("Same day","±1 day","±3 days","±7 days"),diamond)]
    return out


def print_fingerprints(rows):
    for name in KEYCOLS:
        if name in rows:
            print(name, fingerprint(rows[name],KEYCOLS[name]))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--diamond-archive-counts",type=int,nargs=4,
                   help="Existing S27 counts only, ordered same day, ±1, ±3, ±7 days")
    p.add_argument("--acknowledge",choices=[audit.ACK],required=True)
    args=p.parse_args()
    os.umask(0o077)
    try:
        out=args.out.absolute()
        audit.safe_path(out)
        audit.require(not out.exists(),"Output must be a new directory")
        paths={k:audit.PRIVATE/entry[0] for k,entry in audit.FILES.items()}
        reports={}
        for k,path in paths.items():
            audit.safe_path(path)
            audit.require(path.is_file(),"Missing frozen Step"+k)
            obj=json.loads(path.read_text())
            audit.require(obj["stage"]==audit.FILES[k][1],"Wrong frozen Step"+k)
            reports[k]=obj
        for k,flag in (("91","step88_reconciliation"),("97","step68_step91_step92_reconciliation"),
                       ("98","step92_reconciliation"),("99","step92_step98_reconciliation"),
                       ("100","step91_step92_step93_reconciliation"),("101D","step101c_reconciliation")):
            audit.require(reports[k][flag]=="PASS","Step"+k+" reconciliation")
        print("Frozen reports and reconciliation flags: PASS",flush=True)
        rdrows=rd.read_step88(paths["88"])
        rows=source_rows(reports,rdrows,args.diamond_archive_counts)
        data=mod.get_data(reports["68"])
        print("Frozen display table fingerprints (compare with Word-held reference):")
        print_fingerprints(rows)
        out.mkdir(parents=True,mode=0o700)
        with plt.rc_context({"font.size":10,"pdf.fonttype":42}):
            fig.capture(proxy((CAP,rows["Table1"])),out)
            fig.forest(proxy((S18,rows["S18"]),(S19,rows["S19"])),out)
            if "S27" in rows:
                fig.temporal(proxy((S25,rows["S25"]),(S27,rows["S27"])),out)
        with plt.rc_context():
            rd.draw(rdrows,out/"Figure2_demographic_contrasts")
        with plt.rc_context():
            mod.draw(data,out/"FigureS1_modality.png",publication=True)
        expected=5 if "S27" in rows else 4
        audit.require(len(list(out.glob("*.png")))==expected,"Unexpected figure count")
        print(f"Figures rendered: {expected}/5")
        for path in sorted(out.glob("*.png")):
            print("PNG",path.name,audit.digest(path))
        print("Diamond: supplied historical counts only" if "S27" in rows else "Diamond: omitted; no archived input supplied")
        print("Keep outputs local pending disclosure review; return terminal fingerprints only.")
        print("Private directory:",out)
    except Exception as e:
        detail=str(e) if isinstance(e,audit.CheckError) else type(e).__name__
        print("Source-only reproduction FAILED:",detail,file=sys.stderr)
        raise SystemExit(1) from None


if __name__=="__main__":
    main()
