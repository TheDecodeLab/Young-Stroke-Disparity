#!/usr/bin/env python3
"""Local-only four-rule sensitivity using frozen Step62/63/68 data.

Default: point estimates and feasibility. Optional joint bootstrap; no source ZIP.
Run from the repository root. Never export patient-level rows or private JSON to Git.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import numpy as np
import pandas as pd
from patsy import dmatrix, build_design_matrices
from scipy.special import expit

RULES = ('rule1', 'rule2', 'rule3', 'rule4')
STATES = np.array([[int(bool(m & (1 << i))) for i in range(4)] for m in range(16)], dtype=int)
VALID = (STATES[:,0] <= STATES[:,1]) & (STATES[:,0] <= STATES[:,2]) & (STATES[:,1] <= STATES[:,3]) & (STATES[:,2] <= STATES[:,3])
MISSING = {'UNKNOWN_MISSING', 'OTHER_OR_UNMAPPED'}


def rule_state(mask, s68):
    bits = (s68.IMP, s68.IMP | s68.NONIMP_DAY0, s68.IMP | s68.ED,
            s68.IMP | s68.ED | s68.NONIMP_DAY0 | s68.NONIMP_PRE2)
    return sum(int(bool(mask & b)) << i for i, b in enumerate(bits))


def grouped(db, s68, s82):
    sql = '''SELECT i.patient,i.cohort,substr(i.start,1,4),i.principal,
      p.yob,p.sex,p.race,p.ethnicity,
      CASE WHEN EXISTS(SELECT 1 FROM main.ambiguous a WHERE a.patient=i.patient) THEN 1 ELSE 0 END,
      f.modality,f.mask
      FROM main.idx i LEFT JOIN baseline.person p ON p.patient=i.patient
      LEFT JOIN capture.flags f ON f.cohort=i.cohort AND f.patient=i.patient
      WHERE i.cohort=? ORDER BY i.patient'''
    counts = defaultdict(Counter)
    prior = None
    info = None
    mods = {}
    def flush():
        if info is None:
            return
        row = s82.classify_record(info, mods)
        key = tuple(row[k] for k in s82.COVS)
        mask = 0
        for b in mods.values():
            mask |= b
        state = rule_state(mask, s68)
        if not VALID[state] or (state & 1) != row['any_imp'] or ((state >> 1) & 1) != row['any_day0']:
            raise ValueError('Four-rule nesting or Step82 mapping mismatch')
        counts[key][state] += 1
    for person,cohort,yr,P,yob,sex,race,ethnicity,held,modality,mask in db.execute(sql,(s82.PRIMARY,)):
        if person != prior:
            flush()
            prior = person
            info = (cohort,yr,P,yob,sex,race,ethnicity,held)
            mods = {}
        if modality is not None:
            if modality in mods:
                raise ValueError('Duplicate modality')
            mods[modality] = int(mask)
    flush()
    if not counts:
        raise ValueError('Empty indexed cohort')
    x = pd.DataFrame(list(counts), columns=s82.COVS)
    joint = np.array([[c[j] for j in range(16)] for c in counts.values()],dtype=np.int64)
    return x,joint


def supported(x, joint, field, ref, alt, rules=(0,1)):
    n = joint.sum(axis=1)
    k = joint @ STATES
    for level in (ref,alt):
        idx = (x[field] == level).to_numpy()
        den = int(n[idx].sum())
        events = k[idx].sum(axis=0)
        if den < 22 or np.any(events[list(rules)] < 11) or np.any(den-events[list(rules)] < 11):
            return False
        # Match the original minimum support rule, only within present P/held strata.
        for p,h in x[['P','held']].drop_duplicates().itertuples(index=False,name=None):
            if n[idx & (x.P.to_numpy()==p) & (x.held.to_numpy()==h)].sum() < 11:
                return False
        for j in rules:
            if j == 0:
                continue
            gain = int(events[j]-events[0])
            if min(gain,den-gain) < 11:
                return False
    return True


def analyze(x,joint,s88,draws,seed):
    n=joint.sum(axis=1); N=int(n.sum()); k=joint @ STATES
    # Constant P or held is omitted only in restricted scopes.
    terms=[f'C({c})' for c in ('sex','race','ethnicity','year','age_band') if x[c].nunique()>1]
    terms += [c for c in ('P','held') if x[c].nunique()>1]
    design=dmatrix('+'.join(terms) or '1',x,return_type='dataframe')
    X=design.to_numpy(float)
    if np.linalg.matrix_rank(X)!=X.shape[1]:
        raise ValueError('Rank-deficient scope design')
    contrasts={}; withheld=[]; allowed={}
    for f,r,a in s88.COMPARISONS:
        if not supported(x,joint,f,r,a):
            withheld.append(f); continue
        mats=[]
        for v in (r,a):
            cf=x.copy();cf[f]=v
            mats.append(np.asarray(build_design_matrices([design.design_info],cf)[0],dtype=float))
        contrasts[f]=mats
        allowed[f]={0,1} | {j for j in (2,3) if supported(x,joint,f,r,a,(0,j))}
    def fit(j):
        w=j.sum(axis=1); y=j @ STATES
        beta=[s88.fit_grouped(X,w,y[:,i]) for i in range(4)]
        result={}
        for f,(ref,alt) in contrasts.items():
            rd=np.array([100*float(w@(expit(alt@b)-expit(ref@b))/N) for b in beta])
            result[f]=np.r_[rd,rd[1:]-rd[0]]
        return result
    point=fit(joint)
    boot=defaultdict(list);failed=0
    rng=np.random.default_rng(seed)
    if draws:
        prob=joint.ravel()/N
        for _ in range(draws):
            rep=rng.multinomial(N,prob).reshape(joint.shape)
            try:
                result=fit(rep)
            except (ValueError, RuntimeError, np.linalg.LinAlgError):
                failed+=1;continue
            for f,v in result.items():boot[f].append(v)
        if draws-failed < max(19,int(.95*draws)):
            raise ValueError('Excess failed bootstrap fits')
    labels=RULES+('rule2_minus_rule1','rule3_minus_rule1','rule4_minus_rule1')
    out={}
    for f,v in point.items():
        intervals=np.percentile(boot[f],[2.5,97.5],axis=0) if draws else None
        out[f]={label:{'estimate':float(e),**({'ci_low':float(intervals[0,i]),'ci_high':float(intervals[1,i])} if draws else {})} for i,(label,e) in enumerate(zip(labels,v)) if (i if i<4 else i-3) in allowed[f]}
    return {'n':N,'counts':dict(zip(RULES,map(int,k.sum(axis=0)))),'requested_bootstraps':draws,'valid_bootstraps':draws-failed,'withheld':withheld,'withheld_rule_specific':{f:[RULES[j] for j in (2,3) if j not in indices] for f,indices in allowed.items()},'contrasts':out}


def main():
    try:
        from scripts import step88_paired_demographic_rule_contrasts as s88
    except ModuleNotFoundError:
        import step88_paired_demographic_rule_contrasts as s88
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--acknowledge',required=True)
    p.add_argument('--bootstrap',type=int,default=0)
    p.add_argument('--seed',type=int,default=20261101)
    p.add_argument('--output',type=Path)
    a=p.parse_args()
    if a.acknowledge != s88.ACK or not (a.bootstrap==0 or 19<=a.bootstrap<=5000):p.error('Invalid acknowledgement or bootstrap count')
    s62,s63,s64,s68,s82=s88.dependencies()
    paths=(s62.DB,s63.PRIVATE/s63.DATABASE,s68.PRIVATE/s68.DB)
    if any(q.is_symlink() or not q.is_file() for q in paths):raise FileNotFoundError('Missing frozen checkpoint')
    d62,d63,d68=[q.resolve() for q in paths]
    refpath=s68.PRIVATE/s68.REPORT
    if refpath.is_symlink():raise ValueError('Symlinked Step68 report')
    ref=json.loads(refpath.read_text())
    if ref.get('stage')!=s68.POLICY:raise ValueError('Wrong Step68 report')
    with closing(sqlite3.connect(d63.as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('ATTACH DATABASE ? AS baseline',(d62.as_uri()+'?mode=ro',))
        db.execute('ATTACH DATABASE ? AS capture',(d68.as_uri()+'?mode=ro',))
        db.execute('PRAGMA query_only=ON');s64.verify(db,d62,d63)
        meta=json.loads(db.execute("SELECT v FROM capture.meta WHERE k='frozen'").fetchone()[0])
        if meta.get('policy')!=s68.POLICY or meta.get('s62')!=s68._snapshot(d62) or meta.get('s63')!=s68._snapshot(d63):raise ValueError('Frozen source signature mismatch')
        state=db.execute("SELECT seen,done FROM capture.progress WHERE stage='procedure'").fetchone()
        if not state or state[1]!=1 or state[0]!=s82.EXPECTED_PROCEDURE_ROWS:raise ValueError('Incomplete source pass')
        x,joint=grouped(db,s68,s82)
    expected=ref['patient_cohort_aggregates']['COHORT|'+s82.PRIMARY]
    base=int(expected['imp'])
    target=[base,base+int(expected['new_day0_other']),base+int(expected['new_ed']),base+int(expected['new_ed_or_pre2_day0'])]
    if int(joint.sum())!=int(expected['n']) or list(joint.sum(axis=0)@STATES)!=target:raise ValueError('Four-rule totals fail Step68 reconciliation')
    reference=s88.OUTPUT.with_name('paired_rule_contrasts_1999_LOCAL_ONLY.json')
    if reference.is_symlink():raise ValueError('Symlinked Step88 reference')
    old=json.loads(reference.read_text())
    if old.get('stage')!='STEP88_PAIRED_DEMOGRAPHIC_RULE_COMPARISONS_PRIVATE':raise ValueError('Wrong Step88 reference')
    complete=~x[['sex','race','ethnicity']].isin(MISSING).any(axis=1)
    scopes={'quality':np.ones(len(x),dtype=bool),'complete_demographics':complete.to_numpy(),'principal_I63':(x.P==1).to_numpy()}
    # Point estimates are always verified before optional expensive bootstrap.
    results={scope:analyze(x.loc[mask].reset_index(drop=True),joint[mask],s88,0,a.seed) for scope,mask in scopes.items()}
    for scope in ('quality','complete_demographics'):
        prev,=[r for r in old['analysis'] if r['scope']==scope and r['outcome']=='any']
        if prev['requested_bootstraps']!=1999 or prev['cohort_n']!=results[scope]['n']:raise ValueError('Step88 reference metadata mismatch')
        for row in prev['comparisons']:
            cur=results[scope]['contrasts'].get(row['field'])
            if cur is None or any(abs(cur[r]['estimate']-row[r+'_RD_pp']['estimate'])>1e-6 for r in RULES[:2]):raise ValueError('Rule 1/2 model reconciliation failed')
    out=a.output or s88.PRIVATE_ROOT/'step91_four_rule_private'/f'four_rule_b{a.bootstrap}_LOCAL_ONLY.json'
    if a.bootstrap:
        results={scope:analyze(x.loc[mask].reset_index(drop=True),joint[mask],s88,a.bootstrap,a.seed) for scope,mask in scopes.items()}
    s88.save_private(out,{'stage':'STEP91_FOUR_RULE_PRIVATE','disclosure_status':'REVIEW_REQUIRED_COMPLETE_PAPER','intervals':'paired patient-independent percentile bootstrap when requested','outcome':'any eligible CPT14 code','step88_reconciliation':'PASS','analysis':results})
    print('Step91: four-rule totals and Step88 point estimates reconciled: PASS')
    print('Internal-only aggregate output:',out)
    print('No raw data scan. Review disclosure requirements before sharing.')

if __name__=='__main__':main()
