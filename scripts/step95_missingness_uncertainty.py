#!/usr/bin/env python3
"""Final local-only missingness sensitivity: nested-sample paired bootstrap.

Resample the full patient-equivalent joint distribution, then restrict each
draw using the SAME demographic completeness mask. Estimate uncertainty in
the Step92 fixed-order decomposition. Separately evaluate a focused,
exploratory race-recording-by-ethnicity interaction among patients with
recognized ethnicity. No raw archive scan, no individual-level export.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import numpy as np
from patsy import dmatrix, build_design_matrices
from scipy.special import expit

try:
    from scripts import step88_paired_demographic_rule_contrasts as s88
    from scripts import step91_four_rule_sensitivity as s91
    from scripts import step92_demographic_restriction_decomposition as s92
except ModuleNotFoundError:
    import step88_paired_demographic_rule_contrasts as s88
    import step91_four_rule_sensitivity as s91
    import step92_demographic_restriction_decomposition as s92

PRIVATE=s88.PRIVATE_ROOT / "step95_missingness_uncertainty_private"
KEYS=("full_model_full_population","full_model_restricted_population",
      "restricted_model_restricted_population","standardization_component",
      "refitting_component","total_difference")
LABELS=("rule1","rule2","rule2_minus_rule1")


def paired(joint):
    n=joint.sum(axis=1)
    y=joint@s91.STATES
    a,b=y[:,0],y[:,1]
    if np.any(a>b) or np.any(b>n):
        raise ValueError("Non-nested pair")
    return np.column_stack((n-b,b-a,a))


def design(x):
    terms=[f"C({c})" for c in (*s92.DEMOGRAPHICS,"year","age_band") if x[c].nunique()>1]
    terms += [c for c in ("P","held") if x[c].nunique()>1]
    frame=dmatrix("+".join(terms) or "1",x,return_type="dataframe")
    X=frame.to_numpy(float)
    if np.linalg.matrix_rank(X)!=X.shape[1]:
        raise ValueError("Rank-deficient design")
    return X,frame.design_info


def matrices(info,x,field,ref,alt):
    return s88.counterfactual_designs(x,info,field,ref,alt)


def fits(X,pair):
    n=pair.sum(axis=1)
    if np.linalg.matrix_rank(X[n>0])!=X.shape[1]:
        raise ValueError("Rank-deficient bootstrap")
    return [s88.fit_grouped(X,n,pair[:,2]),s88.fit_grouped(X,n,pair[:,1]+pair[:,2])]


def rd(beta,weights,mats):
    if weights.sum()<=0:
        raise ValueError("Empty target population")
    r,a=mats
    return np.array([100*float(weights@(expit(a@b)-expit(r@b))/weights.sum()) for b in beta])


def evaluate(pair,mask,X,Xc,mats):
    n=pair.sum(axis=1)
    pc=pair[mask]
    nc=pc.sum(axis=1)
    bf=fits(X,pair)
    bc=fits(Xc,pc)
    result={}
    for field,(mf,mfc,mc) in mats.items():
        parts=s92.components(rd(bf,n,mf),rd(bf,nc,mfc),rd(bc,nc,mc))
        result[field]=np.array([[*parts[key],parts[key][1]-parts[key][0]] for key in KEYS])
    return result


def uncertainty(x,joint,prior,draws,seed):
    mask=s92.mask_for(x,s92.DEMOGRAPHICS)
    sub=x.loc[mask].reset_index(drop=True)
    pair=paired(joint)
    X,info=design(x)
    Xc,infoc=design(sub)
    mats={}
    for field,ref,alt in s88.COMPARISONS:
        if not s91.supported(x,joint,field,ref,alt) or not s91.supported(sub,joint[mask],field,ref,alt):
            raise ValueError("Previously supported contrast failed")
        mats[field]=(matrices(info,x,field,ref,alt),matrices(info,sub,field,ref,alt),
                     matrices(infoc,sub,field,ref,alt))
    point=evaluate(pair,mask,X,Xc,mats)
    if prior is not None:
        old=prior["analysis"]["complete_demographics"]
        if old["n"]!=int(pair[mask].sum()):
            raise ValueError("Step92 population mismatch")
        for field,v in point.items():
            expected=np.array([[old["contrasts"][field][k][r] for r in LABELS] for k in KEYS])
            if not np.allclose(v,expected,rtol=0,atol=1e-6):
                raise ValueError("Step92 decomposition reconciliation failed")
    N=int(pair.sum())
    rng=np.random.default_rng(seed)
    prob=pair.ravel()/N
    samples={field:[] for field in mats}
    failed=0
    for i in range(draws):
        rep=rng.multinomial(N,prob).reshape(pair.shape)
        try:
            values=evaluate(rep,mask,X,Xc,mats)
        except (ValueError,RuntimeError,np.linalg.LinAlgError):
            failed+=1
            continue
        for field,v in values.items():
            samples[field].append(v)
        if (i+1)%200==0:
            print("Step95 bootstrap attempts:",i+1,flush=True)
    valid=draws-failed
    if valid<max(19,int(np.ceil(.95*draws))):
        raise ValueError("Too many failed nested-sample bootstrap fits")
    out={}
    for field,v in point.items():
        lo,hi=np.percentile(np.asarray(samples[field]),[2.5,97.5],axis=0)
        out[field]={key:{label:{"estimate":float(v[i,j]),"ci_low":float(lo[i,j]),
                                 "ci_high":float(hi[i,j])}
                          for j,label in enumerate(LABELS)} for i,key in enumerate(KEYS)}
    return {"requested_bootstraps":draws,"valid_bootstraps":valid,
            "seed":seed,"contrasts":out}


def interaction_check(x,joint):
    """Known-ethnicity subset; allow ethnicity association to vary with race recognition.

    Race-recognition indicator is a deterministic function of race. Include
    only its interaction with Hispanic status, not a redundant main effect.
    Standardize both models to the same recognized-ethnicity population and
    separately to the complete-demographics population. Point estimates only.
    """
    field,ref,alt=s88.COMPARISONS[2]
    keep=x[field].isin((ref,alt)).to_numpy()
    sub=x.loc[keep].reset_index(drop=True)
    jj=joint[keep]
    common=s92.mask_for(sub,s92.DEMOGRAPHICS)
    race_known=s92.mask_for(sub,("race",))
    for mask in (np.ones(len(sub),dtype=bool),common,race_known,~race_known):
        if not s91.supported(sub.loc[mask].reset_index(drop=True),jj[mask],field,ref,alt):
            return {"status":"withheld_insufficient_support"}
    sub=sub.copy()
    sub["race_unrecognized"]=(~race_known).astype(int)
    terms=[f"C({c})" for c in (*s92.DEMOGRAPHICS,"year","age_band") if sub[c].nunique()>1]
    terms += [c for c in ("P","held") if sub[c].nunique()>1]
    base="+".join(terms)
    interaction=base+'+I((ethnicity == "HISPANIC_LATINO") * race_unrecognized)'
    pair=paired(jj)
    result={}
    try:
        for name,formula in (("additive",base),("interaction",interaction)):
            frame=dmatrix(formula,sub,return_type="dataframe")
            beta=fits(frame.to_numpy(float),pair)
            result[name]={}
            for label,mask in (("recognized_ethnicity",np.ones(len(sub),dtype=bool)),
                               ("complete_demographics",common),
                               ("recognized_race",race_known),
                               ("unrecognized_race",~race_known)):
                target=sub.loc[mask].reset_index(drop=True)
                v=rd(beta,pair[mask].sum(axis=1),matrices(frame.design_info,target,field,ref,alt))
                result[name][label]=s92.labeled(v)
    except (ValueError,RuntimeError,np.linalg.LinAlgError):
        return {"status":"withheld_unstable_model"}
    return {"status":"ok","point_estimates_only":True,"models":result}


def self_test():
    # Fabricated complete factorial design, with a missing-category level.
    from itertools import product
    import pandas as pd
    x=pd.DataFrame(list(product(("MALE","FEMALE","UNKNOWN_MISSING"),
                                ("WHITE","BLACK_AFRICAN_AMERICAN","UNKNOWN_MISSING"),
                                ("NOT_HISPANIC_LATINO","HISPANIC_LATINO","UNKNOWN_MISSING"),
                                ("2020","2021"),("25TO34","35TO44"),(0,1),(0,1))),
                   columns=("sex","race","ethnicity","year","age_band","P","held"))
    rng=np.random.default_rng(17)
    joint=np.zeros((len(x),16),dtype=int)
    for i in range(len(x)):
        joint[i,[0,10,15]]=rng.multinomial(70,[.4,.25,.35])
    out=uncertainty(x,joint,None,19,19)
    assert out["valid_bootstraps"]==19
    for row in out["contrasts"].values():
        for key in LABELS:
            total=row["total_difference"][key]["estimate"]
            parts=sum(row[k][key]["estimate"] for k in ("refitting_component","standardization_component"))
            assert abs(total-parts)<1e-8
    assert interaction_check(x,joint)["status"]=="ok"
    print("Step95 synthetic nested bootstrap and interaction checks: PASS")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--acknowledge")
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--bootstrap",type=int,default=1999)
    p.add_argument("--seed",type=int,default=20261212)
    a=p.parse_args()
    if a.self_test:
        self_test()
        return
    if a.acknowledge!=s88.ACK or not 19<=a.bootstrap<=5000:
        p.error("Internal review acknowledgement and valid bootstrap count required")
    output=PRIVATE/f"missingness_b{a.bootstrap}_LOCAL_ONLY.json"
    if output.exists() or output.is_symlink():
        p.error("Output already exists")
    if s92.OUTPUT.is_symlink() or not s92.OUTPUT.is_file():
        p.error("Missing Step92 reference")
    prior=json.loads(s92.OUTPUT.read_text())
    if prior.get("stage")!="STEP92_DEMOGRAPHIC_RESTRICTION_PRIVATE" or prior.get("step91_reconciliation")!="PASS":
        raise ValueError("Wrong Step92 reference")
    x,joint=s92.load()
    result=uncertainty(x,joint,prior,a.bootstrap,a.seed)
    interaction=interaction_check(x,joint)
    s88.save_private(output,{"stage":"STEP95_MISSINGNESS_UNCERTAINTY_PRIVATE",
        "step92_reconciliation":"PASS","disclosure_status":"REVIEW_REQUIRED_COMPLETE_PAPER",
        "uncertainty":"nominal percentile intervals from a common full-cohort patient-independent bootstrap",
        "interpretation":"descriptive model-based decomposition; no causal identification or missing-data correction",
        "decomposition":result,"exploratory_interaction":interaction})
    print("Step95: Step92 point estimates and paired nested-sample bootstrap: PASS")
    print("Interaction diagnostic:",interaction["status"])
    print("Private aggregate report:",output)

if __name__=="__main__":
    main()
