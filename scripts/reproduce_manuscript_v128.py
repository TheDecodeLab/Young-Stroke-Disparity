#!/usr/bin/env python3
"""Reconcile v1.28 figure inputs with frozen aggregate reports and render all five.

No extraction, model fitting, patient-level files, or historical dataset reruns.
Diamond panel: archived manuscript aggregate only, not independent validation.
Run on the authorized workstation; do not upload outputs or receipts.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import platform
import re
import subprocess
import sys

from docx import Document
from docx.oxml.ns import qn
from io import BytesIO
from PIL import Image
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

if __package__:
    from . import figures_manuscript_v128 as fig
    from . import step86_figure1_from_frozen as mod
    from . import step90_figure2_demographic_contrasts_v2 as rd
else:
    import figures_manuscript_v128 as fig
    import step86_figure1_from_frozen as mod
    import step90_figure2_demographic_contrasts_v2 as rd

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / "results/phase1/full_reconstruction_private"
ACK = "I_CONFIRM_INTERNAL_REVIEW_ONLY"
FILES = {
    "68": ("step68_procedure_windows_private/step68_aggregate_LOCAL_ONLY.json",
           "STEP68_SINGLE_SCAN_CPT14_WINDOWS_AND_VERSIONED_SYSTEM_DISCOVERY_V2"),
    "88": ("step88_paired_demographics_private/paired_rule_contrasts_1999_LOCAL_ONLY.json",
           "STEP88_PAIRED_DEMOGRAPHIC_RULE_COMPARISONS_PRIVATE"),
    "91": ("step91_four_rule_private/four_rule_b1999_LOCAL_ONLY.json",
           "STEP91_FOUR_RULE_PRIVATE"),
    "97": ("step97_crude_demographic_capture_private/crude_capture_b1999_LOCAL_ONLY.json",
           "STEP97_CRUDE_DEMOGRAPHIC_CAPTURE_PRIVATE"),
    "98": ("step98_model_sensitivity_private/model_sensitivity_LOCAL_ONLY.json",
           "STEP98_ETHNICITY_MODEL_SENSITIVITY_PRIVATE"),
    "99": ("step99_model_uncertainty_private/model_uncertainty_b1999_LOCAL_ONLY.json",
           "STEP99_MODEL_UNCERTAINTY_PRIVATE"),
    "100": ("step100_modality_sensitivity_private/modality_sensitivity_b1999_LOCAL_ONLY.json",
            "STEP100_MODALITY_SENSITIVITY_PRIVATE"),
    "101D": ("step101d_final_analysis_private/step101d_analysis_b1999_LOCAL_ONLY.json",
             "STEP101D_PAIRED_VOCABULARY_AND_REPERFUSION_PRIVATE_V1"),
    "102": ("step102_research_overlap_private/research_overlap_b1999_s20261218_LOCAL_ONLY.json",
            "STEP102_RESEARCH_NETWORK_PRIVATE_V1"),
}
RESTRICTIONS = dict(zip(
    ("None", "Sex", "Race", "Ethnicity", "Sex + race", "Sex + ethnicity",
     "Race + ethnicity", "All three"),
    ("full", "recognized_sex", "recognized_race", "recognized_ethnicity",
     "recognized_sex_and_race", "recognized_sex_and_ethnicity",
     "recognized_race_and_ethnicity", "complete_demographics")))
FIELDS = {"Hispanic minus non-Hispanic": "ethnicity", "Black minus White": "race",
          "Female minus male": "sex"}
TARGETS = {"Recognized demographics": "recognized_demographics",
           "Recognized ethnicity": "recognized_ethnicity",
           "Exact overlap": "exact_overlap",
           "Recognized demographics overlap": "recognized_demographics_exact_overlap"}
TRAIN = {"Full": "full", "Recognized demographics": "complete_demographics",
         "Recognized ethnicity": "recognized_ethnicity"}
VARIANTS = {"Additive": "additive", "Combined interactions": "combined_interactions",
            "Ethnicity interactions": "ethnicity_interactions",
            "Recording interactions": "recording_interactions",
            "Separate flag/ambiguity": "separate_P_held"}
LABELS = ("rule1", "rule2", "rule2_minus_rule1")
WINDOWS = ("rule1_index_stay", "rule2_index_stay_plus_other_day0",
           "any_encounter_day0_only", "any_encounter_minus2_to_plus2")


class CheckError(ValueError):
    pass


def require(condition, name):
    if not condition:
        raise CheckError(name)


def equal_display(actual, displayed, name):
    """Compare numeric precision as printed; no actual values in exceptions."""
    require(math.isfinite(float(actual)) and abs(float(actual)-float(displayed)) <= .00500001,
            name)


def triple(row):
    return (row["estimate"], row.get("ci_low"), row.get("ci_high"))


def check_triplet(actual, displayed, name):
    expected = fig.value(displayed)
    require(len(actual) == len(expected), name)
    for a, b in zip(actual, expected):
        if a is None or b is None:
            require(a is None and b is None, name)
        else:
            equal_display(a, b, name)


def check_capture(m, reports):
    rows = fig.table(m, ["Search rule", "Overall n/N (%)",
                         "95% Wilson CI (%)", "Gain vs index only"])
    r = reports["68"]["patient_cohort_aggregates"]["COHORT|uniform_18_50"]
    n, base = int(r["n"]), int(r["imp"])
    counts = [base] + [base+int(r[k]) for k in
                       ("new_day0_other", "new_ed", "new_ed_or_pre2_day0")]
    reference = reports["91"]["analysis"]["quality"]
    require(n == int(reference["n"]) and counts == [reference["counts"][f"rule{i}"]
            for i in range(1,5)], "Step68/91 cohort and counts")
    require(len(rows) == 4, "Table 1 row count")
    for i, (row, k) in enumerate(zip(rows, counts), 1):
        name = f"Table 1 Rule {i}"
        require(row[0].startswith(f"Rule {i}:"), name)
        num, den, percent = re.fullmatch(r"([\d,]+)/([\d,]+) \((\d+\.\d+)\)", row[1]).groups()
        require(int(num.replace(",", "")) == k and int(den.replace(",", "")) == n, name)
        equal_display(100*k/n, percent, name)
        p, z = k/n, 1.959963984540054
        center = (p+z*z/(2*n))/(1+z*z/n)
        half = z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/(1+z*z/n)
        lo, hi = re.split("[–−-]", row[2])
        equal_display(100*(center-half),lo,name+" Wilson low")
        equal_display(100*(center+half),hi,name+" Wilson high")
        if i > 1:
            gain, pp = re.fullmatch(r"\+([\d,]+) \(\+(\d+\.\d+) pp\)",row[3]).groups()
            require(int(gain.replace(",", "")) == k-base,name+" gain")
            equal_display(100*(k-base)/n,pp,name+" gain pp")


def check_s4(s, r):
    rows=fig.table(s,["Modality","I63 flag","Rule 1: Admission only","Rule 2: Expanded search"])
    keys={"Head CT":"CT_HEAD","Brain MRI":"MRI_BRAIN","Head CTA":"CTA_HEAD",
          "Neck CTA":"CTA_NECK","Head MRA":"MRA_HEAD","Neck MRA":"MRA_NECK"}
    records=r["patient_cohort_aggregates"]
    require(len(rows)==18,"S4 row count")
    for modality,group,*cells in rows:
        code=keys[modality]
        selected=[records[f"MODALITY_P|uniform_18_50|P={p}|{code}"]
                  for p in ((0,1) if group=="Overall" else (int(group[-1]),))]
        n=sum(x["n"] for x in selected)
        base=sum(x["imp"] for x in selected)
        total=base+sum(x["new_day0_other"] for x in selected)
        for i,(k,c) in enumerate(zip((base,total),cells),1):
            name=f"S4 {modality} {group} Rule {i}"
            if group!="Overall":
                equal_display(100*k/n,c,name)
                continue
            num,percent,lo,hi=re.fullmatch(r"([\d,]+) \((\d+\.\d+)\) \[(\d+\.\d+), (\d+\.\d+)\]",c).groups()
            # The published Wilson intervals use the full cohort denominator.
            require(int(num.replace(",",""))==k,name+" count")
            p,z=k/n,1.959963984540054
            d=1+z*z/n
            center=(p+z*z/(2*n))/d
            half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/d
            equal_display(100*p,percent,name)
            equal_display(100*(center-half),lo,name+" Wilson low")
            equal_display(100*(center+half),hi,name+" Wilson high")


def check_rd(m, s, rows, report):
    main = fig.table(m, ["Demographic contrast","Rule 1 RD (95% CI)",
                         "Rule 2 RD (95% CI)","Rule 2 minus Rule 1"])
    headers = ["Model sample","Demographic contrast","Rule 1 RD (95% CI)",
               "Rule 2 RD (95% CI)","Paired change (95% CI)"]
    # S8 has two panels with identical headers; the first is the any-code outcome.
    panels = [t for t in s.tables if [c.text for c in t.rows[0].cells] == headers]
    require(len(panels)==2,"Table S8 panels")
    any_rows = [[c.text for c in r.cells] for r in panels[0].rows[1:]]
    require(len(main)==3 and len(any_rows)==6,"Table 2/S8A row count")
    for name,*cells in main:
        for i,(a,b) in enumerate(zip(rows[("Full",name)],cells)):
            check_triplet(a,b,f"Table 2 {name} column {i+1}")
    for scope,name,*cells in any_rows:
        key = ("Complete" if scope == "Recognized" else scope,name)
        for i,(a,b) in enumerate(zip(rows[key],cells)):
            check_triplet(a,b,f"S8A {scope} {name} column {i+1}")

    advanced = [[c.text for c in r.cells] for r in panels[1].rows[1:]]
    require(len(advanced)==6,"S8B row count")
    for scope,name,*cells in advanced:
        scope_key = "quality" if scope=="Full" else "complete_demographics"
        item, = [a for a in report["analysis"] if a["scope"]==scope_key
                 and a["outcome"]=="advanced"]
        require(item["requested_bootstraps"]==1999,"S8B bootstrap count")
        row, = [r for r in item["comparisons"] if r["field"]==rd.FIELDS[name]]
        for label,cell in zip(rd.KEYS,cells):
            check_triplet(triple(row[label]),cell,"S8B "+scope+" "+name+" "+label)


def check_four_rules(s, r):
    for change in (False, True):
        labels = (["rule2_minus_rule1","rule3_minus_rule1","rule4_minus_rule1"] if change
                  else ["rule1","rule2","rule3","rule4"])
        heads = (["Comparison","Rule 2 − Rule 1","Rule 3 − Rule 1","Rule 4 − Rule 1"]
                 if change else ["Comparison","Rule 1","Rule 2","Rule 3","Rule 4"])
        tables = [t for t in s.tables if [c.text for c in t.rows[0].cells]==heads]
        require(len(tables)==3,"S14 scope panels")
        for scope,t in zip(("quality","complete_demographics","principal_I63"),tables):
            a=r["analysis"][scope]
            require(a["requested_bootstraps"]==1999,"S14 bootstrap count")
            require(len(t.rows)==4,"S14 row count")
            for row in t.rows[1:]:
                contrast,*cells=[c.text for c in row.cells]
                name=contrast.replace(" − "," minus ")
                for label,cell in zip(labels,cells):
                    item=a["contrasts"][FIELDS[name]].get(label)
                    if cell=="Withheld":
                        require(item is None,"S14 withheld status")
                    else:
                        require(item is not None,"S14 supported status")
                        check_triplet(triple(item),cell,"S14 "+scope+" "+name+" "+label)


def check_modality(s, r):
    require(r["requested_bootstraps"]==1999,"Step100 bootstrap count")
    rows=fig.table(s,["Sample","Contrast","Model","Brain change","Vascular change","Difference"])
    require(len(rows)==18,"S20 row count")
    for scope,contrast,kind,*cells in rows:
        key={"Full":"full","Ethnicity":"recognized_ethnicity",
             "Recognized demographics":"complete_demographics"}[scope]
        for outcome,cell in zip(("brain","vascular","vascular_minus_brain"),cells):
            item=r["analysis"][key]["outcomes"][outcome]["contrasts"][FIELDS[contrast]][kind.lower()]
            check_triplet(triple(item[LABELS[2]]),cell,"S20 "+scope+" "+contrast+" "+kind+" "+outcome)


def check_vocabulary(s, r):
    require(r["requested_bootstraps"]==1999,"Step101D bootstrap count")
    rows=fig.table(s,["Outcome","Rule 1","Rule 2"])
    keys=("any_CPT","any_core","any_head","brain_CPT","brain_core","brain_head","vascular_CPT","vascular_expanded")
    require(len(rows)==len(keys),"S21 row count")
    for row,key in zip(rows,keys):
        for rule,cell in zip(("rule1","rule2"),row[1:]):
            item=r["capture"]["full"]["rules"][rule]["capture"][key]
            equal_display(item["pct"],cell.rstrip("%"),"S21 "+key+" "+rule)
    rows=fig.table(s,["Sample","Rule","Contrast","CPT RD","Expanded RD","Change"])
    require(len(rows)==12,"S22 row count")
    for scope,rule,contrast,*cells in rows:
        item=r["vocabulary_contrasts"][TRAIN[scope]]["rule"+rule]["any_CPT_to_any_head"]["contrasts"][FIELDS[contrast]]["adjusted"]
        for label,cell in zip(("baseline_RD_pp","expanded_RD_pp","expansion_change_pp"),cells):
            check_triplet(triple(item[label]),cell,"S22 "+scope+" "+rule+" "+contrast+" "+label)
    rows=fig.table(s,["Treatment code definition","Patients","Rule 1","Rule 4"])
    keys={"CPT 61645":"CPT_index","PCS extirpation":"PCS_index","Both systems":"both_index","Either system":"either_index"}
    require(len(rows)==len(keys),"S23 row count")
    for label,n,*cells in rows:
        item=r["reperfusion_plausibility"][keys[label]]
        require(item["n"]==int(n.replace(",","")),"S23 "+label+" denominator")
        for rule,cell in zip(("rule1","rule4"),cells):
            actual=item["rules"][rule]["brain_CPT"]["any_recorded"]["pct"]
            require(abs(actual-float(cell.rstrip("%")))<=.05000001,"S23 "+label+" "+rule)


def check_sensitivity(s, reports):
    a = reports["99"]["analysis"]
    crude = reports["97"]
    require(a["requested_bootstraps"]==1999 and crude["requested_bootstraps"]==1999,
            "Step97/99 bootstrap counts")
    rows = fig.table(s, ["Contrast","Recognized categories required",
                         "Crude change","Adjusted change"])
    require(len(rows)==24 and len({(r[0],r[1]) for r in rows})==24,"S18 support")
    for contrast,scope,c,v in rows:
        field, key = FIELDS[contrast],RESTRICTIONS[scope]
        check_triplet(triple(crude["analysis"][key]["comparisons"][field]["crude_RD_pp"][LABELS[2]]),
                      c,f"S18 crude {contrast} {scope}")
        check_triplet(triple(a["restriction"][key][field][LABELS[2]]),
                      v,f"S18 adjusted {contrast} {scope}")
    rows = fig.table(s, ["Fitting sample / model","Target population","Rule 1","Rule 2","Paired change"])
    expected = {(name,target) for name,vs in a["model"].items() for target in vs}
    expected |= {("direct_standardization",t) for t in a["direct"]["direct_standardization"]}
    seen = set()
    for model,target,*cells in rows:
        t = TARGETS[target]
        if model == "Direct standardization":
            k = "direct_standardization"
            item = a["direct"][k][t]
        else:
            sample, variant = model.split(" / ")
            k = TRAIN[sample]+"__"+VARIANTS[variant]
            item = a["model"][k][t]
        require((k,t) not in seen,"S19 duplicate")
        seen.add((k,t))
        for label,cell in zip(LABELS,cells):
            check_triplet(triple(item[label]),cell,f"S19 {model} {target} {label}")
    require(seen==expected,"S19 support coverage")
    sizes = reports["98"]["analysis"]["target_sizes"]
    require(sizes["recognized_ethnicity"]==48711 and sizes["exact_overlap"]==22025
            and sizes["recognized_demographics_exact_overlap"]==19935,
            "Figure 3 standardization denominators")


def check_overlap(s, r):
    require(r["seed"]==20261218 and r["n"]==4320
            and r["adjusted"]["requested"]==1999 and r["adjusted"]["status"]=="ok",
            "Step102 metadata")
    rows = fig.table(s, ["Definition","Recorded capture (%)"])
    require(len(rows)==4,"S25 row count")
    for row,k in zip(rows,WINDOWS):
        equal_display(r["cpt14"][k]["percent"],row[1],"S25 "+k)
        equal_display(100*r["cpt14"][k]["n_with_code"]/r["n"],row[1],"S25 count "+k)
    rows = fig.table(s, ["Contrast","Rule 1","Rule 2","Paired change"])
    require(len(rows)==3,"S26 row count")
    for contrast,*cells in rows:
        item = r["adjusted"]["contrasts_pp"][FIELDS[contrast]]
        for label,cell in zip(LABELS,cells):
            val = item[label]
            check_triplet((val["estimate"],*val["ci95"]),cell,"S26 "+contrast+" "+label)


def digest(p):
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def compare_embedded(m,s,out):
    names=("Figure1_encounter_capture.png","Figure2_demographic_contrasts.png",
           "Figure3_robustness.png","FigureS1_modality.png","FigureS2_temporal_matching.png")
    require(len(m.inline_shapes)==3 and len(s.inline_shapes)==2,
            "Unexpected v1.28 embedded figure count")
    result={}
    for doc,sh,name in zip((m,m,m,s,s),[*m.inline_shapes,*s.inline_shapes],names):
        rel=sh._inline.xpath(".//a:blip")[0].get(qn("r:embed"))
        original=doc.part.related_parts[rel].blob
        regenerated=(out/name).read_bytes()
        if original==regenerated:
            status="byte_identical"
        else:
            with Image.open(BytesIO(original)) as a, Image.open(BytesIO(regenerated)) as b:
                status=("pixel_identical" if a.size==b.size and
                        np.array_equal(np.asarray(a.convert("RGBA")),np.asarray(b.convert("RGBA")))
                        else "visual_review_required")
        result[name]=status
    return result


def safe_path(p):
    require(not any(q.is_symlink() for q in (p,*p.parents)), "Symlinks not allowed")
    require(PRIVATE.resolve() in p.resolve().parents,"Expected private results path")


def run(args):
    os.umask(0o077)
    require(args.manuscript.is_file(), "Clean manuscript DOCX not found; supply its actual local path")
    require(args.supplement.is_file(), "Clean supplement DOCX not found; supply its actual local path")
    out = args.out.absolute()
    safe_path(out)
    require(not out.exists(),"Output must be a new directory")
    paths = {k: PRIVATE/entry[0] for k,entry in FILES.items()}
    reports = {}
    for k,path in paths.items():
        safe_path(path)
        require(path.is_file(),"Missing frozen Step"+k)
        obj = json.loads(path.read_text())
        require(obj["stage"]==FILES[k][1],"Wrong frozen Step"+k)
        reports[k]=obj
    for k,flag in (("91","step88_reconciliation"),("97","step68_step91_step92_reconciliation"),
                   ("98","step92_reconciliation"),("99","step92_step98_reconciliation"),
                   ("100","step91_step92_step93_reconciliation"),("101D","step101c_reconciliation")):
        require(reports[k][flag]=="PASS","Step"+k+" reconciliation")
    m,s=Document(args.manuscript),Document(args.supplement)
    check_capture(m,reports)
    print("Table 1 / Step68 and Step91: PASS")
    rows=rd.read_step88(paths["88"])
    check_rd(m,s,rows,reports["88"])
    print("Table 2 and S8A/B / Step88: PASS")
    check_four_rules(s,reports["91"])
    print("S14 / Step91: PASS")
    data=mod.get_data(reports["68"])
    mod.verify_supplement(data,args.supplement)
    check_s4(s,reports["68"])
    print("S4 / Step68: PASS")
    check_sensitivity(s,reports)
    print("S18 and S19 / Step97, Step98 and Step99: PASS")
    check_modality(s,reports["100"])
    print("S20 / Step100: PASS")
    check_vocabulary(s,reports["101D"])
    print("S21–S23 / Step101D: PASS")
    check_overlap(s,reports["102"])
    print("S25 and S26 / Step102: PASS")
    # Reconciled display precision reproduces the published figure geometry.
    # The Diamond panel remains archival: no original analysis rerun.
    out.mkdir(parents=True,mode=0o700)
    with plt.rc_context({"font.size":10,"pdf.fonttype":42}):
        fig.capture(m,out)
        fig.forest(s,out)
        fig.temporal(s,out)
    with plt.rc_context():
        rd.draw(rows,out/"Figure2_demographic_contrasts")
    with plt.rc_context():
        mod.draw(data,out/"FigureS1_modality.png",publication=True)
    # Original S1 renderer is PNG only. Preserve the original renderer.
    figures=sorted(p for p in out.iterdir() if p.is_file())
    require(len(list(out.glob("*.png")))==5,"Five figure PNGs expected")
    comparison=compare_embedded(m,s,out)
    for name,status in comparison.items():
        print(name+": "+status)
    commit=subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"],text=True).strip()
    receipt={
        "scope":"v1.28 figure inputs and selected tables; not full manuscript certification",
        "commit":commit,"python":sys.version,"platform":platform.platform(),
        "packages":{x:importlib.metadata.version(x) for x in
                    ("numpy","matplotlib","python-docx","pandas","statsmodels","scipy","pyarrow")},
        "document_sha256":{"manuscript":digest(args.manuscript),"supplement":digest(args.supplement)},
        "frozen_report_sha256":{k:digest(p) for k,p in paths.items()},
        "figure_sha256":{p.name:digest(p) for p in figures},
        "embedded_image_comparison":comparison,
        "coverage":["Table 1","Table 2","S4","S8A/B","S14","S18","S19","S20","S21","S22","S23","S25","S26"],
        "diamond":"S27 archived values and arithmetic only; no independent source reconciliation",
        "unverified":"other tables, visual equivalence for nonmatching renders, disclosure rights",
    }
    (out/"reproduction_receipt_LOCAL_ONLY.json").write_text(json.dumps(receipt,indent=2)+"\n")
    (out/"environment_freeze_LOCAL_ONLY.txt").write_text(subprocess.check_output(
        [sys.executable,"-m","pip","freeze","--all"],text=True))
    print("Five figures rendered: PASS")
    print("Diamond S27: archival arithmetic only; independent validation not performed")
    print("Private receipt written; do not share raw reports or receipt without review.")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manuscript",type=Path,required=True)
    p.add_argument("--supplement",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--acknowledge",choices=[ACK],required=True)
    args=p.parse_args()
    try:
        run(args)
    except Exception as e:
        # Avoid printing potentially sensitive aggregate values from dependency errors.
        detail = str(e) if isinstance(e, CheckError) else type(e).__name__
        print("Reproduction FAILED:",detail,file=sys.stderr)
        raise SystemExit(1) from None


if __name__=="__main__":
    main()
