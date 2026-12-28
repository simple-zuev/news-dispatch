#!/usr/bin/env python3
"""Package a portable static artifact into the optional Sites Worker adapter.

No network, no credentials. Hosting manifest is provided externally if required.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import shutil


def package(static: Path, output: Path, hosting: Path | None = None):
    if output.exists() and (not output.is_dir() or output.is_symlink() or any(output.iterdir())):
        raise ValueError('use a fresh output directory')
    raw = (static / 'data/editions.json').read_bytes()
    eds = json.loads(raw)['editions']
    blobs, routes = {}, {}
    def add(data):
        digest = hashlib.sha256(data).hexdigest()
        blobs[digest] = base64.b64encode(data).decode('ascii')
        return digest
    for p in sorted(static.rglob('*')):
        if p.is_symlink():
            raise ValueError('symlink not allowed')
        if p.is_file():
            rel = p.relative_to(static).as_posix()
            if rel in ('.nojekyll', 'data/editions.json'):
                continue
            if any(part.startswith('.') for part in p.relative_to(static).parts):
                raise ValueError('hidden file not allowed')
            routes[rel] = add(p.read_bytes())
    manifest = {'date': max(e['date'] for e in eds), 'archive': add(raw), 'routes': routes}
    target = output / 'server/index.js'
    target.parent.mkdir(parents=True, exist_ok=True)
    code = ('const BOOT = '+json.dumps(manifest,separators=(',',':'))+';\nconst BOOT_BLOBS = '+json.dumps(blobs,separators=(',',':'))+';\n'+Path(__file__).with_name('runtime.js').read_text())
    target.write_text(code, encoding='utf-8')
    if hosting:
        cfg = json.loads(hosting.read_bytes())
        if cfg.get('r2') != 'ARCHIVE' or 'mcp' not in cfg.get('capabilities', []) or not cfg.get('project_id'):
            raise ValueError('external hosting config must supply project_id, ARCHIVE R2 and mcp capability')
        dst = output / '.openai/hosting.json'; dst.parent.mkdir()
        shutil.copyfile(hosting, dst)
    return manifest


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--static',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--hosting-config',type=Path)
    a=p.parse_args(); print(json.dumps(package(a.static,a.output,a.hosting_config),ensure_ascii=False))

if __name__=='__main__': main()
