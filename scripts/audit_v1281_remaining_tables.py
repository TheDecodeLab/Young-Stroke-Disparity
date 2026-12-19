#!/usr/bin/env python3
"""Compare remaining v1.28.1 display-table fingerprints using frozen reports.
No source scan, raw patient rows, data export, or historical dataset rerun.
S6/S7 may use an archived Step83 terminal report or explicitly reproduce
the existing grouped models on the authorized frozen checkpoint.
"""
from __future__ import annotations
import argparse, csv, hashlib, json, re, subprocess, sys
from pathlib import Path
from collections import defaultdict
from decimal import Decimal
from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

if __package__:
    from . import reproduce_v128_from_frozen as prior
else:
    import reproduce_v128_from_frozen as prior
A=prior.audit
ROOT=A.ROOT
PRIVATE=A.PRIVATE
KEYS={'S1':2,'S3':1,'S5':1,'S6':2,'S7':1,'S9':1,'S10':2,'S11':1,'S12':1,
      'S13':1,'S15':2,'S16':1,'S17':1,'S24':3}
MOD={'CT_HEAD':'Head CT','CTA_HEAD':'Head CTA','CTA_NECK':'Neck CTA',
     'MRA_HEAD':'Head MRA','MRA_NECK':'Neck MRA','MRI_BRAIN':'Brain MRI'}
RULES=['Index inpatient','Index or other same-day','Index or uniquely linked ED','Broader near-admission']
ENDPOINTS=['INDEX_IMP','INDEX_IMP_OR_SAME_DAY_OTHER','INDEX_IMP_OR_UNIQUE_ED','INDEX_IMP_OR_ED_PRE2_DAY0']
COMPARE={'sex':'Female vs male','race':'Black vs White','ethnicity':'Hispanic vs non-Hispanic'}
STATES={'quality':'quality','P0':'P0','P1':'P1','clean':'clean'}
LABELS=('rule1','rule2','rule2_minus_rule1')
RESTRICTIONS={'None':'full','Sex':'recognized_sex','Race':'recognized_race','Ethnicity':'recognized_ethnicity',
 'Sex and race':'recognized_sex_and_race','Sex and ethnicity':'recognized_sex_and_ethnicity',
 'Race and ethnicity':'recognized_race_and_ethnicity','All three':'complete_demographics'}
CATEGORY={
 'SEX':('Sex',{'FEMALE':'Female','MALE':'Male','UNKNOWN_MISSING':'Unknown or missing'}),
 'RACE':('Race',{'AIAN':'American Indian or Alaska Native','ASIAN':'Asian',
 'BLACK_AFRICAN_AMERICAN':'Black or African American','NHPI':'Native Hawaiian or other Pacific Islander',
 'OTHER_OR_UNMAPPED':'Other or unmapped','UNKNOWN_MISSING':'Unknown or missing','WHITE':'White',
 'MULTIRACIAL':'Multiracial'}),
 'ETHNICITY':('Ethnicity',{'HISPANIC_LATINO':'Hispanic or Latino','NOT_HISPANIC_LATINO':'Not Hispanic or Latino',
 'UNKNOWN_MISSING':'Unknown or missing','OTHER_OR_UNMAPPED':'Other or unmapped'}),
 'AGE_BAND':('Possible-age band',{'18-24':'18-24','25-34':'25-34','35-44':'35-44','45-50':'45-50',
 'CROSSES_AGE_BAND_BOUNDARY':'Age-band boundary uncertain','UNKNOWN_BIRTH_YEAR':'Unknown birth year'}),
 'INDEX_YEAR':('Index year',{str(y):str(y) for y in range(2016,2025)})}
LINK=dict(zip(('held_ambiguous_encounter','no_retained_ED_record','ED_record_but_no_eligible_index_pair',
 'multiple_ED_candidates_for_index','one_ED_candidate_with_competing_admissions','reciprocally_unique_ED_link'),
 ('Ambiguous emergency/inpatient key','No retained emergency record','Emergency record, no eligible index pair',
 'Multiple ED candidates for index','One ED candidate, competing admissions','Reciprocally unique ED link')))
