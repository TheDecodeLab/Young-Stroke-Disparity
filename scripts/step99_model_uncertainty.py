#!/usr/bin/env python3
"""Step99: paired bootstrap for restriction and ethnicity model sensitivity.

Uses the Step92 verified grouped checkpoints only. Precomputes design matrices
and reuses the same fit for all standardization targets. Resamples joint
patient states once per replicate across all specifications. Exact-overlap
membership is fixed at the observed Step98 support set; weights and outcome
rates are resampled. Intervals assume independent patients. Exploratory,
not model selection, clinical validation, or cluster-adjusted inference.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import numpy as np
from patsy import dmatrix
from scipy.special import expit

try:
    from scripts import step88_paired_demographic_rule_contrasts as s88
    from scripts import step91_four_rule_sensitivity as s91
    from scripts import step92_demographic_restriction_decomposition as s92
    from scripts import step97_crude_demographic_capture as s97
    from scripts import step98_ethnicity_model_sensitivity as s98
except ModuleNotFoundError:
    import step88_paired_demographic_rule_contrasts as s88
    import step91_four_rule_sensitivity as s91
    import step92_demographic_restriction_decomposition as s92
    import step97_crude_demographic_capture as s97
    import step98_ethnicity_model_sensitivity as s98

PRIVATE = s88.PRIVATE_ROOT / "step99_model_uncertainty_private"
LABELS = ("rule1", "rule2", "rule2_minus_rule1")


class Plan:
    def __init__(self, x, train, variant):
        self.train = np.flatnonzero(train)
        tx = s98.prepare(x.iloc[self.train])
        self.design = dmatrix(s98.formula(tx, variant), tx,
                              return_type="dataframe")
        self.X = self.design.to_numpy(float)
        if np.linalg.matrix_rank(self.X) != self.X.shape[1]:
            raise ValueError("Point model rank deficient")
        self.requests = []

    def add(self, x, target, field, ref, alt, key):
        ix = np.flatnonzero(target)
        if not len(ix):
            raise ValueError("Empty target")
        t = s98.prepare(x.iloc[ix])
        a, b = s88.counterfactual_designs(t, self.design.design_info,
                                          field, ref, alt)
        self.requests.append((key, ix, a, b))

    def evaluate(self, pair, weights):
        p = pair[self.train]
        n = weights[self.train]
        if np.linalg.matrix_rank(self.X[n>0]) != self.X.shape[1]:
            raise ValueError("Bootstrap training design rank deficient")
        beta = (s88.fit_grouped(self.X,n,p[:,2]),
                s88.fit_grouped(self.X,n,p[:,1]+p[:,2]))
        result = {}
        for key,ix,a,b in self.requests:
            w = weights[ix]
            denom = int(w.sum())
            if not denom:
                raise ValueError("Bootstrap target empty")
            numer = np.array([100*float(w@(expit(b@v)-expit(a@v)))
                              for v in beta])
            result[key] = (numer,denom)
        return result


def build(x,joint):
    pair=s97.paired_states(joint)
    plans={}
    restrictions={}
    expected={}
    for scope,fields in s92.RESTRICTIONS.items():
        train=s92.mask_for(x,fields)
        key=(scope,"additive")
        plan=plans[key]=Plan(x,train,"additive")
        for f,r,a in s88.COMPARISONS:
            if s91.supported(x.loc[train].reset_index(drop=True),
                             joint[train],f,r,a):
                outkey=("restriction",scope,f)
                plan.add(x,train,f,r,a,outkey)
                restrictions[outkey]=True
    known=x[s98.FIELD].isin((s98.REF,s98.ALT)).to_numpy()
    complete=s92.mask_for(x,s92.DEMOGRAPHICS)
    if not np.array_equal(known,s92.mask_for(x,("ethnicity",))):
        raise ValueError("Recognized ethnicity mapping changed")
    k=x.loc[known].reset_index(drop=True)
    kp=pair[known]
    ov,groups=s98.direct_setup(k,kp)
    overlap=np.zeros(len(x),dtype=bool)
    overlap[known]=ov
    masks={"recognized_ethnicity":known,"recognized_demographics":complete,
           "exact_overlap":overlap,
           "recognized_demographics_exact_overlap":overlap&complete}
    training={"full":np.ones(len(x),dtype=bool),
              "recognized_ethnicity":known,
              "complete_demographics":complete}
    for scope,train in training.items():
        variants=["additive","ethnicity_interactions"]
        if scope!="complete_demographics":
            variants += ["recording_interactions","combined_interactions"]
        for variant in variants:
            key=(scope,variant)
            if key not in plans:
                plans[key]=Plan(x,train,variant)
            for label,mask in masks.items():
                if scope=="complete_demographics" and not label.startswith("recognized_demographics"):
                    continue
                if not mask.any():
                    continue
                outkey=("model",scope+"__"+variant,label)
                plans[key].add(x,mask,s98.FIELD,s98.REF,s98.ALT,outkey)
    # Separate P/held models: partial numerators are pooled using the
    # common target weights, not averaged over strata with equal weight.
    strata=[]
    for p,h in k[["P","held"]].drop_duplicates().itertuples(index=False,name=None):
        part=(x.P.to_numpy()==p)&(x.held.to_numpy()==h)
        plan=Plan(x,known&part,"additive")
        for label,mask in masks.items():
            if np.any(mask&part):
                plan.add(x,mask&part,s98.FIELD,s98.REF,s98.ALT,
                         ("model","recognized_ethnicity__separate_P_held",label))
        strata.append(plan)
    return pair,plans,strata,known,groups,masks


def values(numer,denom):
    a,b=numer/denom
    return np.array([a,b,b-a])


def evaluate(pair,prepared,strict=False):
    _,plans,strata,known,groups,masks=prepared
    w=pair.sum(axis=1)
    out={}
    for plan in plans.values():
        try:
            for key,(num,den) in plan.evaluate(pair,w).items():
                out[key]=values(num,den)
        except s98.FAILURES:
            if strict:
                raise
    parts=defaultdict(list)
    try:
        for plan in strata:
            for key,val in plan.evaluate(pair,w).items():
                parts[key].append(val)
        for key,rows in parts.items():
            denom=sum(d for _,d in rows)
            if denom!=int(w[masks[key[-1]]].sum()):
                raise ValueError("Stratified target failed reconciliation")
            out[key]=values(sum(n for n,_ in rows),denom)
    except s98.FAILURES:
        if strict:
            raise
    for label in ("exact_overlap","recognized_demographics_exact_overlap"):
        if not masks[label].any():
            continue
        try:
            d=s98.direct_rd(pair[known],groups,masks[label][known])
            out[("direct","direct_standardization",label)]=np.array([d[k] for k in LABELS])
        except s98.FAILURES:
            if strict:
                raise
    return out


def reference_points(prior92,prior98):
    expected={}
    for scope,row in prior92["analysis"].items():
        if row["status"]!="ok":
            continue
        for field,c in row["contrasts"].items():
            expected[("restriction",scope,field)]=c["restricted_model_restricted_population"]
    for name,row in prior98["analysis"]["models"].items():
        for target,c in row.get("targets",{}).items():
            if all(k in c for k in LABELS):
                expected[("model",name,target)]=c
    for target,c in prior98["analysis"]["direct_standardization"].items():
        expected[("direct","direct_standardization",target)]=c
    return expected


def bootstrap(x,joint,draws,seed,prior92=None,prior98=None,verbose=False):
    if not 19<=draws<=5000:
        raise ValueError("Bootstrap count must be 19..5000")
    prepared=build(x,joint)
    pair=prepared[0]
    point=evaluate(pair,prepared,strict=True)
    if prior92 is not None and prior98 is not None:
        exp=reference_points(prior92,prior98)
        if set(point)!=set(exp):
            raise ValueError("Step92/98 estimand support changed")
        for key,v in point.items():
            old=np.array([exp[key][k] for k in LABELS])
            if not np.allclose(v,old,atol=1e-6,rtol=0):
                raise ValueError("Step92/98 point reconciliation failed: "+str(key))
    N=int(pair.sum())
    prob=pair.ravel().astype(float)/N
    rng=np.random.default_rng(seed)
    samples={key:[] for key in point}
    joint_valid=0
    for i in range(draws):
        rep=rng.multinomial(N,prob).reshape(pair.shape)
        v=evaluate(rep,prepared)
        joint_valid+=int(set(v)==set(point))
        for key,a in v.items():
            if key in samples and np.isfinite(a).all():
                samples[key].append(a)
        if verbose and ((i+1)%50==0 or i+1==draws):
            print(f"Step99 bootstrap {i+1}/{draws}",flush=True)
    result={"joint_valid_bootstraps":joint_valid,
            "requested_bootstraps":draws,"restriction":{},"model":{},"direct":{}}
    minimum=max(19,int(np.ceil(.95*draws)))
    for (section,name,target),v in point.items():
        b=np.asarray(samples[(section,name,target)])
        valid=len(b)
        row={"valid_bootstraps":valid,
             "status":"ok" if valid>=minimum else "insufficient_valid_bootstraps"}
        for q,e in zip(LABELS,v):
            row[q]={"estimate":float(e)}
        if valid>=minimum:
            lo,hi=np.percentile(b,[2.5,97.5],axis=0)
            for i,q in enumerate(LABELS):
                row[q].update(ci_low=float(lo[i]),ci_high=float(hi[i]))
        result[section].setdefault(name,{})[target]=row
    return result


def self_test():
    from itertools import product
    import pandas as pd
    x=pd.DataFrame(list(product(
        ("MALE","FEMALE"),("WHITE","BLACK_AFRICAN_AMERICAN","UNKNOWN_MISSING"),
        (s98.REF,s98.ALT,"UNKNOWN_MISSING"),("2020","2021"),
        ("25TO34","35TO44"),(0,1),(0,1))),
        columns=("sex","race","ethnicity","year","age_band","P","held"))
    j=np.zeros((len(x),16),dtype=np.int64)
    for i,r in enumerate(x.itertuples(index=False)):
        a=20+3*r.P+2*(r.ethnicity==s98.ALT)+2*(r.race=="WHITE")
        g=25+5*(r.ethnicity==s98.ALT)+2*r.held
        j[i,[0,10,15]]=[100-a-g,g,a]
    prior=s98.analyze(x,j)
    res=bootstrap(x,j,19,7)
    for name,row in prior["models"].items():
        for target,v in row["targets"].items():
            q=res["model"][name][target]
            assert q["status"]=="ok"
            for metric in LABELS:
                assert abs(v[metric]-q[metric]["estimate"])<1e-8
    d=res["direct"]["direct_standardization"]["exact_overlap"]
    assert d["status"]=="ok"
    assert abs(d["rule2_minus_rule1"]["estimate"]-5)<1e-10
    assert d["valid_bootstraps"]==19
    print("Step99 synthetic shared bootstrap and Step98 point reconciliation: PASS")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--acknowledge")
    p.add_argument("--bootstrap",type=int,default=199)
    p.add_argument("--seed",type=int,default=20261216)
    a=p.parse_args()
    if a.self_test:
        self_test()
        return
    if a.acknowledge!=s88.ACK or not 19<=a.bootstrap<=5000:
        p.error("Internal review acknowledgement and valid bootstrap count required")
    out=PRIVATE/f"model_uncertainty_b{a.bootstrap}_LOCAL_ONLY.json"
    if out.exists() or out.is_symlink():
        p.error("Output already exists")
    prior92=s97.read_reference(s92.OUTPUT,"STEP92_DEMOGRAPHIC_RESTRICTION_PRIVATE","step91_reconciliation")
    prior98=s97.read_reference(s98.OUTPUT,"STEP98_ETHNICITY_MODEL_SENSITIVITY_PRIVATE","step92_reconciliation")
    x,joint=s92.load()
    result=bootstrap(x,joint,a.bootstrap,a.seed,prior92,prior98,verbose=True)
    s88.save_private(out,{"stage":"STEP99_MODEL_UNCERTAINTY_PRIVATE",
        "step92_step98_reconciliation":"PASS",
        "disclosure_status":"REVIEW_REQUIRED_CUMULATIVE_OUTPUTS",
        "uncertainty":"Nominal percentile intervals from shared patient-independent paired bootstrap; exact-overlap set fixed to observed support; pointwise, not simultaneous",
        "interpretation":"Exploratory specification sensitivity, not clinical validation or cluster correction",
        "seed":a.seed,"analysis":result})
    print("Step99: Step92 and Step98 point reconciliation: PASS")
    print("Joint valid bootstrap replicates:",result["joint_valid_bootstraps"],"/",a.bootstrap)
    print("Private aggregate report:",out)
    print("Review cumulative disclosure before sharing.")

if __name__=="__main__":
    main()
