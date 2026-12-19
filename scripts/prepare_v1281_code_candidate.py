#!/usr/bin/env python3
"""Prepare a local, history-free technical candidate, never a publication.
Only committed source and selected public documentation file types are copied.
Exclude all datasets, notebooks, results, images and original Git history.
No remote operations or data scans. Institutional review remains mandatory.
"""
from __future__ import annotations
import argparse, hashlib, json, os, subprocess
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile

ROOT=Path(__file__).resolve().parents[1]
ACK='I_CONFIRM_INTERNAL_REVIEW_ONLY'
ROOT_FILES={'README.md','LICENSE','requirements.txt','.gitignore'}
DOC_SUFFIXES={'.md','.bib','.ris'}
def allowed(path):
    p=PurePosixPath(path)
    if p.is_absolute() or '..' in p.parts or any(x.startswith('.') and x!='.gitignore' for x in p.parts):
        return False
    if path in ROOT_FILES or path=='pytest.ini':return True
    if p.parts[0] in ('scripts','tests') and p.suffix=='.py':
        return True
    if p.parts[0]=='docs' and p.suffix in DOC_SUFFIXES:
        return True
    # Public reference codebooks and clinical-source material must be
    # separately reviewed; no CSV/JSON or notebook files automatically enter.
    return False

def git(root,*args):
    return subprocess.check_output(['git','-C',str(root),*args])

def prepare(root,out):
    root=root.resolve()
    private=root/'results/phase1/full_reconstruction_private'
    need=out.parent.resolve()
    if private.resolve() not in need.parents and need!=private.resolve():
        raise ValueError('Output must remain in the private results root')
    if out.exists() or out.is_symlink():raise FileExistsError('Output exists')
    sha=git(root,'rev-parse','HEAD').decode().strip()
    entries=git(root,'ls-tree','-r','-z',sha).split(b'\0')
    selected=[]
    for item in entries:
        if not item:continue
        desc,raw=item.split(b'\t',1)
        mode,typ,oid=desc.decode().split()
        path=raw.decode('utf-8')
        if allowed(path):
            if mode not in ('100644','100755') or typ!='blob':
                raise ValueError('Unsupported tracked candidate entry')
            selected.append((path,oid,mode))
    if not ROOT_FILES.issubset({x[0] for x in selected}):
        raise ValueError('Expected root source files missing')
    out.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    stage=Path(tempfile.mkdtemp(prefix='.candidate_',dir=out.parent))
    try:
        for name,oid,mode in selected:
            b=git(root,'cat-file','blob',oid)
            path=stage/name;path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(b)
            path.chmod(0o700 if mode=='100755' else 0o600)
        (stage/'RELEASE_REVIEW_REQUIRED.md').write_text(
            '# LOCAL REVIEW CANDIDATE ONLY\n\n'
            'Do not publish, push, or redistribute this directory. The selected text/code '
            'still requires content and license review; the historical repository, caches, '
            'and data rights require separate institutional disposition.\n\n'
            'The candidate intentionally excludes all dataset and notebook files, CSV/JSON '
            'reference resources, images, and workflow configuration. Tests depending on '
            'omitted resources may fail or require reviewed replacements.\n\n'
            'Source commit: '+sha+'\n')
        subprocess.run(['git','init','-q',str(stage)],check=True)
        subprocess.run(['git','-C',str(stage),'add','--force','.'],check=True)
        # This checks the new staged tree, not prior history or content rights.
        subprocess.run([os.sys.executable,str(stage/'scripts/check_public_release_tree.py'),'--root',str(stage)],check=True)
        stage.rename(out)
    except BaseException:
        shutil.rmtree(stage)
        raise
    return sha,len(selected)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--acknowledge')
    a=p.parse_args()
    if a.acknowledge!=ACK:p.error('Internal review acknowledgement required')
    try:
        sha,n=prepare(ROOT,a.out.resolve())
        print('Local history-free candidate staged: PASS')
        print('Source commit:',sha)
        print('Allowlisted committed files:',n)
        print('No remote changes. Content, dependency, full test and institutional review remain required.')
    except Exception as e:
        print('Local candidate preparation FAILED:',type(e).__name__)
        return 1
    return 0
if __name__=='__main__':raise SystemExit(main())