ATTR=dict(zip(('TYPE_IMP','CONFLICTING_SOURCE_TYPES','TYPE_AMB','TYPE_EMER','TYPE_UNKNOWN',
 'UNMATCHED_ENCOUNTER_KEY','UNRESOLVED_OR_DISCORDANT_ENCOUNTER_DATES'),
 ('Other inpatient-type key (IMP)','Conflicting source types','Ambulatory-type key (AMB)',
 'Emergency-type key (EMER)','Unknown source type','Unmatched encounter key','Unresolved or discordant dates')))
PART=dict(zip(('head_CT_code','brain_MRI_without_head_CT_code','other_eligible_code_without_head_CT_or_MRI','no_eligible_code'),
 ('Head CT, with or without other codes','Brain MRI without head CT','Other eligible code without head CT or MRI','No eligible code')))

def need(ok,label):
    if not ok: raise ValueError(label)
def count(k,n,slash=False):
    need(0<=k<=n and n>0,'invalid count/denominator')
    return f'{k:,}'+(f'/{n:,}' if slash else '')+f' ({100*k/n:.2f})'
def attribution_rows(cats,gains):
    # S12 explicitly describes selected overlapping categories; remaining source
    # types are not displayed. Require the seven exact labels, never collapse
    # other categories into TYPE_UNKNOWN or assign a zero for a missing key.
    need(set(ATTR).issubset(cats),'missing displayed Step94 category')
    need(all(isinstance(v,int) and 0<=v<=gains for v in cats.values()),
         'invalid Step94 overlapping count')
    return [[label,count(cats[k],gains)] for k,label in ATTR.items()]

def number(v): return f'{float(v):+.2f}'
def triple(v): return prior.estimate(v)
def private_file(rel):
    p=PRIVATE/rel
    need(p.is_file() and not p.is_symlink() and PRIVATE.resolve() in p.resolve().parents,'missing/unsafe private artifact')
    return p
def report(rel,stage,flag=None,field='stage'):
    r=json.loads(private_file(rel).read_text())
    need(r.get(field)==stage and (not flag or r.get(flag)=='PASS'),'wrong report or reconciliation')
    return r
def document_rows(path):
    d=Document(path); rows={}; key=None; panel=0
    for e in d.element.body:
        if e.tag==qn('w:p'):
            m=re.match(r'Supplementary Table (S\d+)\.',Paragraph(e,d).text)
            if m:key=m[1];panel=0
        elif e.tag==qn('w:tbl') and key in KEYS:
            rr=[[c.text for c in row.cells] for row in Table(e,d).rows[1:]]
            if key=='S15':
                rr=[[LABELS[panel],r[0].replace(' − ',' vs '),*r[1:]] for r in rr];panel+=1
            if key=='S1': rr=[r[:2] for r in rr]
            if key=='S24':
                rr=[[r[0],c.strip(),r[2]] for r in rr for c in r[1].split(',')]
            rows.setdefault(key,[]).extend(rr)
    need(set(rows)==set(KEYS),'missing Word tables')
    return rows

