#!/usr/bin/env python3
"""Step98: exploratory ethnicity model and common-support sensitivity.

Read verified frozen Step92 checkpoints. Compare additive, recording-status
interaction, ethnicity interaction, separate P/held-stratum models, and exact
direct standardization. Point estimates only; no model selection based on sign.
The estimand is recorded CPT14 capture, not performed imaging or causal effects.
All output remains private; exact overlap strata are not exported.
"""
from __future__ import annotations

import argparse
import numpy as np
import pandas as pd
from patsy import dmatrix, PatsyError
from scipy.special import expit

try:
    from scripts import step88_paired_demographic_rule_contrasts as s88
    from scripts import step91_four_rule_sensitivity as s91
    from scripts import step92_demographic_restriction_decomposition as s92
    from scripts import step97_crude_demographic_capture as s97
except ModuleNotFoundError:
    import step88_paired_demographic_rule_contrasts as s88
    import step91_four_rule_sensitivity as s91
    import step92_demographic_restriction_decomposition as s92
    import step97_crude_demographic_capture as s97

OUTPUT = s88.PRIVATE_ROOT / "step98_model_sensitivity_private/model_sensitivity_LOCAL_ONLY.json"
FIELD, REF, ALT = s88.COMPARISONS[2]
COVARIATES = ("sex", "race", "year", "age_band", "P", "held")
MIN_SUPPORT = s88.THRESHOLD
FAILURES = (ValueError, RuntimeError, np.linalg.LinAlgError, PatsyError)


def prepare(x):
    x = x.copy()
    x["race_unrecognized"] = x.race.isin(s91.MISSING).astype(int)
    return x


def formula(x, variant):
    terms = [f"C({c})" for c in (*s92.DEMOGRAPHICS, "year", "age_band")
             if x[c].nunique() > 1]
    terms += [c for c in ("P", "held") if x[c].nunique() > 1]
    if variant in ("recording_interactions", "combined_interactions"):
        # The race-recognition flag is a deterministic function of race.
        # Include interactions only, never its redundant main effect.
        if x.race_unrecognized.nunique() > 1:
            terms += ["race_unrecognized:"+c for c in ("P","held")
                      if x[c].nunique() > 1]
            # Explicit reference-level omission prevents a redundant
            # race-recognition main effect in the interaction design.
            for level in sorted(x.year.unique())[1:]:
                terms.append(f"I(race_unrecognized * (year == {level!r}))")
            for level in sorted(set(x.ethnicity)-{REF}):
                terms.append(f"I(race_unrecognized * (ethnicity == {level!r}))")
    if variant in ("ethnicity_interactions", "combined_interactions"):
        terms += ["C(ethnicity):"+c for c in ("P","held")
                  if x[c].nunique() > 1]
        if x.P.nunique() > 1 and x.held.nunique() > 1:
            terms.append("P:held")
    return "+".join(terms) or "1"


def fit(x, pair, variant):
    x = prepare(x)
    f = formula(x, variant)
    design = dmatrix(f, x, return_type="dataframe")
    X = design.to_numpy(float)
    n = pair.sum(axis=1)
    if np.linalg.matrix_rank(X[n>0]) != X.shape[1]:
        raise ValueError("Rank-deficient model")
    beta = [s88.fit_grouped(X,n,pair[:,2]),
            s88.fit_grouped(X,n,pair[:,1]+pair[:,2])]
    return design.design_info, beta, f


def predict(model, target):
    info,beta,_ = model
    a,b = s88.counterfactual_designs(prepare(target),info,FIELD,REF,ALT)
    return np.array([100*(expit(b@coef)-expit(a@coef)) for coef in beta]).T


def weighted(rd, weights):
    if not len(weights) or weights.sum()<=0 or not np.isfinite(rd).all():
        raise ValueError("Invalid target")
    return s92.labeled(weights@rd/weights.sum())


def direct_setup(x, pair, threshold=MIN_SUPPORT):
    """Exact overlap on all six original adjustment covariates.
    A stratum contributes only when BOTH ethnicity groups have threshold
    observed patients. This defines a narrower descriptive target.
    """
    groups = {}
    n = pair.sum(axis=1)
    for i,row in enumerate(x[[*COVARIATES, FIELD]].itertuples(index=False,name=None)):
        key,level = row[:-1],row[-1]
        if level not in (REF,ALT):
            raise ValueError("Direct standardization requires recognized ethnicity")
        groups.setdefault(key, {REF:[],ALT:[]})[level].append(i)
    mask = np.zeros(len(x),dtype=bool)
    direct = []
    for g in groups.values():
        a,b = (np.asarray(g[v],dtype=int) for v in (REF,ALT))
        na,nb = int(n[a].sum()),int(n[b].sum())
        if min(na,nb)<threshold:
            continue
        mask[a]=True; mask[b]=True
        direct.append((a,b))
    return mask,direct


