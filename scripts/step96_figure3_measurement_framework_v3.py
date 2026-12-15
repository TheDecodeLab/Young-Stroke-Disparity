#!/usr/bin/env python3
"""Generate the proposed measurement-robustness framework from local aggregates.

No patient data are read. The figure is a conceptual analytical sequence, not
a causal model or a validated reporting framework. Outputs remain private.
"""
import argparse
import json
from pathlib import Path
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / "results/phase1/full_reconstruction_private"


def load_results(p91, p95):
    for p in (p91,p95):
        if p.is_symlink() or not p.is_file():
            raise ValueError("Missing or symlinked input")
    a=json.loads(p91.read_text())
    b=json.loads(p95.read_text())
    if (a.get("stage")!="STEP91_FOUR_RULE_PRIVATE" or
        a.get("step88_reconciliation")!="PASS" or
        b.get("stage")!="STEP95_MISSINGNESS_UNCERTAINTY_PRIVATE" or
        b.get("step92_reconciliation")!="PASS"):
        raise ValueError("Wrong aggregate stage")
    f=a["analysis"]["quality"]
    c=a["analysis"]["complete_demographics"]
    if f["valid_bootstraps"]!=1999 or c["valid_bootstraps"]!=1999 or b["decomposition"]["valid_bootstraps"]!=1999:
        raise ValueError("Final bootstrap required")
    e=b["decomposition"]["contrasts"]["ethnicity"]
    admission=e["full_model_full_population"]["rule1"]["estimate"]
    full=e["full_model_full_population"]["rule2"]["estimate"]
    rest=e["restricted_model_restricted_population"]["rule2"]["estimate"]
    if (abs(admission-f["contrasts"]["ethnicity"]["rule1"]["estimate"])>1e-6 or
        abs(full-f["contrasts"]["ethnicity"]["rule2"]["estimate"])>1e-6 or
        abs(rest-c["contrasts"]["ethnicity"]["rule2"]["estimate"])>1e-6):
        raise ValueError("Ethnicity reconciliation failed")
    return f["n"],c["n"],admission,full,rest


