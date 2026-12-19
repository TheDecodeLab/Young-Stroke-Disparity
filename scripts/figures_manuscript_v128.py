"""Render manuscript figures from existing aggregate tables, never source records.

Usage: python scripts/figures_manuscript_v128.py MANUSCRIPT.docx SUPPLEMENT.docx --out PRIVATE_DIR
Inputs: clean v1.27 or subsequent equivalent tables (Table 1, S18, S19, S25, S27).
These tables are the frozen, previously reconciled outputs of the four-rule analysis,
Step99, Step102, and archived Diamond audit. No fitting or extraction is performed.
Outputs remain local pending disclosure review.
"""
import argparse
import re
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from docx import Document
import numpy as np

def table(doc, headers):
    candidates = [t for t in doc.tables if [c.text for c in t.rows[0].cells] == headers]
    if len(candidates) != 1:
        raise ValueError(f"Expected exactly one table with headers {headers}")
    return [[c.text for c in r.cells] for r in candidates[0].rows[1:]]

def value(s):
    vals = list(map(float, re.findall(r"[+-]?\d+\.\d+", s.replace("−", "-"))))
    if len(vals) == 1 and "CI withheld" in s:
        return vals[0], None, None
    if len(vals) != 3 or not vals[1] <= vals[0] <= vals[2]:
        raise ValueError(f"Unrecognized estimate: {s}")
    return tuple(vals)

def save(fig, out, name):
    for ext in ("png", "pdf"):
        fig.savefig(out / f"{name}.{ext}", dpi=400, bbox_inches="tight", pad_inches=.09)
    plt.close(fig)

def capture(m, out):
    rows = table(m, ["Search rule", "Overall n/N (%)", "95% Wilson CI (%)", "Gain vs index only"])
    assert len(rows) == 4
    vals, counts = [], []
    for i, r in enumerate(rows, 1):
        assert r[0].startswith(f"Rule {i}:")
        match = re.fullmatch(r"([\d,]+)/([\d,]+) \((\d+\.\d+)\)", r[1])
        n, N, p = match.groups()
        n, N, p = int(n.replace(",","")), int(N.replace(",","")), float(p)
        assert N == 64721 and abs(100*n/N-p) < .0051
        vals.append(p); counts.append(n)
    fig, (a,b) = plt.subplots(2, 1, figsize=(8.3,5.9), height_ratios=[1.15,1.35], layout="constrained")
    flags=np.array([[1,0,0,0],[1,1,0,0],[1,0,1,0],[1,1,1,1]])
    a.set_title("A   Encounter records included in each search",loc="left",weight="bold")
    a.imshow(flags, cmap=matplotlib.colors.ListedColormap(["#f1f3f5","#cde9eb"]),vmin=0,vmax=1,aspect="auto")
    a.set_xticks(range(4), ["Index admission\n(full stay)","Other encounters\non admission date","Uniquely linked\npreceding ED","Other encounters\n1–2 days before"],fontsize=10)
    a.set_yticks(range(4), [f"Rule {i}" for i in range(1,5)])
    for i in range(4):
        for j in range(4): a.text(j,i,"Included" if flags[i,j] else "—",ha="center",va="center",color="#155e63" if flags[i,j] else "#64748b",fontsize=9)
    a.tick_params(length=0); a.spines[:].set_visible(False)
    b.set_title("B   Patients with at least one recorded imaging code",loc="left",weight="bold")
    b.barh(range(4), vals, color=["#64748b","#087f8c","#64748b","#64748b"],height=.55)
    for i,(p,n) in enumerate(zip(vals,counts)):
        b.text(p+1,i,f"{p:.2f}%  ({n:,})",va="center",fontsize=10)
    b.set(yticks=range(4),yticklabels=[f"Rule {i}" for i in range(1,5)],xlim=(0,100),xlabel=f"Patients with a code (%)  |  Fixed cohort: {N:,}")
    b.invert_yaxis(); b.spines[["top","right","left"]].set_visible(False); b.tick_params(axis="y",length=0)
    save(fig,out,"Figure1_encounter_capture")

