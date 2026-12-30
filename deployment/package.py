"""Allowlisted customer package: excludes all developer data and secrets."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import zipfile

ROOT=Path(__file__).resolve().parents[1]
SCRIPTS={'product_workflows.py','classification_prompt.txt','configure_demo_send.py','run_worker.py','run_n8n.py','auth_admin.py','clear_demo_messages.py'}


def package(destination):
    if not (ROOT/'frontend/dist/index.html').is_file(): raise RuntimeError('Build frontend before packaging.')
    paths=[p for p in ROOT.glob('*.py') if p.name!='test_db.py']
    paths += [ROOT/'.env.example',ROOT/'Setup.cmd',ROOT/'README.md',ROOT/'runtime/package.json']
    paths += list((ROOT/'database').glob('*.sql'))+list((ROOT/'docs').glob('*.md'))
    paths += [ROOT/'scripts'/name for name in SCRIPTS]
    paths += [p for p in (ROOT/'deployment').iterdir() if p.suffix in ('.py','.ps1','.lock')]
    paths += [p for p in (ROOT/'frontend/dist').rglob('*') if p.is_file()]
    destination=Path(destination);destination.mkdir(parents=True,exist_ok=True)
    target=destination/('Postlane-Windows-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.zip')
    manifest={}
    with zipfile.ZipFile(target,'x',compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(set(paths)):
            relative=path.relative_to(ROOT).as_posix()
            if any(part in {'.local','.git','.venv','node_modules','__pycache__'} for part in path.relative_to(ROOT).parts): raise RuntimeError('Disallowed package file')
            manifest[relative]=hashlib.sha256(path.read_bytes()).hexdigest()
            archive.write(path,relative)
        archive.writestr('MANIFEST.json',json.dumps(manifest,indent=2))
    return target


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',default=str(ROOT/'.local/packages'));args=parser.parse_args()
    print(package(args.output))
