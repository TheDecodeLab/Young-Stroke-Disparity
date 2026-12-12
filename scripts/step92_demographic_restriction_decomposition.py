#!/usr/bin/env python3
"""Local-only descriptive decomposition of demographic restriction sensitivity.

Uses Step91 grouped joint flags, no new raw data scan. For each demographic
restriction, compare (1) the full model standardized to the full population,
(2) the same full model standardized to the restricted population, and
(3) the restricted model standardized to the restricted population.
Components are model-based, order-dependent descriptions, not causal effects
or estimates of true misclassification. Point estimates only at this stage.
"""
from __future__ import annotations
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import numpy as np
from patsy import dmatrix, build_design_matrices
from scipy.special import expit

try:
    from scripts import step88_paired_demographic_rule_contrasts as s88
    from scripts import step91_four_rule_sensitivity as s91
except ModuleNotFoundError:
    import step88_paired_demographic_rule_contrasts as s88
    import step91_four_rule_sensitivity as s91

DEMOGRAPHICS = ("sex", "race", "ethnicity")
RESTRICTIONS = {
    "full": (),
    "recognized_sex": ("sex",),
    "recognized_race": ("race",),
    "recognized_ethnicity": ("ethnicity",),
    "recognized_sex_and_race": ("sex", "race"),
    "recognized_sex_and_ethnicity": ("sex", "ethnicity"),
    "recognized_race_and_ethnicity": ("race", "ethnicity"),
    "complete_demographics": DEMOGRAPHICS,
}
RULES = ("rule1", "rule2")
SOURCE = s88.PRIVATE_ROOT / "step91_four_rule_private/four_rule_b1999_LOCAL_ONLY.json"
OUTPUT = s88.PRIVATE_ROOT / "step92_demographic_restriction_private/restriction_decomposition_LOCAL_ONLY.json"


def mask_for(x, fields):
    if not fields:
        return np.ones(len(x), dtype=bool)
    return (~x[list(fields)].isin(s91.MISSING).any(axis=1)).to_numpy()


def components(full, reweighted, refit):
    """A fixed-order decomposition, on the percentage-point scale."""
    full, reweighted, refit = map(lambda a: np.asarray(a, dtype=float),
                                  (full, reweighted, refit))
    if not all(np.isfinite(a).all() for a in (full, reweighted, refit)):
        raise ValueError("Non-finite standardized differences")
    standardization = reweighted - full
    refitting = refit - reweighted
    total = refit - full
    if not np.allclose(standardization + refitting, total, atol=1e-9):
        raise ValueError("Decomposition failed")
    return {
        "full_model_full_population": full,
        "full_model_restricted_population": reweighted,
        "restricted_model_restricted_population": refit,
        "standardization_component": standardization,
        "refitting_component": refitting,
        "total_difference": total,
    }


def fit(x, joint):
    n = joint.sum(axis=1)
    k = joint @ s91.STATES
    terms = [f"C({c})" for c in (*DEMOGRAPHICS, "year", "age_band")
             if x[c].nunique() > 1]
    terms += [c for c in ("P", "held") if x[c].nunique() > 1]
    design = dmatrix("+".join(terms) or "1", x, return_type="dataframe")
    X = design.to_numpy(float)
    if np.linalg.matrix_rank(X) != X.shape[1]:
        raise ValueError("Rank-deficient restriction design")
    return design.design_info, [s88.fit_grouped(X, n, k[:, i]) for i in (0, 1)]


def standardized(model, x, joint, field, reference, target):
    info, beta = model
    n = joint.sum(axis=1)
    mats = []
    for level in (reference, target):
        cf = x.copy()
        cf[field] = level
        mats.append(np.asarray(build_design_matrices([info], cf)[0], dtype=float))
    return np.asarray([100 * float(n @ (expit(mats[1] @ b) -
                                       expit(mats[0] @ b)) / n.sum()) for b in beta])


def labeled(a):
    return dict(zip((*RULES, "rule2_minus_rule1"),
                    map(float, (*a, a[1]-a[0]))))