def draw(values):
    n,nc,admission,full,rest=values
    plt.rcParams.update({"font.family":"DejaVu Sans","font.size":9,
                         "pdf.fonttype":42,"svg.fonttype":"none"})
    fig,ax=plt.subplots(figsize=(7.2,4.8))
    ax.set(xlim=(0,14),ylim=(0,10)); ax.axis("off")
    dark="#253444"; blue="#176C95"; neutral="#F1F3F5"; light="#E8F2F6"
    def box(x,y,w,h,fill=neutral,edge=dark):
        ax.add_patch(FancyBboxPatch((x,y),w,h,
            boxstyle="round,pad=0.04,rounding_size=0.10",
            facecolor=fill,edgecolor=edge,linewidth=.8))
    def label(x,y,t,size=8.5,weight="normal",ha="left",color=dark):
        ax.text(x,y,t,ha=ha,va="center",fontsize=size,
                weight=weight,color=color,linespacing=1.2)
    def signed(v):
        return f"{v:+.2f}".replace("-", "\u2212")
    label(.1,9.65,"A  Proposed assessment framework",9.5,"bold")
    label(7.2,9.65,"B  Stroke neuroimaging example",9.5,"bold")
    steps=(
        ("Understand the clinical pathway","Identify documentation sources"),
        ("Evaluate data representation","Encounters, procedures and demographics"),
        ("Prespecify plausible outcome rules","Define alternative ascertainment rules"),
        ("Quantify sensitivity to outcome rules","Compare estimates in the same patients"),
        ("Assess population and model sensitivity","Examine demographic restrictions"),
        ("Validate measures independently","Use clinical reference data when available"),
        ("Communicate uncertainty","Report sensitivity, assumptions and limits"),
    )
    for i,(title,detail) in enumerate(steps):
        y=8.3-i*1.28
        box(.1,y,6.45,1.03,light if i in (3,4) else neutral,
            blue if i in (3,4) else dark)
        label(.36,y+.52,str(i+1),10,"bold",color=blue)
        label(.85,y+.70,title,8.5,"bold")
        label(.85,y+.30,detail,7.8)
        if i<6:
            ax.add_patch(FancyArrowPatch((3.3,y-.04),(3.3,y-.20),
                arrowstyle="-|>",mutation_scale=7,color=dark,linewidth=.7))
    ax.plot([6.88,6.88],[.25,9.35],color="#CDD2D6",lw=.7)
    box(7.2,8.1,6.65,1.13,fill="white")
    label(10.525,8.83,f"{n:,} patients with stroke-coded admissions",8.5,"bold","center")
    label(10.525,8.40,"Hispanic minus non-Hispanic: adjusted risk difference (pp)",7.6,ha="center")
    def comparison(y,title,subtitle,left,right,vleft,vright):
        box(7.2,y,6.65,2.63,light,blue)
        label(7.48,y+2.25,title,9,"bold")
        label(7.48,y+1.79,subtitle,7.8)
        label(8.87,y+1.15,left,7.8,ha="center")
        label(12.18,y+1.15,right,7.8,ha="center")
        label(8.87,y+.42,signed(vleft),13,"bold","center")
        label(12.18,y+.42,signed(vright),13,"bold","center")
        ax.add_patch(FancyArrowPatch((9.62,y+.45),(11.43,y+.45),
            arrowstyle="-|>",mutation_scale=11,color=blue,linewidth=1.1))
    comparison(5.14,"Outcome ascertainment (step 4)","Same patients, different encounter search rules",
               "Admission only\n(Rule 1)","Admission + other\nsame-day (Rule 2)",admission,full)
    comparison(2.22,"Population restriction (step 5)","Same outcome rule (Rule 2), different populations",
               f"Full cohort\n(n={n:,})",f"Recognized categories\n(n={nc:,})",full,rest)
    box(7.2,.25,6.65,1.60,fill="white")
    label(10.525,1.38,"Both decisions changed the direction of the point estimate",8.0,"bold","center")
    label(10.525,.76,"Independent clinical validation was unavailable.\nSensitivity does not establish differences in care.",7.8,ha="center")
    fig.subplots_adjust(left=.015,right=.985,bottom=.025,top=.985)
    return fig


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--step91",type=Path,default=PRIVATE/"step91_four_rule_private/four_rule_b1999_LOCAL_ONLY.json")
    p.add_argument("--step95",type=Path,default=PRIVATE/"step95_missingness_uncertainty_private/missingness_b1999_LOCAL_ONLY.json")
    p.add_argument("--output-dir",type=Path,default=PRIVATE/"step96_figures_private")
    p.add_argument("--acknowledge",required=True)
    a=p.parse_args()
    if a.acknowledge!="I_CONFIRM_INTERNAL_REVIEW_ONLY":
        p.error("Internal-only acknowledgement required")
    root=PRIVATE.resolve()
    for path in (a.step91,a.step95,a.output_dir):
        if root not in path.resolve().parents or path.is_symlink():
            p.error("All inputs and outputs must remain in private results")
    values=load_results(a.step91,a.step95)
    a.output_dir.mkdir(parents=True,exist_ok=True,mode=0o700)
    os.chmod(a.output_dir,0o700)
    dest=[a.output_dir/f"Figure3_v3.{ext}" for ext in ("png","pdf","svg")]
    if any(p.exists() or p.is_symlink() for p in dest):
        raise FileExistsError("Refusing to overwrite existing figure")
    fig=draw(values)
    for path in dest:
        fig.savefig(path,dpi=400,facecolor="white")
        os.chmod(path,0o600)
    plt.close(fig)
    print("Step96 aggregate reconciliation: PASS")
    print("Private figure files:",a.output_dir)


if __name__=="__main__":
    main()
