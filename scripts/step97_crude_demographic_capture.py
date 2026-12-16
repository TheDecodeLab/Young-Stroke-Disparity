#!/usr/bin/env python3
"""Step97: crude demographic differences in paired encounter-rule capture.

Uses verified Step62/63/68 checkpoints via Step92. No source ZIP scan.
Rule 2 contains Rule 1, so the difference between the two crude risk
differences equals the demographic risk difference in newly captured codes.
The common bootstrap samples joint patient states, including demographics,
and applies every restriction within each resample. No model is fitted
for the crude estimands. Existing adjusted estimates are recomputed only
for reconciliation. All output is restricted aggregate material.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd

try:
    from scripts import step88_paired_demographic_rule_contrasts as s88
    from scripts import step91_four_rule_sensitivity as s91
    from scripts import step92_demographic_restriction_decomposition as s92
except ModuleNotFoundError:
    import step88_paired_demographic_rule_contrasts as s88
    import step91_four_rule_sensitivity as s91
    import step92_demographic_restriction_decomposition as s92

PRIVATE = s88.PRIVATE_ROOT / "step97_crude_demographic_capture_private"
METRICS = ("rule1", "rule2", "gain")
THRESHOLD = s88.THRESHOLD


def paired_states(joint):
    joint = np.asarray(joint)
    if joint.ndim != 2 or joint.shape[1] != len(s91.STATES):
        raise ValueError("Unexpected four-rule state dimensions")
    if np.any(joint < 0) or np.any(joint != np.floor(joint)):
        raise ValueError("Noninteger or negative patient counts")
    if np.any(joint[:, ~s91.VALID]):
        raise ValueError("Invalid four-rule states")
    n = joint.sum(axis=1)
    y = joint @ s91.STATES
    a, b = y[:, 0], y[:, 1]
    if np.any(a > b) or np.any(b > n):
        raise ValueError("Rule nesting failed")
    return np.column_stack((n-b, b-a, a)).astype(np.int64)


def collapse_demographics(x, pair):
    # No loss for crude comparisons or joint resampling. Age, year, P
    # and ambiguity remain in x for the separate adjusted reconciliation.
    if len(x) != len(pair):
        raise ValueError("Covariate and outcome dimensions differ")
    f = x[list(s92.DEMOGRAPHICS)].copy()
    f[["neither", "gain", "both"]] = pair
    g = f.groupby(list(s92.DEMOGRAPHICS), sort=True, dropna=False,
                  observed=True)[["neither", "gain", "both"]].sum().reset_index()
    q = g[["neither", "gain", "both"]].to_numpy(dtype=np.int64)
    if not np.array_equal(pair.sum(axis=0), q.sum(axis=0)):
        raise ValueError("Demographic collapse failed")
    return g[list(s92.DEMOGRAPHICS)], q


def rates(c):
    n = c.sum(axis=-1)
    if np.any(n <= 0):
        raise ValueError("Empty comparison group")
    return 100.0 * np.stack((c[...,2], c[...,1]+c[...,2],
                             c[...,1]), axis=-1) / n[...,None]


def differences(c):
    """Last two axes are group (reference, target) and paired state."""
    r = rates(c)
    d = r[...,1,:] - r[...,0,:]
    if not np.allclose(d[...,1]-d[...,0], d[...,2], atol=1e-10, rtol=0):
        raise ValueError("Crude gain difference is not the paired RD change")
    return r, d


def summarize_group(c, r, lo, hi):
    return {
        "n": int(c.sum()),
        "rule1_n": int(c[2]),
        "rule2_n": int(c[1]+c[2]),
        "gain_n": int(c[1]),
        "percentages": {key: interval(r[i],lo[i],hi[i])
                        for i,key in enumerate(METRICS)},
    }


def interval(v, lo, hi):
    return {"estimate":float(v),"ci_low":float(lo),"ci_high":float(hi)}


def crude(x, joint, draws, seed):
    if not 19 <= draws <= 5000:
        raise ValueError("Bootstrap count must be 19..5000")
    pair = paired_states(joint)
    x, pair = collapse_demographics(x, pair)
    N = int(pair.sum())
    if N == 0:
        raise ValueError("Empty cohort")
    # Each contrast is a 2 x 3 table; all scopes share one multinomial draw.
    # This retains nested-sample and paired-outcome dependence.
    results, masks, keys = {}, [], []
    for scope, fields in s92.RESTRICTIONS.items():
        keep = s92.mask_for(x, fields)
        total = pair[keep].sum(axis=0)
        results[scope] = {"n":int(total.sum()), "comparisons":{},
                          "withheld":[]}
        for field, ref, alt in s88.COMPARISONS:
            m = np.stack([keep & (x[field].to_numpy()==level)
                          for level in (ref,alt)])
            c = m.astype(np.int64) @ pair
            # All three mutually exclusive paired states must meet the
            # minimum support threshold. This is not disclosure approval.
            if np.any(c < THRESHOLD):
                results[scope]["withheld"].append(field)
                continue
            masks.append(m)
            keys.append((scope,field,ref,alt))
    if not keys:
        raise ValueError("No supported crude contrasts")
    M = np.asarray(masks,dtype=np.int64).reshape(-1,len(x))
    point = (M @ pair).reshape(-1,2,3)
    r,d = differences(point)
    rng = np.random.default_rng(seed)
    prob = pair.ravel().astype(float)/N
    boots = rng.multinomial(N,prob,size=draws).reshape(draws,len(x),3)
    agg = np.matmul(M,boots).reshape(draws,len(keys),2,3)
    for j,(scope,field,ref,alt) in enumerate(keys):
        counts = agg[:,j,:,:]
        valid = np.all(counts.sum(axis=-1)>0,axis=-1)
        valid_n = int(valid.sum())
        if valid_n < max(19,int(np.ceil(.95*draws))):
            raise ValueError("Insufficient valid crude bootstrap replicates")
        br,bd = differences(counts[valid])
        lr,ur = np.percentile(br,[2.5,97.5],axis=0)
        ld,ud = np.percentile(bd,[2.5,97.5],axis=0)
        out = {"reference":ref,"target":alt,"valid_bootstraps":valid_n,
               "reference_group":summarize_group(point[j,0],r[j,0],lr[0],ur[0]),
               "target_group":summarize_group(point[j,1],r[j,1],lr[1],ur[1]),
               "crude_RD_pp":{"rule1":interval(d[j,0],ld[0],ud[0]),
                              "rule2":interval(d[j,1],ld[1],ud[1]),
                              "rule2_minus_rule1":interval(d[j,2],ld[2],ud[2])}}
        results[scope]["comparisons"][field] = out
    return results


def attach_adjusted(x,joint,results,prior91,prior92):
    # Refit only the existing Step92 models using the same frozen checkpoint.
    # Verify their point estimates against the previously completed report.
    fresh = s92.analyze(x,joint,prior91)
    for scope, out in results.items():
        old = prior92["analysis"][scope]
        new = fresh[scope]
        if old["status"] != "ok" or new["status"] != "ok":
            raise ValueError("Restriction reference is not usable")
        if old["n"] != out["n"] or new["n"] != out["n"]:
            raise ValueError("Restriction population mismatch")
        if set(old["contrasts"]) != set(new["contrasts"]):
            raise ValueError("Adjusted contrast support changed")
        for field in new["contrasts"]:
            a = old["contrasts"][field]["restricted_model_restricted_population"]
            b = new["contrasts"][field]["restricted_model_restricted_population"]
            if not all(abs(a[k]-b[k])<=1e-6 for k in ("rule1","rule2","rule2_minus_rule1")):
                raise ValueError("Step92 adjusted point estimates failed reconciliation")
            if field in out["comparisons"]:
                out["comparisons"][field]["existing_adjusted_RD_pp"] = b
                out["comparisons"][field]["adjusted_target"] = (
                    "All patients retained by this restriction; separate "
                    "logistic models standardized to that population")
        # The crude groups have their own observed covariate distributions.
        # Crude and adjusted estimands need not coincide, even with no bias.


def self_test():
    x = pd.DataFrame([
        ("MALE","WHITE","NOT_HISPANIC_LATINO"),
        ("FEMALE","BLACK_AFRICAN_AMERICAN","HISPANIC_LATINO"),
        ("FEMALE","WHITE","UNKNOWN_MISSING"),
    ],columns=s92.DEMOGRAPHICS)
    # State 0 neither, state 10 Rule 2 only (and Rule 4), state 15 both.
    j = np.zeros((3,16),dtype=np.int64)
    j[:,[0,10,15]] = [[50,20,30],[30,40,30],[50,20,30]]
    out = crude(x,j,39,5)
    e = out["full"]["comparisons"]["ethnicity"]
    assert e["reference_group"]["n"]==100
    assert e["target_group"]["gain_n"]==40
    assert e["crude_RD_pp"]["rule1"]["estimate"]==0
    assert e["crude_RD_pp"]["rule2"]["estimate"]==20
    assert e["crude_RD_pp"]["rule2_minus_rule1"]["estimate"]==20
    assert out["recognized_ethnicity"]["n"]==200
    assert out["complete_demographics"]["comparisons"]["ethnicity"]==e
    # Identical retained group masks give identical bootstrap intervals.
    bad = j.copy(); bad[0,1]=1
    try:
        paired_states(bad)
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid state accepted")
    tiny = j.copy(); tiny[1,10]=10
    assert "ethnicity" in crude(x,tiny,39,5)["full"]["withheld"]
    print("Step97 synthetic crude rates, paired changes, shared bootstrap, and support: PASS")


def read_reference(path, stage, key):
    root = s88.PRIVATE_ROOT.resolve()
    if (path.is_symlink() or not path.is_file() or
            root not in path.resolve().parents):
        raise ValueError("Missing or invalid private reference")
    obj = json.loads(path.read_text())
    if obj.get("stage")!=stage or obj.get(key)!="PASS":
        raise ValueError("Wrong reference stage or reconciliation")
    return obj


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--acknowledge")
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--bootstrap",type=int,default=1999)
    p.add_argument("--seed",type=int,default=20261216)
    a = p.parse_args()
    if a.self_test:
        self_test()
        return
    if a.acknowledge!=s88.ACK or not 19<=a.bootstrap<=5000:
        p.error("Internal review acknowledgement and valid bootstrap count required")
    output = PRIVATE/f"crude_capture_b{a.bootstrap}_LOCAL_ONLY.json"
    if output.exists() or output.is_symlink():
        p.error("Output already exists")
    prior91 = read_reference(s92.SOURCE,"STEP91_FOUR_RULE_PRIVATE","step88_reconciliation")
    prior92 = read_reference(s92.OUTPUT,"STEP92_DEMOGRAPHIC_RESTRICTION_PRIVATE","step91_reconciliation")
    x,joint = s92.load()
    results = crude(x,joint,a.bootstrap,a.seed)
    attach_adjusted(x,joint,results,prior91,prior92)
    s88.save_private(output,{
        "stage":"STEP97_CRUDE_DEMOGRAPHIC_CAPTURE_PRIVATE",
        "step68_step91_step92_reconciliation":"PASS",
        "disclosure_status":"REVIEW_REQUIRED_CUMULATIVE_OUTPUTS",
        "outcome":"Any eligible CPT14 code",
        "gain":"Rule 2 positive and Rule 1 negative; denominator all patients in group",
        "uncertainty":"Nominal percentile 95% intervals from common full-cohort patient-independent paired bootstrap",
        "interpretation":"Crude contrasts compare observed group-specific proportions; adjusted contrasts use standardization. Neither validates performed care.",
        "requested_bootstraps":a.bootstrap,"seed":a.seed,
        "analysis":results,
    })
    print("Step97: crude paired differences and existing adjusted reference reconciliation: PASS")
    print("Private aggregate report:",output)
    print("Review cumulative disclosure before sharing. No patient identifiers written.")

if __name__=="__main__":
    main()