def direct_rd(pair, groups, target_mask):
    numer=np.zeros(2); total=0
    for a,b in groups:
        ca,cb=pair[a].sum(axis=0),pair[b].sum(axis=0)
        # Targets must contain whole exact covariate strata.
        if not target_mask[np.r_[a,b]].any():
            continue
        if not target_mask[np.r_[a,b]].all():
            raise ValueError("Partial exact stratum in direct target")
        na,nb=ca.sum(),cb.sum()
        if min(na,nb)<=0:
            raise ValueError("Lost overlap group")
        ra=100*np.array([ca[2],ca[1]+ca[2]])/na
        rb=100*np.array([cb[2],cb[1]+cb[2]])/nb
        numer+=(na+nb)*(rb-ra)
        total+=na+nb
    if total!=int(pair[target_mask].sum()) or not total:
        raise ValueError("Direct target reconciliation failed")
    return s92.labeled(numer/total)


def stratified_predict(x,pair,target):
    rd=np.empty((len(target),2))
    filled=np.zeros(len(target),dtype=bool)
    for p,h in target[["P","held"]].drop_duplicates().itertuples(index=False,name=None):
        keep=(x.P.to_numpy()==p)&(x.held.to_numpy()==h)
        where=(target.P.to_numpy()==p)&(target.held.to_numpy()==h)
        sub=x.loc[keep].reset_index(drop=True)
        if set(sub[FIELD])!={REF,ALT}:
            raise ValueError("Ethnicity group absent in P/held stratum")
        model=fit(sub,pair[keep],"additive")
        rd[where]=predict(model,target.loc[where].reset_index(drop=True))
        filled[where]=True
    if not filled.all():
        raise ValueError("Missing stratified predictions")
    return rd


def analyze(x,joint,prior92=None):
    pair=s97.paired_states(joint)
    known=x[FIELD].isin((REF,ALT)).to_numpy()
    complete=s92.mask_for(x,s92.DEMOGRAPHICS)
    if not np.array_equal(known,s92.mask_for(x,("ethnicity",))):
        raise ValueError("Recognized ethnicity mapping changed")
    if np.any(complete & ~known):
        raise ValueError("Complete scope includes unrecognized ethnicity")
    k=x.loc[known].reset_index(drop=True)
    kp=pair[known]
    kc=complete[known]
    overlap,groups=direct_setup(k,kp)
    loose,_=direct_setup(k,kp,1)
    masks={"recognized_ethnicity":np.ones(len(k),dtype=bool),
           "recognized_demographics":kc,
           "exact_overlap":overlap,
           "recognized_demographics_exact_overlap":kc&overlap}
    target_n={name:int(kp[mask].sum()) for name,mask in masks.items()}
    out={"target_sizes":target_n,
         "exact_overlap_threshold_per_ethnicity_group":MIN_SUPPORT,
         "exact_overlap_n_at_least_one_per_group":int(kp[loose].sum()),
         "exact_overlap_fraction_of_recognized_ethnicity":float(kp[overlap].sum()/kp.sum()),
         "models":{}}
    # Reconcile each original additive fit on its original standardization
    # population BEFORE comparing models on shared target populations.
    training={"full":np.ones(len(x),dtype=bool),
              "recognized_ethnicity":known,"complete_demographics":complete}
    for scope,train in training.items():
        tx=x.loc[train].reset_index(drop=True)
        tp=pair[train]
        baseline=fit(tx,tp,"additive")
        original=weighted(predict(baseline,tx),tp.sum(axis=1))
        if prior92 is not None:
            old=prior92["analysis"][scope]
            expected=old["contrasts"][FIELD]["restricted_model_restricted_population"]
            if old["n"]!=int(tp.sum()) or any(abs(original[q]-expected[q])>1e-6 for q in original):
                raise ValueError("Original Step92 additive model did not reconcile")
        variants=["additive","ethnicity_interactions"]
        if scope!="complete_demographics":
            variants += ["recording_interactions","combined_interactions"]
        for variant in variants:
            name=scope+"__"+variant
            result={"training_n":int(tp.sum()),"formula":formula(prepare(tx),variant)}
            try:
                model=baseline if variant=="additive" else fit(tx,tp,variant)
            except FAILURES as e:
                result.update(status="withheld_unstable_or_rank_deficient",reason=type(e).__name__)
                out["models"][name]=result
                continue
            result.update(status="ok",targets={})
            if variant=="additive":
                result["original_scope_estimates"]=original
            for label,mask in masks.items():
                if scope=="complete_demographics" and not label.startswith("recognized_demographics"):
                    continue
                if not target_n[label]:
                    continue
                try:
                    t=k.loc[mask].reset_index(drop=True)
                    result["targets"][label]=weighted(predict(model,t),kp[mask].sum(axis=1))
                except FAILURES as e:
                    result["targets"][label]={"status":"not_estimable","reason":type(e).__name__}
            out["models"][name]=result
    strata={"training_n":int(kp.sum()),"targets":{}}
    for label,mask in masks.items():
        if not target_n[label]:
            continue
        try:
            t=k.loc[mask].reset_index(drop=True)
            strata["targets"][label]=weighted(stratified_predict(k,kp,t),kp[mask].sum(axis=1))
        except FAILURES as e:
            strata["targets"][label]={"status":"not_estimable","reason":type(e).__name__}
    strata["status"]="ok" if any("rule1" in v for v in strata["targets"].values()) else "withheld_unstable_or_rank_deficient"
    out["models"]["recognized_ethnicity__separate_P_held"]=strata
    out["direct_standardization"]={}
    for label in ("exact_overlap","recognized_demographics_exact_overlap"):
        if target_n[label]:
            out["direct_standardization"][label]=direct_rd(kp,groups,masks[label])
    return out


