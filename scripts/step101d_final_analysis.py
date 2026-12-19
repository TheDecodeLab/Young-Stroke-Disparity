#!/usr/bin/env python3
"""Step101D: local-only PCS vocabulary sensitivity and reperfusion plausibility.

No raw source scan. Keep CPT14 fixed. Index-only PCS augmentation applies
identically across all four encounter rules. Shared patient-independent
bootstrap for crude/adjusted vocabulary differences within rules 1 and 2.
Treatment subgroup estimates are descriptive, not clinical validation.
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
    from scripts import step101c_final_procedure_extraction as s101
except ModuleNotFoundError:
    import step88_paired_demographic_rule_contrasts as s88
    import step91_four_rule_sensitivity as s91
    import step92_demographic_restriction_decomposition as s92
    import step101c_final_procedure_extraction as s101

PRIVATE=s88.PRIVATE_ROOT/"step101d_final_analysis_private"
POLICY="STEP101D_PAIRED_VOCABULARY_AND_REPERFUSION_PRIVATE_V1"
ENDPOINTS=("brain_CPT","brain_core","brain_head","vascular_CPT","vascular_expanded",
           "any_CPT","any_core","any_head")
PAIRS=(("brain_CPT","brain_core"),("brain_CPT","brain_head"),
       ("brain_core","brain_head"),("vascular_CPT","vascular_expanded"),
       ("any_CPT","any_core"),("any_CPT","any_head"))
SCOPES=("full","recognized_ethnicity","complete_demographics")
MIN=s88.THRESHOLD
FAILURES=(ValueError,RuntimeError,np.linalg.LinAlgError)


def first(*dates):
    return min((d for d in dates if d is not None),default=None)


def endpoints(d,rule):
    b=d.get(("CPT_brain",rule)); v=d.get(("CPT_vascular",rule))
    p=d.get(("PCS_brain_core",1)); h=d.get(("PCS_head_region_sensitivity",1))
    a=d.get(("PCS_arterial_sensitivity",1))
    return (b,first(b,p),first(b,p,h),v,first(v,a),
            first(b,v),first(b,v,p,a),first(b,v,p,h,a))


def partition(cpt,pcs):
    # neither, CPT only, PCS only, both. Boolean inputs.
    return int(bool(cpt))+2*int(bool(pcs))


def safe_rate(k,n):
    if n<2*MIN or min(k,n-k)<MIN:
        return {"status":"withheld_small_cell"}
    return {"n":int(k),"pct":100*float(k)/n}


def safe_partition(counts,labels):
    n=sum(counts)
    if min(counts)<MIN:
        return {"status":"withheld_small_cell"}
    return {k:{"n":int(v),"pct":100*float(v)/n} for k,v in zip(labels,counts)}


def population(row):
    return (True,row["ethnicity"] not in s91.MISSING,
            not any(row[f] in s91.MISSING for f in s92.DEMOGRAPHICS))


def summarize_records(records):
    """Input only in memory: coarse covariates, earliest date flags, end quality.
    No identifiers in output. Joint pattern grouped before model fitting.
    """
    patterns=defaultdict(Counter)
    capture=defaultdict(Counter)
    overlap=defaultdict(Counter)
    treatment=defaultdict(Counter)
    sizes=Counter()
    subgroup_sizes=Counter()
    for row,d,recorded_end in records:
        key=tuple(row[c] for c in (*s92.DEMOGRAPHICS,"year","age_band","P","held"))
        rule_values=[endpoints(d,r) for r in range(1,5)]
        bits=np.array([[v is not None for v in r] for r in rule_values],dtype=int)
        if (np.any(bits[0]>bits[1]) or np.any(bits[0]>bits[2])
                or np.any(bits[1]>bits[3]) or np.any(bits[2]>bits[3])):
            raise ValueError("Rule nesting invalid")
        for i,j in ((0,1),(1,2),(3,4),(5,6),(6,7)):
            if np.any(bits[:,i]>bits[:,j]):
                raise ValueError("Vocabulary nesting invalid")
        state=tuple(bits[:2].ravel())
        patterns[key][state]+=1
        scopes=[s for s,keep in zip(SCOPES,population(row)) if keep]
        if recorded_end:
            scopes.append("recorded_end_subset")
        for scope in scopes:
            sizes[scope]+=1
            for r,ds in enumerate(rule_values,1):
                for name,val in zip(ENDPOINTS,ds):
                    capture[scope,r][name]+=int(val is not None)
                p=d.get(("PCS_brain_core",1))
                h=d.get(("PCS_head_region_sensitivity",1))
                a=d.get(("PCS_arterial_sensitivity",1))
                for name,cpt,pcs in (
                    ("brain_core",ds[0],p),("brain_head",ds[0],first(p,h)),
                    ("vascular_expanded",ds[3],a),("any_core",ds[5],first(p,a)),
                    ("any_head",ds[5],first(p,h,a))):
                    overlap[scope,r,name][partition(cpt,pcs)]+=1
        ci=d.get(("CPT_reperfusion",1)); ce=d.get(("CPT_reperfusion",3))
        p=d.get(("PCS_reperfusion",1))
        if ci is not None and (ce is None or ce>ci):
            raise ValueError("Reperfusion strict linkage nesting invalid")
        groups={"CPT_index":ci,"PCS_index":p,"either_index":first(ci,p),
                "both_index":first(ci,p) if ci and p else None,
                "either_index_or_unique_ED":first(ce,p),
                "either_index_recorded_end":first(ci,p) if recorded_end else None}
        for group,t in groups.items():
            if t is None:
                continue
            subgroup_sizes[group]+=1
            for r,ds in enumerate(rule_values,1):
                for j in (0,1,2):
                    day=ds[j]
                    category=(3 if day is None else 0 if day<t else 1 if day==t else 2)
                    treatment[group,r,ENDPOINTS[j]][category]+=1
    if not patterns:
        raise ValueError("Empty cohort")
    x=pd.DataFrame(list(patterns),columns=(*s92.DEMOGRAPHICS,"year","age_band","P","held"))
    index=[]; states=[]; counts=[]
    for i,c in enumerate(patterns.values()):
        for state,n in sorted(c.items()):
            index.append(i);states.append(state);counts.append(n)
    descriptions={}
    for scope,n in sizes.items():
        byrule={}
        for r in range(1,5):
            c=capture[scope,r]
            byrule[f"rule{r}"]={"capture":{k:safe_rate(c[k],n) for k in ENDPOINTS},
                "overlap":{}}
            for name in ("brain_core","brain_head","vascular_expanded","any_core","any_head"):
                ct=[overlap[scope,r,name][j] for j in range(4)]
                if sum(ct)!=n or ct[1]+ct[2]+ct[3]!=c[name]:
                    raise ValueError("Code-system partition failed")
                byrule[f"rule{r}"]["overlap"][name]=safe_partition(ct,("neither","CPT_only","PCS_only","both"))
        descriptions[scope]={"n":n,"rules":byrule}
    plausibility={}
    for group in ("CPT_index","PCS_index","either_index","both_index",
                  "either_index_or_unique_ED","either_index_recorded_end"):
        n=subgroup_sizes[group]
        if n<2*MIN:
            plausibility[group]={"status":"withheld_small_group"}
            continue
        rules={}
        for r in range(1,5):
            rules[f"rule{r}"]={}
            for name in ENDPOINTS[:3]:
                ct=[treatment[group,r,name][j] for j in range(4)]
                if sum(ct)!=n:
                    raise ValueError("Treatment timing partition failed")
                rules[f"rule{r}"][name]={
                    "any_recorded":safe_rate(n-ct[3],n),
                    "strictly_before_or_same_date":safe_rate(ct[0]+ct[1],n),
                    "earliest_date_partition":safe_partition(ct,("strictly_before","same_date","strictly_after","no_code"))}
        plausibility[group]={"n":n,"rules":rules}
    return x,np.array(index,dtype=int),np.array(states,dtype=int),np.array(counts,dtype=np.int64),descriptions,plausibility


def load():
    s62,s63,s64,s68,s82=s88.dependencies()
    book,digest=s101.codebook()
    s92.load()
    paths=(s62.DB,s63.PRIVATE/s63.DATABASE,s68.PRIVATE/s68.DB,s101.FOLDER/s101.DB,s101.FOLDER/s101.REPORT)
    if any(p.is_symlink() or not p.is_file() for p in paths):
        raise ValueError("Missing or symlinked frozen input")
    d62,d63,d68,local,report=[p.resolve() for p in paths]
    receipt=json.loads(report.read_text())
    if (receipt.get("stage")!=s101.POLICY or
        receipt.get("CPT14_patient_modality_mask_reconciliation")!="PASS" or
        receipt.get("earliest_CPT_date_presence_reconciliation")!="PASS" or
        receipt.get("procedure_source_rows_read")!=s82.EXPECTED_PROCEDURE_ROWS):
        raise ValueError("Step101C receipt not complete")
    with closing(sqlite3.connect(d63.as_uri()+"?mode=ro",uri=True)) as main, closing(sqlite3.connect(local.as_uri()+"?mode=ro",uri=True)) as db:
        main.execute("ATTACH DATABASE ? AS baseline",(d62.as_uri()+"?mode=ro",))
        main.execute("ATTACH DATABASE ? AS capture",(d68.as_uri()+"?mode=ro",))
        main.execute("PRAGMA query_only=ON"); db.execute("PRAGMA query_only=ON")
        s64.verify(main,d62,d63)
        stamp=json.loads(db.execute("SELECT v FROM meta WHERE k='frozen'").fetchone()[0])
        if stamp!=receipt["metadata"] or stamp.get("codebook_audit_sha256")!=digest or any(
            stamp.get(k)!=s68._snapshot(p) for k,p in (("s62",d62),("s63",d63),("s68",d68))):
            raise ValueError("Extraction receipt or source provenance changed")
        if db.execute("SELECT v FROM meta WHERE k='reconciled'").fetchone()!=("PASS",) or s62.progress(db,"procedure")!=(s82.EXPECTED_PROCEDURE_ROWS,1):
            raise ValueError("Extraction checkpoint incomplete")
        s101.reconcile(db,main,s82.PRIMARY,s68)
        subjects=s101.subject_map(main,s68,s82.PRIMARY)
        dates=defaultdict(dict)
        for p,role,r,day in db.execute("SELECT * FROM earliest"):
            if p not in subjects or s62.parsedate(day)!=day:
                raise ValueError("Invalid checkpoint date or patient")
            dates[p][role,r]=day
        def records():
            sql="""SELECT i.patient,i.cohort,substr(i.start,1,4),i.principal,p.yob,p.sex,p.race,p.ethnicity,
            EXISTS(SELECT 1 FROM main.ambiguous a WHERE a.patient=i.patient)
            FROM idx i LEFT JOIN baseline.person p ON p.patient=i.patient WHERE i.cohort=? ORDER BY i.patient"""
            for p,*info in main.execute(sql,(s82.PRIMARY,)):
                yield s82.classify_record(tuple(info),{}),dates.get(p,{}),subjects[p]["recorded_end"]
        result=summarize_records(records())
    if result[3].sum()!=receipt["primary_cohort_n"]:
        raise ValueError("Primary cohort size mismatch")
    return result


def grouped_counts(index,states,counts,m):
    n=np.bincount(index,weights=counts,minlength=m).astype(np.int64)
    y=np.zeros((m,states.shape[1]),dtype=np.int64)
    np.add.at(y,index,states*counts[:,None])
    return n,y


def build(x,index,states,counts):
    n,y=grouped_counts(index,states,counts,len(x))
    plans={}
    for scope in SCOPES:
        mask=s92.mask_for(x,s92.RESTRICTIONS[scope])
        tx=x.loc[mask].reset_index(drop=True)
        terms=[f"C({c})" for c in (*s92.DEMOGRAPHICS,"year","age_band") if tx[c].nunique()>1]
        terms += [c for c in ("P","held") if tx[c].nunique()>1]
        design=dmatrix("+".join(terms) or "1",tx,return_type="dataframe")
        X=design.to_numpy(float)
        if np.linalg.matrix_rank(X)!=X.shape[1]:
            raise ValueError("Rank-deficient original design")
        contrasts={}
        for f,ref,alt in s88.COMPARISONS:
            idx=[tx[f].to_numpy()==z for z in (ref,alt)]
            # Same support for both outcome definitions; gain must be observed.
            if any(any(n[mask][z & (tx.P.to_numpy()==p) & (tx.held.to_numpy()==h)].sum()<MIN
                       for p,h in tx[["P","held"]].drop_duplicates().itertuples(index=False,name=None))
                   for z in idx):
                continue
            mats=s88.counterfactual_designs(tx,design.design_info,f,ref,alt)
            contrasts[f]=(idx,mats)
        pairs={}
        for rule in (1,2):
            for base,aug in PAIRS:
                a=(rule-1)*len(ENDPOINTS)+ENDPOINTS.index(base)
                b=(rule-1)*len(ENDPOINTS)+ENDPOINTS.index(aug)
                allowed=[]
                for f,(idx,_) in contrasts.items():
                    if all(min(int(y[mask][z,a].sum()),int((y[mask][z,b]-y[mask][z,a]).sum()),
                               int((n[mask][z]-y[mask][z,b]).sum()))>=MIN for z in idx):
                        allowed.append(f)
                if allowed:
                    pairs[rule,base,aug]=(a,b,allowed)
        plans[scope]=(mask,X,contrasts,pairs)
    return plans


def evaluate(n,y,plans):
    out={}
    for scope,(mask,X,contrasts,pairs) in plans.items():
        w=n[mask]; k=y[mask]
        if not len(w) or w.sum()==0:
            continue
        needed={i for a,b,_ in pairs.values() for i in (a,b)}
        beta={}
        if np.linalg.matrix_rank(X[w>0])==X.shape[1]:
            for i in needed:
                try:
                    beta[i]=s88.fit_grouped(X,w,k[:,i])
                except FAILURES:
                    pass
        for (rule,base,aug),(a,b,allowed) in pairs.items():
            for f in allowed:
                idx,(ref,alt)=contrasts[f]
                if all(w[z].sum()>0 for z in idx):
                    vals=[100*(k[idx[1],i].sum()/w[idx[1]].sum()-k[idx[0],i].sum()/w[idx[0]].sum()) for i in (a,b)]
                    out[scope,rule,base,aug,f,"crude"]=np.array([*vals,vals[1]-vals[0]])
                if a in beta and b in beta:
                    vals=[100*float(w@(expit(alt@beta[i])-expit(ref@beta[i])))/w.sum() for i in (a,b)]
                    out[scope,rule,base,aug,f,"adjusted"]=np.array([*vals,vals[1]-vals[0]])
    return out


def model(x,index,states,counts,draws,seed):
    plans=build(x,index,states,counts)
    point=evaluate(*grouped_counts(index,states,counts,len(x)),plans)
    samples={k:[] for k in point}
    N=int(counts.sum()); rng=np.random.default_rng(seed)
    for i in range(draws):
        rep=rng.multinomial(N,counts/N)
        for k,v in evaluate(*grouped_counts(index,states,rep,len(x)),plans).items():
            if k in samples and np.isfinite(v).all():
                samples[k].append(v)
        if (i+1)%100==0 or i+1==draws:
            print(f"Step101D bootstrap {i+1}/{draws}",flush=True)
    result={}
    minimum=max(19,int(np.ceil(.95*draws)))
    for scope,(_,_,_,pairs) in plans.items():
        result[scope]={}
        for rule,base,aug in ((r,a,b) for r in (1,2) for a,b in PAIRS):
            support=pairs.get((rule,base,aug),(None,None,[]))[2]
            obj={"withheld_support":[f for f,_,_ in s88.COMPARISONS if f not in support],"contrasts":{}}
            for f in support:
                obj["contrasts"][f]={}
                for kind in ("crude","adjusted"):
                    key=(scope,rule,base,aug,f,kind)
                    if key not in point:
                        obj["contrasts"][f][kind]={"status":"observed_fit_failed"}
                        continue
                    v=point[key]; b=samples[key]; valid=len(b)
                    row={"valid_bootstraps":valid,"status":"ok" if valid>=minimum else "insufficient_valid_bootstraps"}
                    if valid>=minimum:
                        lo,hi=np.percentile(b,[2.5,97.5],axis=0)
                    for j,label in enumerate(("baseline_RD_pp","expanded_RD_pp","expansion_change_pp")):
                        row[label]={"estimate":float(v[j])}
                        if valid>=minimum:
                            row[label].update(ci_low=float(lo[j]),ci_high=float(hi[j]))
                    obj["contrasts"][f][kind]=row
            result[scope].setdefault(f"rule{rule}",{})[base+"_to_"+aug]=obj
    return result


def self_test():
    from itertools import product
    rng=np.random.default_rng(12)
    records=[]
    for sex,race,eth,yr,age,P,held in product(
        ("MALE","FEMALE"),("WHITE","BLACK_AFRICAN_AMERICAN","UNKNOWN_MISSING"),
        ("HISPANIC_LATINO","NOT_HISPANIC_LATINO","UNKNOWN_MISSING"),
        ("2020","2021"),("25TO34","35TO44"),(0,1),(0,1)):
        row=dict(zip((*s92.DEMOGRAPHICS,"year","age_band","P","held"),(sex,race,eth,yr,age,P,held)))
        for _ in range(50):
            d={}
            for role in ("CPT_brain","CPT_vascular"):
                a,b=rng.random(2)
                if a<.3:
                    d.update({(role,r):"20200101" for r in range(1,5)})
                elif b<.35:
                    d.update({(role,r):"20200101" for r in (2,4)})
            for role in ("PCS_brain_core","PCS_head_region_sensitivity","PCS_arterial_sensitivity","PCS_reperfusion"):
                if rng.random()<.2:
                    d[role,1]="20200102"
            if rng.random()<.2:
                d["CPT_reperfusion",1]=d["CPT_reperfusion",3]="20200102"
            records.append((row,d,True))
    x,i,s,n,desc,t=summarize_records(records)
    assert n.sum()==len(records)
    assert desc["full"]["n"]==len(records)
    assert t["either_index"]["n"]>=t["PCS_index"]["n"]
    result=model(x,i,s,n,19,12)
    rd=result["full"]["rule1"]["brain_CPT_to_brain_core"]["contrasts"]["ethnicity"]["adjusted"]
    assert rd["valid_bootstraps"]==19
    assert abs(rd["expanded_RD_pp"]["estimate"]-rd["baseline_RD_pp"]["estimate"]-rd["expansion_change_pp"]["estimate"])<1e-10
    print("Step101D synthetic vocabulary, treatment partitions and paired model: PASS")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--bootstrap",type=int,default=1999)
    p.add_argument("--seed",type=int,default=20261216)
    p.add_argument("--acknowledge")
    a=p.parse_args()
    if a.self_test:
        self_test()
        return
    if a.acknowledge!=s88.ACK or not 19<=a.bootstrap<=5000:
        p.error("Internal review acknowledgement and 19..5000 bootstrap draws required")
    out=PRIVATE/f"step101d_analysis_b{a.bootstrap}_LOCAL_ONLY.json"
    if out.exists() or out.is_symlink():
        p.error("Output already exists")
    x,i,s,n,desc,t=load()
    result=model(x,i,s,n,a.bootstrap,a.seed)
    s88.save_private(out,{"stage":POLICY,"step101c_reconciliation":"PASS",
        "requested_bootstraps":a.bootstrap,"seed":a.seed,"capture":desc,
        "vocabulary_contrasts":result,"reperfusion_plausibility":t,
        "disclosure_status":"REVIEW_REQUIRED_CUMULATIVE_PRIVATE_AGGREGATES",
        "limitations":"Index-only PCS, encounter end as discharge proxy. Arterial CT/MRI codes are not verified angiography. Same-date imaging cannot establish temporal order. Reperfusion-coded subgroups do not establish performed treatment or imaging. Nominal patient-independent bootstrap; no HCO clustering.",
        "interpretation":"any_core adds brain-specific and arterial PCS; any_head also adds head-region PCS. Recorded-end subset descriptive only. Paired vocabulary change is expanded minus baseline RD within a fixed encounter rule."})
    print("Step101D: frozen CPT reconciliation and local analysis: PASS")
    print("Private aggregate report:",out)
    print("No raw source rows read. Review cumulative disclosure before sharing.")

if __name__=="__main__":
    main()