def analyze(x, joint, prior):
    full_model = fit(x, joint)
    full = {}
    for f, r, a in s88.COMPARISONS:
        if not s91.supported(x, joint, f, r, a):
            raise ValueError("Previously supported full contrast failed")
        full[f] = standardized(full_model, x, joint, f, r, a)
    results = {}
    for name, fields in RESTRICTIONS.items():
        mask = mask_for(x, fields)
        sub = x.loc[mask].reset_index(drop=True)
        jj = joint[mask]
        n = int(jj.sum())
        if n < 100:
            results[name] = {"status": "insufficient_population"}
            continue
        support = [(f,r,a) for f,r,a in s88.COMPARISONS
                   if s91.supported(sub, jj, f, r, a)]
        if not support:
            results[name] = {"status": "no_supported_contrasts"}
            continue
        try:
            restricted_model = full_model if name == "full" else fit(sub, jj)
        except (ValueError, RuntimeError, np.linalg.LinAlgError):
            if name in ("full", "complete_demographics"):
                raise
            results[name] = {"status": "model_fit_failed"}
            continue
        out = {}
        for f,r,a in support:
            reweighted = standardized(full_model, sub, jj, f, r, a)
            refit = standardized(restricted_model, sub, jj, f, r, a)
            out[f] = {key: labeled(val) for key,val in
                      components(full[f], reweighted, refit).items()}
        results[name] = {"status": "ok", "n": n,
                         "restriction_fields": list(fields),
                         "contrasts": out,
                         "withheld": [f for f,_,_ in s88.COMPARISONS if f not in out]}
    for name, scope in (("full", "quality"), ("complete_demographics", "complete_demographics")):
        old = prior["analysis"][scope]
        new = results[name]
        if old["n"] != new["n"] or old["valid_bootstraps"] != 1999:
            raise ValueError("Step91 scope metadata mismatch")
        for f, old_result in old["contrasts"].items():
            if f not in new["contrasts"]:
                raise ValueError("Missing previously supported contrast")
            rd = new["contrasts"][f]["restricted_model_restricted_population"]
            if any(abs(rd[key] - old_result[key]["estimate"]) > 1e-6 for key in RULES):
                raise ValueError("Step91 standardized point estimates failed reconciliation")
    return results


def load():
    s62,s63,s64,s68,s82 = s88.dependencies()
    paths = (s62.DB, s63.PRIVATE/s63.DATABASE, s68.PRIVATE/s68.DB)
    if any(q.is_symlink() or not q.is_file() for q in paths):
        raise FileNotFoundError("Missing frozen checkpoint")
    d62,d63,d68 = [q.resolve() for q in paths]
    refpath = s68.PRIVATE/s68.REPORT
    if refpath.is_symlink() or not refpath.is_file():
        raise ValueError("Missing or symlinked Step68 report")
    ref = json.loads(refpath.read_text())
    if ref.get("stage") != s68.POLICY:
        raise ValueError("Wrong Step68 report")
    with closing(sqlite3.connect(d63.as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("ATTACH DATABASE ? AS baseline",(d62.as_uri()+"?mode=ro",))
        db.execute("ATTACH DATABASE ? AS capture",(d68.as_uri()+"?mode=ro",))
        db.execute("PRAGMA query_only=ON")
        s64.verify(db,d62,d63)
        meta = json.loads(db.execute("SELECT v FROM capture.meta WHERE k='frozen'").fetchone()[0])
        if (meta.get("policy") != s68.POLICY or meta.get("s62") != s68._snapshot(d62)
                or meta.get("s63") != s68._snapshot(d63)):
            raise ValueError("Frozen source signature mismatch")
        state = db.execute("SELECT seen,done FROM capture.progress WHERE stage='procedure'").fetchone()
        if not state or state[1] != 1 or state[0] != s82.EXPECTED_PROCEDURE_ROWS:
            raise ValueError("Incomplete source pass")
        x,joint = s91.grouped(db,s68,s82)
    expected = ref["patient_cohort_aggregates"]["COHORT|"+s82.PRIMARY]
    base = int(expected["imp"])
    targets = [base,base+int(expected["new_day0_other"]),base+int(expected["new_ed"]),
               base+int(expected["new_ed_or_pre2_day0"])]
    if int(joint.sum()) != int(expected["n"]) or list(joint.sum(axis=0) @ s91.STATES) != targets:
        raise ValueError("Four-rule totals fail Step68 reconciliation")
    return x,joint


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--acknowledge",required=True)
    p.add_argument("--step91",type=Path,default=SOURCE)
    p.add_argument("--output",type=Path,default=OUTPUT)
    a = p.parse_args()
    if a.acknowledge != s88.ACK:
        p.error("Internal review acknowledgement required")
    if a.step91.is_symlink() or not a.step91.is_file():
        p.error("Final Step91 aggregate missing or symlinked")
    if s88.PRIVATE_ROOT.resolve() not in a.step91.resolve().parents:
        p.error("Step91 input must remain inside private results")
    if a.output.exists() or a.output.is_symlink():
        p.error("Output already exists")
    prior = json.loads(a.step91.read_text())
    if prior.get("stage") != "STEP91_FOUR_RULE_PRIVATE" or prior.get("step88_reconciliation") != "PASS":
        raise ValueError("Wrong Step91 reference")
    x,joint = load()
    results = analyze(x,joint,prior)
    s88.save_private(a.output, {
        "stage":"STEP92_DEMOGRAPHIC_RESTRICTION_PRIVATE",
        "disclosure_status":"REVIEW_REQUIRED_COMPLETE_PAPER",
        "step91_reconciliation":"PASS",
        "outcome":"any eligible CPT14 code",
        "uncertainty":"point estimates only",
        "interpretation":"fixed-order model-based decomposition, not causal or validated bias correction",
        "analysis":results,
    })
    print("Step92: Step68 totals and Step91 full/complete point estimates reconciled: PASS")
    print("Internal-only aggregate output:",a.output)
    print("No raw data scan. Review disclosure requirements before sharing.")

if __name__ == "__main__":
    main()
