"""Plot Figure 3 from an existing Step99 b1999 report or its formatted console export.

Run locally: python scripts/figure3_step99.py REPORT --out PRIVATE_DIRECTORY
No source data or model fitting. Keep both outputs private pending disclosure review.
"""
import argparse
import json
import math
import re
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

RESTRICTIONS = ("full", "recognized_sex", "recognized_race", "recognized_ethnicity",
                "recognized_sex_and_race", "recognized_sex_and_ethnicity",
                "recognized_race_and_ethnicity", "complete_demographics")
MODELS = ("additive", "ethnicity_interactions", "recording_interactions",
          "combined_interactions")
TARGET = "recognized_ethnicity"


def read_report(path):
    raw = path.read_text(encoding="utf-8")
    if raw.lstrip().startswith("{"):
        a = json.loads(raw)["analysis"]
        if a["requested_bootstraps"] != 1999:
            raise ValueError("Expected Step99 b1999")
        return a
    # Accept the two-decimal Step99 printout. Never subtract rounded rule estimates.
    a = {}
    for section in ("restriction", "model"):
        block = raw.split(f"=== {section.upper()} ===")
        if len(block) != 2:
            raise ValueError("Expected one export per section")
        a[section] = {}
        for row in block[1].split("===")[0].strip().split("\n\n"):
            header, valid, status, _, _, change = row.strip().splitlines()
            name, target = header.split(" | ")
            results = a[section].setdefault(name, {})
            if target in results or not valid.endswith("/1999"):
                raise ValueError("Duplicate row or unexpected bootstrap count")
            values = list(map(float, re.findall(r"[+-]\d+\.\d+", change)))
            if not change.strip().startswith("Change:") or len(values) != (1 if "CI withheld" in change else 3):
                raise ValueError("Invalid paired change")
            results[target] = dict(valid_bootstraps=int(valid.split(":")[1].split("/")[0]),
                                   status=status.split(":")[1].strip(),
                                   rule2_minus_rule1=dict(zip(("estimate", "ci_low", "ci_high"), values)))
    return a


def points(a):
    keys = [("restriction", key, "ethnicity") for key in RESTRICTIONS]
    keys += [("model", sample + "__" + model, TARGET)
             for sample in ("full", TARGET) for model in MODELS]
    keys.append(("model", TARGET + "__separate_P_held", TARGET))
    output = []
    for section, key, target in keys:
        row = a[section][key][target]
        d = row["rule2_minus_rule1"]
        x, lo, hi = d["estimate"], d.get("ci_low"), d.get("ci_high")
        valid = row["valid_bootstraps"]
        if key.endswith("__separate_P_held"):
            if not (row["status"] == "insufficient_valid_bootstraps" and
                    0 <= valid < 0.95 * 1999 and lo is None and hi is None):
                raise ValueError("Review stratified model support")
        elif row["status"] != "ok" or valid != 1999 or not (0 <= lo <= x <= hi <= 8):
            raise ValueError("Review model support or plot limits")
        if not math.isfinite(x) or not 0 <= x <= 8:
            raise ValueError("Estimate outside plot")
        output.append((x, lo, hi))
    return output


def plot(rows, out):
    out.mkdir(exist_ok=True, parents=True)
    plt.rcParams.update({"font.size": 10, "pdf.fonttype": 42})
    fig = plt.figure(figsize=(8.2, 7.45))
    labels = ["None (full cohort)", "Sex", "Race", "Ethnicity", "Sex and race",
              "Sex and ethnicity", "Race and ethnicity", "All three"]
    models = ["Additive", "Ethnicity interactions", "Recording interactions", "Combined interactions"]
    labels += models * 2 + ["Separate strata"]
    y = list(range(8)) + list(range(11, 15)) + list(range(16, 21))
    ax = fig.add_axes([.351, .093, .345, .855])
    ax.set(xlim=(-.1, 8.1), ylim=(20.7, -1.65), xticks=range(0, 9, 2), yticks=[])
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0)
    ax.set_xlabel("Paired change (percentage points)", labelpad=6)
    for start, end in [(-.43, 7.43), (10.57, 14.43), (15.57, 20.43)]:
        for x in range(0, 9, 2):
            ax.plot([x, x], [start, end], color="#566678" if x == 0 else "#dce3e7",
                    lw=.8, ls="--" if x == 0 else "-", zorder=0)
    def label(x, h, s, **kw):
        ax.text(x, h, s, transform=ax.get_yaxis_transform(), va="center", **kw)
    for h, title in [(-1.15, "A   Required demographic fields"), (8.72, "B   Models with a common target population")]:
        label(-.95, h, title, weight="bold", fontsize=11.5)
        label(1.83, h, "Change (95% CI)", ha="right", weight="bold")
    for h, s in [(9.98, "Fitted in the full cohort"), (15.05, "Fitted in patients with recognized ethnicity")]:
        label(-.95, h, s, weight="bold", color="#34465c")
    for i, (h, name, (x, lo, hi)) in enumerate(zip(y, labels, rows)):
        c = "#156b72" if i < 8 else "#314f8a"
        label(-.91, h, name)
        if lo is None:
            ax.plot(x, h, "D", mfc="white", mec=c, ms=5)
            value = f"+{x:.2f} (CI withheld)"
        else:
            ax.plot([lo, hi], [h, h], color=c, lw=1.65)
            ax.plot(x, h, "o", color=c, ms=5.7)
            value = f"+{x:.2f} ({lo:.2f} to {hi:.2f})"
        label(1.83, h, value, ha="right")
    for suffix in ("pdf", "png"):
        fig.savefig(out / ("Figure3_step99." + suffix), dpi=400, bbox_inches="tight", pad_inches=.08)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    plot(points(read_report(args.report)), args.out)