def baseline_rows(b):
    d=b['baseline_denominators']; n,n0,n1=(d[k] for k in ('overall','P0','P1'))
    need(n==n0+n1,'baseline partition')
    s9=[['Retained date-valid I63-coded inpatient candidate patients',b['selection']['retained_candidate_unique_patients']]]
    s9.extend([r['reason'],r['n']] for r in b['selection']['mutually_exclusive_patient_groups'])
    need(sum(r[1] for r in s9[1:])==s9[0][1],'selection partition')
    s10=[]
    for dim,(name,labels) in CATEGORY.items():
        rows=b['baseline'][dim]
        for r in rows:
            if not r['total_n']: continue
            sr=[name,labels[r['category']],count(r['total_n'],n)]
            if dim=='SEX':
                need('P0_n' not in r and 'P1_n' not in r,'unexpected sex stratification')
                sr+=['Not displayed','Not displayed']
            else:
                need(r['total_n']==r['P0_n']+r['P1_n'],'baseline P partition')
                sr += [count(r['P0_n'],n0),count(r['P1_n'],n1)]
            s10.append(sr)
        need(sum(r['total_n'] for r in rows)==n,'baseline dimension total')
    s5=[]
    for group,key,den in [('Overall','total_n',n),('P=0','P0_n',n0),('P=1','P1_n',n1)]:
        race={r['category']:r[key] for r in b['baseline']['RACE']}
        eth={r['category']:r[key] for r in b['baseline']['ETHNICITY']}
        s5.append([group,prior.fmt(100*race['UNKNOWN_MISSING']/den),
                   prior.fmt(100*(race['UNKNOWN_MISSING']+race.get('OTHER_OR_UNMAPPED',0))/den),
                   prior.fmt(100*eth['UNKNOWN_MISSING']/den)])
    return {'S5':s5,'S9':s9,'S10':s10}

def gain_rows(raw):
    values={};scope=None
    pat=re.compile(r'^GAIN (\w+) (\w+) (\w+)_vs_(\w+) adjusted_difference_in_added_codes_pp ([+-]?[\d.]+) nominal_95CI_pp \[([+-]?[\d.]+),([+-]?[\d.]+)\]$')
    need('STEP83_NUMERIC_MODEL_FAILURES 0' in raw,'Step83 model run incomplete or failed')
    for line in raw.splitlines():
        if line.startswith('SCOPE '):scope=line.split()[1]
        m=pat.fullmatch(line.strip())
        if not m:continue
        outcome,field,alt,ref,*v=m.groups();vals=[float(x) for x in v]
        expected={'sex':('MALE','FEMALE'),'race':('BLACK_AFRICAN_AMERICAN','WHITE'),
                  'ethnicity':('HISPANIC_LATINO','NOT_HISPANIC_LATINO')}
        need((alt,ref)==expected[field],'Step83 contrast direction')
        if field=='sex': vals=[-vals[0],-vals[2],-vals[1]]
        k=(scope,outcome,field);need(k not in values,'duplicate Step83 contrast')
        values[k]=f'{vals[0]:+.2f} ({vals[1]:+.2f}, {vals[2]:+.2f})'
    s6=[[name,COMPARE[f],values[('quality',out,f)]] for out,name in
        [('any','Any eligible code'),('advanced','Advanced imaging'),('CT_HEAD','Head CT'),('MRI_BRAIN','Brain MRI'),('CTA_HEAD','Head CTA')]
        for f in COMPARE]
    s7=[[label,values[('P0',out,f)],values[('P1',out,f)]] for f,out,label in
        [('race','CT_HEAD','Black vs White, head CT'),('race','advanced','Black vs White, advanced imaging'),
        ('ethnicity','any','Hispanic vs non-Hispanic, any code'),('ethnicity','CT_HEAD','Hispanic vs non-Hispanic, head CT'),
        ('ethnicity','CTA_HEAD','Hispanic vs non-Hispanic, head CTA')]]
    return {'S6':s6,'S7':s7}