def self_test():
    from itertools import product
    x=pd.DataFrame(list(product(
        ("MALE","FEMALE"),("WHITE","BLACK_AFRICAN_AMERICAN","UNKNOWN_MISSING"),
        (REF,ALT,"UNKNOWN_MISSING"),("2020","2021"),("25TO34","35TO44"),(0,1),(0,1))),
        columns=("sex","race","ethnicity","year","age_band","P","held"))
    j=np.zeros((len(x),16),dtype=np.int64)
    for i,r in enumerate(x.itertuples(index=False)):
        a=20+3*r.P+2*(r.ethnicity==ALT)+2*(r.race=="WHITE")
        g=25+5*(r.ethnicity==ALT)+2*r.held
        j[i,[0,10,15]]=[100-a-g,g,a]
    result=analyze(x,j)
    assert result["exact_overlap_fraction_of_recognized_ethnicity"]==1
    d=result["direct_standardization"]["exact_overlap"]
    assert abs(d["rule1"]-2)<1e-10 and abs(d["rule2_minus_rule1"]-5)<1e-10
    assert result["models"]["recognized_ethnicity__additive"]["status"]=="ok"
    assert result["models"]["recognized_ethnicity__combined_interactions"]["status"]=="ok"
    # A sparse ethnicity group must exclude the whole stratum from the target.
    k=x[x.ethnicity.isin((REF,ALT))].reset_index(drop=True)
    pair=np.tile([50,20,30],(len(k),1))
    pair[0]=[1,1,1]
    mask,_=direct_setup(k,pair)
    assert not mask[0] and mask.sum()==len(k)-2
    print("Step98 synthetic model, exact support and direct-standardization checks: PASS")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--acknowledge")
    a=p.parse_args()
    if a.self_test:
        self_test()
        return
    if a.acknowledge!=s88.ACK:
        p.error("Internal review acknowledgement required")
    if OUTPUT.exists() or OUTPUT.is_symlink():
        p.error("Output already exists")
    prior=s97.read_reference(s92.OUTPUT,"STEP92_DEMOGRAPHIC_RESTRICTION_PRIVATE","step91_reconciliation")
    x,joint=s92.load()
    result=analyze(x,joint,prior)
    s88.save_private(OUTPUT,{"stage":"STEP98_ETHNICITY_MODEL_SENSITIVITY_PRIVATE",
        "step92_reconciliation":"PASS",
        "disclosure_status":"REVIEW_REQUIRED_CUMULATIVE_OUTPUTS",
        "uncertainty":"Point estimates only; paired bootstrap follows specification feasibility review",
        "interpretation":"Exploratory model and target sensitivity, not a test of correct model specification or clinical validity",
        "analysis":result})
    print("Step98: original Step92 additive estimates reconciled: PASS")
    print("Private model sensitivity report:",OUTPUT)
    print("Review cumulative disclosure before sharing.")

if __name__=="__main__":
    main()
