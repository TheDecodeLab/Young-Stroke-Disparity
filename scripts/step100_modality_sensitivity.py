#!/usr/bin/env python3
"""Step100: brain versus vascular imaging-code ascertainment sensitivity.

Verified frozen Step62/63/68 checkpoints only. No source ZIP scan.
Brain = CT_HEAD or MRI_BRAIN. Vascular = CTA_HEAD/NECK or MRA_HEAD/NECK.
Patient-level unions are formed before grouping; endpoints can overlap.
All four encounter rules are described. Rule 1/2 crude and standardized
contrasts, and vascular-minus-brain differences in paired changes, use
a common patient-independent joint bootstrap. Exploratory, pointwise
intervals; no validation of actual examinations or healthcare disparities.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
import json
import sqlite3

import numpy as np
import pandas as pd
from patsy import dmatrix
from scipy.special import expit

try:
    from scripts import step88_paired_demographic_rule_contrasts as s88
    from scripts import step91_four_rule_sensitivity as s91
    from scripts import step92_demographic_restriction_decomposition as s92
    from scripts import step93_encounter_linkage_and_ct_diagnostics as s93
    from scripts import step97_crude_demographic_capture as s97
except ModuleNotFoundError:
    import step88_paired_demographic_rule_contrasts as s88
    import step91_four_rule_sensitivity as s91
    import step92_demographic_restriction_decomposition as s92
    import step93_encounter_linkage_and_ct_diagnostics as s93
    import step97_crude_demographic_capture as s97

PRIVATE = s88.PRIVATE_ROOT / "step100_modality_sensitivity_private"
BRAIN = frozenset(("CT_HEAD","MRI_BRAIN"))
VASCULAR = frozenset(("CTA_HEAD","CTA_NECK","MRA_HEAD","MRA_NECK"))
OUTCOMES = ("brain","vascular","any")
LABELS = ("rule1","rule2","rule2_minus_rule1")
FAILURES = (ValueError, RuntimeError, np.linalg.LinAlgError)


def modality_states(mods,s68):
    if not set(mods) <= BRAIN | VASCULAR:
        raise ValueError("Unclassified modality")
    b=v=0
    for modality,mask in mods.items():
        if modality in BRAIN:
            b |= mask
        else:
            v |= mask
    return s91.rule_state(b,s68),s91.rule_state(v,s68)


def grouped(db,s68,s82):
    sql = """SELECT i.patient,i.cohort,substr(i.start,1,4),i.principal,
      p.yob,p.sex,p.race,p.ethnicity,
      EXISTS(SELECT 1 FROM main.ambiguous a WHERE a.patient=i.patient),
      f.modality,f.mask
      FROM main.idx i LEFT JOIN baseline.person p ON p.patient=i.patient
      LEFT JOIN capture.flags f ON f.cohort=i.cohort AND f.patient=i.patient
      WHERE i.cohort=? ORDER BY i.patient"""
    counts=defaultdict(Counter)
    prior=None
    info=None
    mods={}
    def flush():
        if info is None:
            return
        row=s82.classify_record(info,mods)
        key=tuple(row[k] for k in s82.COVS)
        b,v=modality_states(mods,s68)
        a=b|v
        if not all(s91.VALID[z] for z in (b,v,a)):
            raise ValueError("Non-nested modality rule state")
        if (a&1)!=row["any_imp"] or ((a>>1)&1)!=row["any_day0"]:
            raise ValueError("Any-code union disagrees with Step82")
        counts[key][(b,v)]+=1
    for person,cohort,yr,P,yob,sex,race,ethnicity,held,modality,mask in db.execute(sql,(s82.PRIMARY,)):
        if person!=prior:
            flush()
            prior=person
            info=(cohort,yr,P,yob,sex,race,ethnicity,held)
            mods={}
        if modality is not None:
            if modality in mods:
                raise ValueError("Duplicate patient modality")
            mods[modality]=int(mask)
    flush()
    if not counts:
        raise ValueError("Empty checkpoint")
    x=pd.DataFrame(list(counts),columns=s82.COVS)
    # Sparse joint (covariate, brain state, vascular state) counts.
    cells=np.array([(i,b,v,n) for i,c in enumerate(counts.values())
                    for (b,v),n in sorted(c.items())],dtype=np.int64)
    return x,cells


def marginals(cells,counts,size):
    """Exact marginals from one common joint draw, retaining co-capture."""
    i,b,v,_=cells.T
    out={}
    for label,state in zip(OUTCOMES,(b,v,b|v)):
        j=np.zeros((size,16),dtype=np.int64)
        np.add.at(j,(i,state),counts)
        if np.any(j[:,~s91.VALID]):
            raise ValueError("Invalid marginal rule states")
        out[label]=j
    return out


def load():
    oldx,oldj=s92.load()
    s62,s63,s64,s68,s82=s88.dependencies()
    if set(s62.CPT.values())!=BRAIN|VASCULAR or len(s62.CPT)!=14:
        raise ValueError("CPT14 modality codebook changed")
    paths=(s62.DB,s63.PRIVATE/s63.DATABASE,s68.PRIVATE/s68.DB)
    if any(p.is_symlink() or not p.is_file() for p in paths):
        raise ValueError("Missing or symlinked checkpoint")
    d62,d63,d68=[p.resolve() for p in paths]
    with closing(sqlite3.connect(d63.as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("ATTACH DATABASE ? AS baseline",(d62.as_uri()+"?mode=ro",))
        db.execute("ATTACH DATABASE ? AS capture",(d68.as_uri()+"?mode=ro",))
        db.execute("PRAGMA query_only=ON")
        s64.verify(db,d62,d63)
        meta=json.loads(db.execute("SELECT v FROM capture.meta WHERE k='frozen'").fetchone()[0])
        if (meta.get("policy")!=s68.POLICY or meta.get("s62")!=s68._snapshot(d62)
                or meta.get("s63")!=s68._snapshot(d63)):
            raise ValueError("Frozen source signature mismatch")
        state=db.execute("SELECT seen,done FROM capture.progress WHERE stage='procedure'").fetchone()
        if not state or state[1]!=1 or state[0]!=s82.EXPECTED_PROCEDURE_ROWS:
            raise ValueError("Incomplete source pass")
        x,cells=grouped(db,s68,s82)
    j=marginals(cells,cells[:,3],len(x))["any"]
    expected={tuple(row):v for row,v in zip(oldx.itertuples(index=False,name=None),oldj)}
    if len(x)!=len(expected):
        raise ValueError("Covariate strata changed")
    for row,v in zip(x.itertuples(index=False,name=None),j):
        key=tuple(row)
        if key not in expected or not np.array_equal(v,expected[key]):
            raise ValueError("Any-code joint states fail Step92 reconciliation")
    return x,cells


def labeled(v):
    return dict(zip(LABELS,map(float,v)))


def safe_pair(x,j,field,ref,alt):
    if not s91.supported(x,j,field,ref,alt):
        return False
    pair=s97.paired_states(j)
    return all(np.all(pair[x[field].to_numpy()==level].sum(axis=0)>=s88.THRESHOLD)
               for level in (ref,alt))


def prepare(x,cells,observed):
    masks={"full":np.ones(len(x),dtype=bool),
           "recognized_ethnicity":s92.mask_for(x,("ethnicity",)),
           "complete_demographics":s92.mask_for(x,s92.DEMOGRAPHICS)}
    plans={}
    descriptions={}
    for scope,mask in masks.items():
        tx=x.loc[mask].reset_index(drop=True)
        terms=[f"C({c})" for c in (*s92.DEMOGRAPHICS,"year","age_band")
               if tx[c].nunique()>1]
        terms += [c for c in ("P","held") if tx[c].nunique()>1]
        design=dmatrix("+".join(terms) or "1",tx,return_type="dataframe")
        X=design.to_numpy(float)
        if np.linalg.matrix_rank(X)!=X.shape[1]:
            raise ValueError("Rank-deficient observed design")
        plans[scope]=(mask,tx,X,{})
        descriptions[scope]={"n":int(observed["any"][mask].sum()),"outcomes":{}}
        for outcome,j in observed.items():
            js=j[mask]
            n=int(js.sum())
            events=js.sum(axis=0)@s91.STATES
            # Private report still applies preliminary count support.
            count_result={}
            for q,e in zip(s91.RULES,events):
                count_result[q]=({"n":int(e),"pct":100*float(e)/n}
                                 if min(e,n-e)>=s88.THRESHOLD
                                 else {"status":"withheld_small_cell"})
            support={}
            withheld=[]
            for f,r,a in s88.COMPARISONS:
                if not safe_pair(tx,js,f,r,a):
                    withheld.append(f)
                    continue
                mats=s88.counterfactual_designs(tx,design.design_info,f,r,a)
                idx=[tx[f].to_numpy()==v for v in (r,a)]
                support[f]=(mats,idx)
            plans[scope][3][outcome]=support
            descriptions[scope]["outcomes"][outcome]={"capture":count_result,
                                                          "withheld":withheld}
    return plans,descriptions


def evaluate(joint,plans,strict=False):
    result={}
    for scope,(mask,tx,X,supports) in plans.items():
        for outcome,support in supports.items():
            if not support:
                continue
            pair=s97.paired_states(joint[outcome][mask])
            n=pair.sum(axis=1)
            total=int(n.sum())
            for field,(_,idx) in support.items():
                try:
                    c=np.stack([pair[z].sum(axis=0) for z in idx])
                    _,rd=s97.differences(c)
                    result[scope,outcome,field,"crude"]=np.array([rd[0],rd[1],rd[2]])
                except FAILURES:
                    if strict:
                        raise
            try:
                if np.linalg.matrix_rank(X[n>0])!=X.shape[1]:
                    raise ValueError("Rank-deficient resampled design")
                beta=[s88.fit_grouped(X,n,pair[:,2]),
                      s88.fit_grouped(X,n,pair[:,1]+pair[:,2])]
                for field,((a,b),_) in support.items():
                    rd=np.array([100*float(n@(expit(b@v)-expit(a@v)))/total for v in beta])
                    result[scope,outcome,field,"adjusted"]=np.r_[rd,rd[1]-rd[0]]
            except FAILURES:
                if strict:
                    raise
    # Compare changes, not independent endpoints: same people and draws.
    for scope in plans:
        for field,_,_ in s88.COMPARISONS:
            for kind in ("crude","adjusted"):
                b=result.get((scope,"brain",field,kind))
                v=result.get((scope,"vascular",field,kind))
                if b is not None and v is not None:
                    result[scope,"vascular_minus_brain",field,kind]=v-b
    return result


def reconcile(observed,plans,point,prior91,prior92,prior93):
    for scope,ref in (("full","quality"),("complete_demographics","complete_demographics")):
        mask=plans[scope][0]
        old=prior91["analysis"][ref]
        a=observed["any"][mask]
        if old["valid_bootstraps"]!=1999 or old["n"]!=int(a.sum()):
            raise ValueError("Step91 population mismatch")
        if list(a.sum(axis=0)@s91.STATES)!=[old["counts"][r] for r in s91.RULES]:
            raise ValueError("Step91 capture totals mismatch")
    # The Step93 brain union is head CT plus MRI without head CT.
    b=observed["brain"].sum(axis=0)@s91.STATES
    old=prior93["analysis"]["full"]["modality_partition"]
    if list(b)!=[old[r]["head_CT_code"]+old[r]["brain_MRI_without_head_CT_code"]
                 for r in s91.RULES]:
        raise ValueError("Brain imaging fails Step93 reconciliation")
    for scope in plans:
        old=prior92["analysis"][scope]
        if old["n"]!=int(observed["any"][plans[scope][0]].sum()):
            raise ValueError("Step92 restriction population mismatch")
        for f,c in old["contrasts"].items():
            expected=c["restricted_model_restricted_population"]
            key=(scope,"any",f,"adjusted")
            if key not in point or not np.allclose(point[key],[expected[q] for q in LABELS],
                                                 atol=1e-6,rtol=0):
                raise ValueError("Any-code adjusted estimates fail Step92 reconciliation")


def analyze(x,cells,draws,seed,refs=None,verbose=False):
    if not 19<=draws<=5000:
        raise ValueError("Bootstrap count must be 19..5000")
    if np.any(cells[:,3]<=0):
        raise ValueError("Nonpositive sparse cell")
    observed=marginals(cells,cells[:,3],len(x))
    plans,descriptions=prepare(x,cells,observed)
    point=evaluate(observed,plans,strict=True)
    if refs is not None:
        reconcile(observed,plans,point,*refs)
    N=int(cells[:,3].sum())
    prob=cells[:,3]/N
    rng=np.random.default_rng(seed)
    samples={key:[] for key in point}
    for i in range(draws):
        rep=rng.multinomial(N,prob)
        val=evaluate(marginals(cells,rep,len(x)),plans)
        for key,v in val.items():
            if key in samples and np.isfinite(v).all():
                samples[key].append(v)
        if verbose and ((i+1)%100==0 or i+1==draws):
            print(f"Step100 bootstrap {i+1}/{draws}",flush=True)
    minimum=max(19,int(np.ceil(.95*draws)))
    for (scope,outcome,field,kind),v in point.items():
        n=len(samples[scope,outcome,field,kind])
        row={"valid_bootstraps":n,
             "status":"ok" if n>=minimum else "insufficient_valid_bootstraps"}
        if n>=minimum:
            lo,hi=np.percentile(samples[scope,outcome,field,kind],[2.5,97.5],axis=0)
        for k,e in enumerate(v):
            row[LABELS[k]]={"estimate":float(e)}
            if n>=minimum:
                row[LABELS[k]].update(ci_low=float(lo[k]),ci_high=float(hi[k]))
        descriptions[scope]["outcomes"].setdefault(outcome,{}).setdefault(
            "contrasts",{}).setdefault(field,{})[kind]=row
    return descriptions


def self_test():
    from itertools import product
    from types import SimpleNamespace
    bits=SimpleNamespace(IMP=1,ED=2,NONIMP_DAY0=16,NONIMP_PRE2=8)
    assert modality_states({"CT_HEAD":1,"MRI_BRAIN":16,"CTA_HEAD":16},bits)==(15,10)
    x=pd.DataFrame(list(product(
        ("MALE","FEMALE"),("WHITE","BLACK_AFRICAN_AMERICAN","UNKNOWN_MISSING"),
        ("NOT_HISPANIC_LATINO","HISPANIC_LATINO","UNKNOWN_MISSING"),
        ("2020","2021"),("25TO34","35TO44"),(0,1),(0,1))),
        columns=("sex","race","ethnicity","year","age_band","P","held"))
    # Fabricated co-capture states: overlapping outcomes and different
    # ethnicity-specific gain. All group sizes are deliberately supported.
    cells=[]
    rng=np.random.default_rng(100)
    for i,r in enumerate(x.itertuples(index=False)):
        h=int(r.ethnicity=="HISPANIC_LATINO")
        states=((0,0),(15,0),(0,15),(10,0),(0,10),(15,15),(10,10))
        weights=np.array([50,20,10,15+2*h,10+5*h,20,10],dtype=float)
        # Avoid perfectly fitted grouped proportions in the synthetic
        # fixture while retaining positive support and co-capture.
        counts=rng.multinomial(500,weights/weights.sum())
        for (b,v),n in zip(states,counts):
            if n:
                cells.append((i,b,v,int(n)))
    cells=np.asarray(cells,dtype=np.int64)
    obs=marginals(cells,cells[:,3],len(x))
    totals={k:j.sum(axis=0)@s91.STATES for k,j in obs.items()}
    assert np.all(totals["any"]<=totals["brain"]+totals["vascular"])
    assert np.all(totals["any"]>=totals["brain"])
    assert np.any(totals["any"]<totals["brain"]+totals["vascular"])
    r=analyze(x,cells,19,23)
    o=r["full"]["outcomes"]
    for kind in ("crude","adjusted"):
        b=o["brain"]["contrasts"]["ethnicity"][kind]
        v=o["vascular"]["contrasts"]["ethnicity"][kind]
        d=o["vascular_minus_brain"]["contrasts"]["ethnicity"][kind]
        assert d["valid_bootstraps"]==19
        assert abs(d["rule2_minus_rule1"]["estimate"]-(
            v["rule2_minus_rule1"]["estimate"]-b["rule2_minus_rule1"]["estimate"]))<1e-10
    print("Step100 synthetic modality unions, shared resampling and contrasts: PASS")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--acknowledge")
    p.add_argument("--bootstrap",type=int,default=1999)
    p.add_argument("--seed",type=int,default=20261216)
    a=p.parse_args()
    if a.self_test:
        self_test()
        return
    if a.acknowledge!=s88.ACK or not 19<=a.bootstrap<=5000:
        p.error("Internal review acknowledgement and valid bootstrap count required")
    output=PRIVATE/f"modality_sensitivity_b{a.bootstrap}_LOCAL_ONLY.json"
    if output.exists() or output.is_symlink():
        p.error("Output already exists")
    refs=(
        s97.read_reference(s92.SOURCE,"STEP91_FOUR_RULE_PRIVATE","step88_reconciliation"),
        s97.read_reference(s92.OUTPUT,"STEP92_DEMOGRAPHIC_RESTRICTION_PRIVATE","step91_reconciliation"),
        s97.read_reference(s93.OUTPUT,"STEP93_ENCOUNTER_CT_DIAGNOSTICS_PRIVATE","step91_reconciliation"),
    )
    x,cells=load()
    result=analyze(x,cells,a.bootstrap,a.seed,refs,verbose=True)
    s88.save_private(output,{"stage":"STEP100_MODALITY_SENSITIVITY_PRIVATE",
        "step91_step92_step93_reconciliation":"PASS",
        "disclosure_status":"REVIEW_REQUIRED_CUMULATIVE_OUTPUTS",
        "definitions":{"brain":sorted(BRAIN),"vascular":sorted(VASCULAR),
                       "any":"patient-level union of brain and vascular"},
        "uncertainty":"Nominal pointwise percentile 95% intervals, common patient-independent bootstrap of joint modality and encounter-rule states",
        "interpretation":"Overlapping recorded-code endpoints; not clinical imaging receipt, causal disparities, or cluster-adjusted inference",
        "requested_bootstraps":a.bootstrap,"seed":a.seed,"analysis":result})
    print("Step100: Step91/92/93 and modality union reconciliation: PASS")
    print("Private aggregate report:",output)
    print("Review cumulative disclosure before sharing.")

if __name__=="__main__":
    main()