def forest(s,out):
    restrictions=table(s,["Contrast","Recognized categories required","Crude change","Adjusted change"])
    models=table(s,["Fitting sample / model","Target population","Rule 1","Rule 2","Paired change"])
    a=[("None (full cohort)" if r[1]=="None" else r[1],value(r[3])) for r in restrictions if r[0]=="Hispanic minus non-Hispanic"]
    assert len(a)==8
    lookup={(r[0],r[1]):value(r[4]) for r in models}
    order=["Additive","Ethnicity interactions","Recording interactions","Combined interactions"]
    groups=[("A   Required demographic fields",a),("B   Common target: recognized ethnicity (n=48,711)",[(f"{'Full fit' if sample=='Full' else 'Ethnicity fit'}: {model}",lookup[(f"{sample} / {model}","Recognized ethnicity")]) for sample in ("Full","Recognized ethnicity") for model in order]+[("Ethnicity fit: separate strata",lookup[("Recognized ethnicity / Separate flag/ambiguity","Recognized ethnicity")])]),("C   Direct standardization: restricted targets",[("Exact overlap (n=22,025)",lookup[("Direct standardization","Exact overlap")]),("Recognized demographics overlap (n=19,935)",lookup[("Direct standardization","Recognized demographics overlap")])])]
    fig,axes=plt.subplots(3,1,figsize=(8.2,7.8),height_ratios=[8,9,2.5],sharex=True)
    fig.subplots_adjust(left=.43,right=.72,top=.94,bottom=.08,hspace=.42)
    for ax,(title,group),color in zip(axes,groups,["#156b72","#314f8a","#815429"]):
        ax.set_title(title,x=-1.42,ha="left",fontsize=11,weight="bold",pad=8)
        ax.axvline(0,ls="--",color="#64748b",lw=.8);ax.set_xlim(-.1,8.1);ax.set_xticks(range(0,9,2));ax.set_ylim(len(group)-.45,-.55)
        ax.set_yticks(range(len(group)),[n for n,_ in group],fontsize=9)
        ax.tick_params(axis="y",length=0); ax.spines[:].set_visible(False); ax.grid(axis="x",color="#e2e8f0",lw=.7)
        for i,(_, (p,lo,hi)) in enumerate(group):
            if lo is None:
                ax.plot(p,i,"D",mfc="white",mec=color,ms=5); label=f"+{p:.2f} (CI withheld)"
            else:
                ax.errorbar(p,i,xerr=[[p-lo],[hi-p]],fmt="o",color=color,ms=5,lw=1.5);label=f"+{p:.2f} ({lo:.2f}, {hi:.2f})"
            ax.text(1.06,i,label,transform=ax.get_yaxis_transform(),va="center",fontsize=9)
    axes[-1].set_xlabel("Paired change (percentage points)")
    save(fig,out,"Figure3_robustness")

def temporal(s,out):
    rows=table(s,["Definition","Recorded capture (%)"])
    rn=[float(r[1]) for r in rows if r[0].startswith("Any eligible encounter")]
    assert len(rn)==2
    rows=table(s,["Window around diagnosis date","Patients with code","Percent"])
    dias=[float(r[2]) for r in rows];assert len(dias)==4
    for r,p in zip(rows,dias): assert abs(100*int(r[1].replace(",",""))/86902-p)<.0051
    fig,axes=plt.subplots(1,2,figsize=(8.1,3.25),sharey=True,layout="constrained")
    for ax, vals, labs, title in [(axes[0],rn,["Admission\ndate","±2 days"],"A   Research Network (n=4,320)"),(axes[1],dias,["Diagnosis\ndate","±1 day","±3 days","±7 days"],"B   Diamond (n=86,902)")]:
        ax.bar(range(len(vals)),vals,color="#087f8c",width=.6)
        for i,p in enumerate(vals): ax.text(i,p+2,f"{p:.2f}",ha="center",fontsize=10)
        ax.set(ylim=(0,100),xticks=range(len(vals)),xticklabels=labs)
        ax.set_title(title,loc="left",fontsize=11,weight="bold")
        ax.spines[["top","right"]].set_visible(False)
    axes[0].set_ylabel("Patients with a code (%)")
    save(fig,out,"FigureS2_temporal_matching")

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("manuscript",type=Path);ap.add_argument("supplement",type=Path);ap.add_argument("--out",type=Path,required=True)
    args=ap.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    plt.rcParams.update({"font.size":10,"pdf.fonttype":42})
    m,s=Document(args.manuscript),Document(args.supplement)
    capture(m,args.out);forest(s,args.out);temporal(s,args.out)
    print("Existing aggregate table reconciliation and figure export: PASS")
if __name__=="__main__":main()
