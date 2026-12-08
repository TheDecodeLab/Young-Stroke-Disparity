#!/usr/bin/env python3
"""Render Figure 2 from the actual aggregate estimates in Supplement Table S8A.

No model refits or patient-level access. Optionally reconcile the displayed
estimates to the private Step88 JSON before plotting. Keep outputs local.
"""
import argparse
import json
import re
from pathlib import Path

SCOPES = {"Full": "quality", "Complete": "complete_demographics"}
FIELDS = {"Female vs male": "sex", "Black vs White": "race",
          "Hispanic vs non-Hispanic": "ethnicity"}
KEYS = ("rule1_RD_pp", "rule2_RD_pp", "change_RD_pp")
ACK = "I_CONFIRM_INTERNAL_REVIEW_ONLY"

def read_s8(path):
    from docx import Document
    d = Document(path)
    tables = [t for t in d.tables if len(t.columns) == 5
              and t.cell(0, 0).text == "Model sample"
              and "Paired change" in t.cell(0, 4).text]
    if len(tables) != 2:
        raise ValueError("Expected S8 panels A and B")
    rows = {}
    for row in tables[0].rows[1:]:
        scope, contrast, *values = [c.text.strip() for c in row.cells]
        key = (scope, contrast)
        if key in rows or scope not in SCOPES or contrast not in FIELDS:
            raise ValueError("Unexpected S8A row")
        triplets = []
        for value in values:
            nums = tuple(map(float, re.findall(r"[+-]?[0-9]+(?:\.[0-9]+)?", value.replace("−", "-"))))
            if len(nums) != 3 or not nums[1] <= nums[0] <= nums[2]:
                raise ValueError("Malformed estimate or CI")
            triplets.append(nums)
        if abs(triplets[1][0] - triplets[0][0] - triplets[2][0]) > 0.021:
            raise ValueError("Paired change does not reconcile")
        rows[key] = triplets
    if set(rows) != {(s, c) for s in SCOPES for c in FIELDS}:
        raise ValueError("Incomplete S8A")
    return rows

def verify_step88(rows, path):
    obj = json.loads(Path(path).read_text())
    if obj.get("stage") != "STEP88_PAIRED_DEMOGRAPHIC_RULE_COMPARISONS_PRIVATE":
        raise ValueError("Wrong Step88 report")
    for (scope, contrast), values in rows.items():
        analysis, = [a for a in obj["analysis"] if a["scope"] == SCOPES[scope] and a["outcome"] == "any"]
        if analysis["requested_bootstraps"] != 1999 or analysis["cohort_n"] != {"Full": 64721, "Complete": 44110}[scope]:
            raise ValueError("Unexpected bootstrap or cohort")
        row, = [r for r in analysis["comparisons"] if r["field"] == FIELDS[contrast]]
        for key, displayed in zip(KEYS, values):
            if any(abs(row[key][k] - v) > 0.00501 for k, v in zip(("estimate", "ci_low", "ci_high"), displayed)):
                raise ValueError("Step88 and S8A disagree")

def draw(rows, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "pdf.fonttype": 42, "svg.fonttype": "none"})
    fig, (a, b) = plt.subplots(1, 2, figsize=(7.2, 3.7), sharey=True, gridspec_kw={"width_ratios": [1.35, 1]})
    order = [(s, c) for c in FIELDS for s in SCOPES]
    ys = [0, 1, 2.5, 3.5, 5, 6]
    dark, blue = "#293136", "#086998"
    def mark(ax, y, vals, color, marker, filled):
        e, lo, hi = vals
        ax.errorbar(e, y, xerr=[[e-lo], [hi-e]], fmt=marker, color=color,
                    markerfacecolor=color if filled else "white", markeredgewidth=1.15,
                    markersize=4.8, linewidth=1.15, capsize=2, zorder=3)
    for y, key in zip(ys, order):
        r1, r2, change = rows[key]
        mark(a, y-.14, r1, dark, "o", True)
        mark(a, y+.14, r2, blue, "s", False)
        mark(b, y, change, dark if key[0]=="Full" else blue,
             "D" if key[0]=="Full" else "d", key[0]=="Full")
    labels = [f"{c}\n{s}" if s=="Full" else "Complete" for s,c in order]
    a.set_yticks(ys, labels)
    a.set_ylim(6.65,-.65)
    a.set_xlim(-10,8)
    a.set_xticks([-10,-5,0,5])
    b.set_xlim(-5,8)
    b.set_xticks([-4,0,4,8])
    for ax in (a,b):
        ax.axvline(0,color="#777777",linewidth=.8,linestyle="--",zorder=0)
        for sep in (1.75,4.25):
            ax.axhline(sep,color="#dddddd",linewidth=.65,zorder=0)
        ax.tick_params(axis="y",length=0)
        for side in ("top","right","left"):
            ax.spines[side].set_visible(False)
    a.set_title("A  Adjusted differences", loc="left", fontweight="bold")
    b.set_title("B  Paired change", loc="left", fontweight="bold")
    a.set_xlabel("Risk difference (pp)")
    b.set_xlabel("Rule 2 minus Rule 1 (pp)")
    fig.legend(handles=[Line2D([],[],marker="o",color=dark,linestyle="none",label="Rule 1: admission only"),
                        Line2D([],[],marker="s",color=blue,markerfacecolor="white",linestyle="none",label="Rule 2: expanded same-day")],
               loc="lower center",ncol=2,frameon=False,fontsize=8)
    fig.subplots_adjust(left=.30,right=.98,bottom=.23,top=.88,wspace=.20)
    for ext in ("png","pdf","svg"):
        fig.savefig(out.with_suffix("."+ext),dpi=400,facecolor="white")
    plt.close(fig)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--supplement",type=Path,required=True)
    p.add_argument("--step88",type=Path)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--acknowledge",required=True)
    args=p.parse_args()
    if args.acknowledge!=ACK:
        p.error("Internal review acknowledgement required")
    private=(Path(__file__).resolve().parents[1]/"results/phase1/full_reconstruction_private").resolve()
    out=args.output.resolve()
    if private not in out.parents:
        p.error("Output must be within private results")
    if any(out.with_suffix("."+ext).exists() for ext in ("png","pdf","svg")):
        p.error("Refusing to overwrite an existing figure")
    rows=read_s8(args.supplement)
    if args.step88:
        verify_step88(rows,args.step88)
    out.parent.mkdir(parents=True,exist_ok=True)
    draw(rows,out)
    print("Figure 2 generated from S8A; Step88 reconciliation:", "PASS" if args.step88 else "not requested")

if __name__=="__main__":
    main()
