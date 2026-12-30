"""Run the authenticated demo without changing the development .env."""
import os
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dotenv import load_dotenv
load_dotenv(ROOT/'.env')
if not (ROOT/'.local/demo.env').exists():
    raise SystemExit('Run scripts/setup_demo.py first.')
load_dotenv(ROOT/'.local/demo.env',override=True)
if os.getenv('DB_NAME')!='email_intelligence_demo' or os.getenv('AUTH_MODE')!='authenticated':
    raise SystemExit('Demo database/authentication safety check failed.')
if __name__=='__main__':
    import uvicorn
    uvicorn.run('main:app',host='127.0.0.1',port=8010,log_level='warning')
