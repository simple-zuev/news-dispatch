#!/usr/bin/env python3
"""Exercise the v6 writer/CAS and portable bootstrap using isolated data only."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
from build_portable import export
from package_worker import package

with tempfile.TemporaryDirectory() as work:
    tmp=Path(work)
    # Fixed original dates retain stable regression counts after future editions.
    raw=json.loads((ROOT/'data/editions.json').read_text())
    raw['editions']=[e for e in raw['editions'] if '2026-12-24'<=e['date']<='2026-12-26']
    fixture=tmp/'editions.json'; fixture.write_text(json.dumps(raw,ensure_ascii=False),encoding='utf-8')
    export(fixture,tmp/'static')
    manifest=package(tmp/'static',tmp/'worker')
    if not manifest['routes'] or 'data/editions.json' in manifest['routes']:
        raise RuntimeError('invalid route projection')
    env={**os.environ,'NEWS_TEST_ARCHIVE':str(fixture),'PYTHONDONTWRITEBYTECODE':'1'}
    subprocess.run(['node',str(Path(__file__).with_name('test-worker.mjs')),str(tmp/'worker/server/index.js')],cwd=ROOT,env=env,check=True)
    subprocess.run(['node',str(Path(__file__).with_name('test-source-expansion.mjs'))],cwd=ROOT,env=env,check=True)
