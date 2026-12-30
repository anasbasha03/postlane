"""Verify a customer ZIP without printing or exporting local secrets."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from local_config import read_config


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package',required=True)
    parser.add_argument('--data',required=True)
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    settings=read_config(args.data)
    private=[str(value).encode() for key,value in settings.items() if value and any(label in key for label in ('PASSWORD','TOKEN','SECRET','ENCRYPTION_KEY'))]
    access=root/'.local/demo-access.json'
    if access.exists():
        private.extend(str(account['password']).encode() for account in json.loads(access.read_text()) if account.get('password'))
    with zipfile.ZipFile(args.package) as archive:
        names=archive.namelist()
        manifest=json.loads(archive.read('MANIFEST.json'))
        assert len(names)==len(set(names))
        assert set(names)==set(manifest)|{'MANIFEST.json'}
        for name in names:
            path=Path(name)
            assert not path.is_absolute() and '..' not in path.parts
            assert not set(path.parts)&{'.local','.git','.venv','node_modules','__pycache__'}
            assert path.name not in {'.env','settings.dpapi','demo-access.json','database.sqlite','database.dump'}
            content=archive.read(name)
            if name!='MANIFEST.json':assert hashlib.sha256(content).hexdigest()==manifest[name]
            assert not any(secret in content for secret in private)
        assert 'frontend/dist/index.html' in manifest and 'database/006_local_product.sql' in manifest
        assert 'docs/LOCAL_OPERATIONS.md' in manifest and 'scripts/auth_admin.py' in manifest
    print(f'Release verified: {len(manifest)} files, all checksums match, forbidden data excluded, known local secrets absent.')


if __name__=='__main__':
    try:main()
    except Exception:raise SystemExit('Release verification failed. No secret values printed.') from None
