"""Keep manual sync and polling within the same local demo mail scope."""
import json
from pathlib import Path

SCOPE_FILE = Path(__file__).resolve().parents[1] / '.local/mail-ingestion.json'


def inbox_query(path=SCOPE_FILE):
    if not path.exists():
        return 'in:inbox subject:"Postlane Demo" newer_than:14d'
    settings = json.loads(path.read_text(encoding='utf-8'))
    cutoff = settings.get('after_epoch')
    if type(cutoff) is not int or cutoff <= 0:
        raise ValueError('Invalid demo ingestion cutoff; refusing to import mail.')
    return f'in:inbox after:{cutoff}'