def rows_from_reports(gain_log=None,refit=False):
    if __package__:
        from . import step62_checkpointed_cohort as s62
        from . import step83_disclosure_candidate as s83
        from . import step101c_final_procedure_extraction as s101c
    else:
        import step62_checkpointed_cohort as s62
        import step83_disclosure_candidate as s83
        import step101c_final_procedure_extraction as s101c
    out={'S1':[[MOD[v],k] for k,v in s62.CPT.items()]}
    with private_file('step78_paper_exhibits_private/draft_v1/table2_P_endpoint_sensitivity.csv').open(newline='') as f:
        t2={r['endpoint_key']:r for r in csv.DictReader(f) if r['cohort']=='uniform_18_50'}
    need(set(t2)==set(ENDPOINTS),'S3 endpoint coverage')
    out['S3']=[]
    s68=report('step68_procedure_windows_private/step68_aggregate_LOCAL_ONLY.json',
        'STEP68_SINGLE_SCAN_CPT14_WINDOWS_AND_VERSIONED_SYSTEM_DISCOVERY_V2')['patient_cohort_aggregates']
    for i,(label,key) in enumerate(zip(RULES,ENDPOINTS)):
        r=t2[key]; cells=[count(int(r[f'P{p}_documented_code_n']),int(r[f'P{p}_n']),True) for p in (0,1)]
        for p in (0,1):
            src=s68[f'P|uniform_18_50|P={p}']
            gain=(0,src['new_day0_other'],src['new_ed'],src['new_ed_or_pre2_day0'])[i]
            need(int(r[f'P{p}_n'])==src['n'] and int(r[f'P{p}_documented_code_n'])==src['imp']+gain,
                 'Step68/78 S3 crude reconciliation')
        out['S3'].append([label,*cells,number(r['P1_minus_P0_crude_pp']),number(r['P1_minus_P0_common_year_quarantine_pp'])])
    b=report('step82_submission_reporting_private/cohort_flow_baseline_INTERNAL_ONLY.json',
             'STEP82_INTERNAL_ONLY_NOT_RELEASE_APPROVED',field='policy')
    out.update(baseline_rows(s83.prepare(b)))
    a=report('step93_encounter_diagnostics_private/encounter_ct_diagnostics_LOCAL_ONLY.json',
        'STEP93_ENCOUNTER_CT_DIAGNOSTICS_PRIVATE','step91_reconciliation')['analysis']['full']
    n=a['n']; g=a['linkage_status']; gains=sum(r['new_same_day'] for r in g.values())
    need(set(g)==set(LINK) and sum(r['n'] for r in g.values())==n,'S11 partition')
    out['S11']=[[label,count(g[k]['n'],n),count(g[k]['new_same_day'],gains)] for k,label in LINK.items()]
    p=a['modality_partition']
    out['S13']=[[label,*[count(p[f'rule{i}'][k],n) for i in range(1,5)]] for k,label in PART.items()]
    need(all(sum(p[f'rule{i}'][k] for k in PART)==n for i in range(1,5)),'S13 partition')
    a94=report('step94_same_day_attribution_private/same_day_attribution_LOCAL_ONLY.json',
        'STEP94_RULE2_GAIN_EXACT_CPT14_ENCOUNTER_KEY_V1','reconciliation')['analysis']
    need(a94['n']==gains,'Step93/94 gains')
    out['S12']=attribution_rows(a94['patient_overlapping_categories'],gains)
    r92=report('step92_demographic_restriction_private/restriction_decomposition_LOCAL_ONLY.json',
        'STEP92_DEMOGRAPHIC_RESTRICTION_PRIVATE','step91_reconciliation')['analysis']
    r95=report('step95_missingness_uncertainty_private/missingness_b1999_LOCAL_ONLY.json',
        'STEP95_MISSINGNESS_UNCERTAINTY_PRIVATE','step92_reconciliation')
    dec=r95['decomposition'];need(dec['requested_bootstraps']==dec['valid_bootstraps']==1999,'Step95 bootstrap')
    out['S15']=[[k,COMPARE[f],*[triple(dec['contrasts'][f][c][k]) for c in
       ('standardization_component','refitting_component','total_difference')]] for k in LABELS for f in COMPARE]
    out['S16']=[[label,*[number(r92[key]['contrasts']['ethnicity']['restricted_model_restricted_population'][k]) for k in LABELS]]
                 for label,key in RESTRICTIONS.items()]
    inter=r95['exploratory_interaction'];need(inter['status']=='ok' and inter['point_estimates_only'],'Step95 interaction')
    out['S17']=[[model.capitalize()+': '+label,*[number(inter['models'][model][key][k]) for k in LABELS]]
        for model in ('additive','interaction') for label,key in
        [('All recognized ethnicity','recognized_ethnicity'),('Recognized race','recognized_race'),
         ('Unrecognized race','unrecognized_race'),('Recognized demographics','complete_demographics')]]
    # Verify the exact reviewed annual catalog receipt and its hash against the
    # completed extraction receipt; no downloads or source scan.
    book,digest=s101c.codebook()
    rec=report('step101c_final_procedure_private/step101c_extraction_receipt_LOCAL_ONLY.json',
        'STEP101C_APPROVED_CODEBOOK_INDEX_PCS_CPT_RECONCILIATION_V1','CPT14_patient_modality_mask_reconciliation')
    need(rec['metadata']['codebook_audit_sha256']==digest and rec['earliest_CPT_date_presence_reconciliation']=='PASS','Step101 codebook extraction binding')
    roles={'PCS_brain_core':'Brain CT/MRI','PCS_head_region_sensitivity':'Head CT/MRI',
           'PCS_arterial_sensitivity':'Arterial CT/MRI'}
    out['S24']=[]
    for (system,code),(role,start,end) in book.items():
        if role=='reperfusion_subgroup':
            label='Reperfusion (CPT)' if system=='CPT' else 'Reperfusion (PCS)'
        else:label=roles[role]
        if start=='20151001' and end=='20250930':period='FY2016–FY2025'
        else:period=f'{start[:4]}-{start[4:6]}-{start[6:]} to {end[:4]}-{end[4:6]}-{end[6:]}'
        out['S24'].append([label,code,period])
    if gain_log:
        need(PRIVATE.resolve() in gain_log.resolve().parents and gain_log.is_file() and not gain_log.is_symlink(),'unsafe Step83 terminal transcript')
        out.update(gain_rows(gain_log.read_text()))
    elif refit:
        r=subprocess.run([sys.executable,str(ROOT/'scripts/step83_adjusted_same_day_gain.py')],cwd=ROOT,
                         stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,check=True)
        out.update(gain_rows(r.stdout))
    return out

