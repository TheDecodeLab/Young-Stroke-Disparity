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
    fig,ax=plt.subplots(figsize=(7.0,4.5))
    ax.set(xlim=(0,10),ylim=(0,8.5)); ax.axis("off")
    dark="#253444"; blue="#176C95"; neutral="#F1F3F5"; light="#E8F2F6"
    def box(x,y,w,h,title,detail="",fill=neutral,edge=dark):
        ax.add_patch(FancyBboxPatch((x,y),w,h,boxstyle="round,pad=0.06,rounding_size=0.10",
                    facecolor=fill,edgecolor=edge,linewidth=0.9))
        if detail:
            ax.text(x+w/2,y+h*.68,title,ha="center",va="center",weight="bold",fontsize=9,color=dark)
            ax.text(x+w/2,y+h*.30,detail,ha="center",va="center",fontsize=8,color=dark,linespacing=1.2)
        else:
            ax.text(x+w/2,y+h/2,title,ha="center",va="center",weight="bold",fontsize=9,color=dark)
    def arrow(x,y,u,v):
        ax.add_patch(FancyArrowPatch((x,y),(u,v),arrowstyle="-|>",mutation_scale=10,
                     color=dark,linewidth=.9,shrinkA=0,shrinkB=0))
    box(2.7,7.35,4.6,.7,"Healthcare delivery","Clinical reference not available",fill="white")
    arrow(5,7.35,5,6.93)
    box(2.7,6.0,4.6,.90,"EHR documentation and representation","Procedure and encounter records | Demographic labels")
    arrow(3.7,6.0,2.5,5.45);arrow(6.3,6.0,7.5,5.45)
    box(.15,4.15,4.7,1.28,"Outcome ascertainment",
        f"Same {n:,} patients\nRule 1 vs Rule 2 (admission + other same-day)",fill=light,edge=blue)
    box(5.15,4.15,4.7,1.28,"Population restriction",
        f"Same outcome rule (Rule 2)\nFull ({n:,}) vs complete demographics ({nc:,})",fill=light,edge=blue)
    arrow(2.5,4.15,2.5,3.65);arrow(7.5,4.15,7.5,3.65)
    def signed(v):
        return f"{v:+.2f}".replace("-", "\u2212")
    for x,first,last in ((.15,admission,full),(5.15,full,rest)):
        box(x,2.60,4.7,1.02,"Adjusted ethnicity difference (pp)",
            f"{signed(first)} to {signed(last)}")
    arrow(2.5,2.60,4.15,1.99);arrow(7.5,2.60,5.85,1.99)
    box(2.0,1.03,6.0,.94,"Estimated demographic differences",
        "Report sensitivity to both analytical decisions",fill=light,edge=blue)
    arrow(5,1.03,5,.69)
    ax.text(5,.38,"Validate against clinical records before interpreting differences in care",
            ha="center",va="center",fontsize=8.5,color=dark,weight="bold")
    fig.subplots_adjust(left=.02,right=.98,bottom=.02,top=.98)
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
    dest=[a.output_dir/f"Figure3_v2.{ext}" for ext in ("png","pdf","svg")]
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
