"""Edit non-secret installation settings without touching application source."""
import argparse
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from installation import validate_runtime
from local_config import load_config, save_config

# Provider credentials remain in n8n; passwords are never command-line arguments.
EDITABLE = {'APP_HOST', 'APP_PORT', 'APP_ORIGIN', 'SSL_CERTFILE', 'SSL_KEYFILE',
            'BACKUP_DIR', 'DB_NAME', 'PG_BIN', 'NODE_EXE', 'AI_PROCESSING_PAUSED'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', required=True)
    parser.add_argument('--set', action='append', default=[], metavar='KEY=VALUE')
    args = parser.parse_args()
    data = Path(args.data).resolve()
    settings = load_config(data)
    if not args.set:
        for key in sorted(EDITABLE):
            if key in settings: print(f'{key}={settings[key]}')
        return
    if (data / 'runtime.json').exists():
        raise SystemExit('Stop Postlane before changing runtime configuration.')
    for entry in args.set:
        key, separator, value = entry.partition('=')
        if not separator or key not in EDITABLE or not value.strip():
            raise SystemExit('Use a supported non-secret KEY=VALUE. No changes saved.')
        settings[key] = value.strip()
    os.environ.update({k: str(v) for k, v in settings.items()})
    validate_runtime()
    save_config(data, settings)
    print('Protected configuration updated. Start Postlane and verify Status.')


if __name__ == '__main__':
    main()