def hashes(rows):
    return {k:prior.fingerprint(v,KEYS[k]) for k,v in rows.items()}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--supplement',type=Path,help='Word reference mode, no private inputs')
    group=p.add_mutually_exclusive_group()
    group.add_argument('--gain-transcript',type=Path)
    group.add_argument('--reproduce-existing-gain-models',action='store_true')
    p.add_argument('--acknowledge')
    a=p.parse_args()
    if a.acknowledge!=A.ACK:p.error('Internal review acknowledgement required')
    try:
        rows=document_rows(a.supplement) if a.supplement else rows_from_reports(a.gain_transcript,a.reproduce_existing_gain_models)
        for k,v in hashes(rows).items():print(k,v)
        print('S2 semantic rule crosswalk: separate manual review; no numeric fingerprint')
        if set(rows)!=set(KEYS): print('Pending S6/S7: archived Step83 transcript or existing-model reproduction required')
        print('Compare fingerprints privately; no numerical audit claim until exact match.')
    except Exception as e:
        import traceback
        tb=traceback.extract_tb(e.__traceback__)
        print('Remaining-table audit FAILED:',type(e).__name__)
        print('Location:',tb[-1].name,'line',tb[-1].lineno)
        if isinstance(e,ValueError) and e.args and isinstance(e.args[0],str) and len(e.args[0])<90:
            # Only own predefined non-data labels; suppress dependency exception text.
            if tb[-1].name=='need': print('Check:',e.args[0])
        return 1
    return 0
if __name__=='__main__':raise SystemExit(main())
