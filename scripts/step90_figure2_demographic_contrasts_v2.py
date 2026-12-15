#!/usr/bin/env python3
"""Render Figure 2 v2 (population label only) directly from the existing private Step88 aggregate JSON.

No Word input, model refits, or patient-level access. Keep outputs local.
"""
import argparse
import json
import math
import os
from pathlib import Path

SCOPES = {"Full": "quality", "Complete": "complete_demographics"}
FIELDS = {"Female vs male": "sex", "Black vs White": "race",
          "Hispanic vs non-Hispanic": "ethnicity"}
KEYS = ("rule1_RD_pp", "rule2_RD_pp", "change_RD_pp")
ACK = "I_CONFIRM_INTERNAL_REVIEW_ONLY"
PRIVATE = Path(__file__).resolve().parents[1] / "results/phase1/full_reconstruction_private"
SOURCE = PRIVATE / "step88_paired_demographics_private/paired_rule_contrasts_1999_LOCAL_ONLY.json"
OUTPUT = PRIVATE / "Figure2_v2"
LEVELS = {
    "sex": ("MALE", "FEMALE"),
    "race": ("WHITE", "BLACK_AFRICAN_AMERICAN"),
    "ethnicity": ("NOT_HISPANIC_LATINO", "HISPANIC_LATINO"),
}

def read_step88(path):
    obj = json.loads(Path(path).read_text(encoding="utf-8"))
    if obj.get("stage") != "STEP88_PAIRED_DEMOGRAPHIC_RULE_COMPARISONS_PRIVATE":
        raise ValueError("Wrong Step88 report")
    rows = {}
    for scope, source_scope in SCOPES.items():
        analysis, = [a for a in obj["analysis"]
                     if a["scope"] == source_scope and a["outcome"] == "any"]
        if (analysis["requested_bootstraps"] != 1999
                or not 1899 <= analysis["valid_bootstraps"] <= 1999
                or analysis["cohort_n"] != {"Full": 64721, "Complete": 44110}[scope]
                or analysis["confidence_intervals"] !=
                "percentile_95pct_patient_independence_working_model"):
            raise ValueError(f"Unexpected Step88 metadata for {scope}: "
                             f"requested_bootstraps={analysis['requested_bootstraps']}, "
                             f"valid_bootstraps={analysis['valid_bootstraps']}, "
                             f"cohort_n={analysis['cohort_n']}, "
                             f"confidence_intervals={analysis['confidence_intervals']}")
        for contrast, field in FIELDS.items():
            row, = [r for r in analysis["comparisons"] if r["field"] == field]
            if (row["reference"], row["target"]) != LEVELS[field]:
                raise ValueError("Unexpected contrast direction")
            triplets = []
            for key in KEYS:
                e, lo, hi = (float(row[key][k]) for k in ("estimate", "ci_low", "ci_high"))
                if not all(math.isfinite(v) for v in (e, lo, hi)) or not lo <= e <= hi:
                    raise ValueError("Invalid estimate or confidence interval")
                triplets.append((e, lo, hi))
            if not math.isclose(triplets[1][0] - triplets[0][0], triplets[2][0],
                                rel_tol=0, abs_tol=1e-8):
                raise ValueError("Paired change does not reconcile")
            rows[(scope, contrast)] = triplets
    return rows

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
    labels = [f"{c}\n{s}" if s=="Full" else "Recognized" for s,c in order]
    a.set_yticks(ys, labels)
    a.set_ylim(6.65,-.65)
    for ax, indices in ((a, (0, 1)), (b, (2,))):
        lo = min(0, *(v[i][1] for v in rows.values() for i in indices))
        hi = max(0, *(v[i][2] for v in rows.values() for i in indices))
        pad = max(.5, .06 * (hi - lo))
        ax.set_xlim(lo-pad, hi+pad)
        from matplotlib.ticker import MaxNLocator
        ax.xaxis.set_major_locator(MaxNLocator(nbins=5, integer=True))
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
        target = out.with_suffix("."+ext)
        fig.savefig(target,dpi=400,facecolor="white")
        os.chmod(target, 0o600)
    plt.close(fig)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--step88", type=Path, default=SOURCE)
    p.add_argument("--output", type=Path, default=OUTPUT)
    p.add_argument("--acknowledge", required=True)
    args = p.parse_args()
    if args.acknowledge != ACK:
        p.error("Internal review acknowledgement required")
    private = PRIVATE.resolve()
    source = args.step88.expanduser()
    out = args.output.expanduser()
    if any(p.is_symlink() for p in (source, *source.parents, out, *out.parents)):
        p.error("Symlinked paths are not permitted")
    if private not in source.resolve().parents or not source.is_file():
        p.error("Step88 aggregate must exist within private results")
    if private not in out.resolve().parents:
        p.error("Output must be within private results")
    if any(out.with_suffix("." + ext).exists() or out.with_suffix("." + ext).is_symlink()
           for ext in ("png", "pdf", "svg")):
        p.error("Refusing to overwrite an existing figure")
    rows = read_step88(source)
    out.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    draw(rows, out)
    print("Figure 2 generated directly from Step88 aggregate")
    print("Cohort, contrast direction and paired-change checks: PASS")
    for ext in ("png", "pdf", "svg"):
        print(out.with_suffix("." + ext))
    print("Internal review only; disclosure approval required before sharing.")

if __name__ == "__main__":
    main()
