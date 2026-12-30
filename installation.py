"""Local installation settings, separated from company query logic."""
import os
from datetime import datetime,timezone
from urllib.parse import urlparse


def ai_processing_paused():
    directory=os.getenv('POSTLANE_DATA_DIR')
    if directory:
        from local_config import read_config
        try: return str(read_config(directory).get('AI_PROCESSING_PAUSED','false')).lower()=='true'
        except Exception: return True  # Protected configuration must be readable before spending.
    return os.getenv('AI_PROCESSING_PAUSED','false').lower()=='true'


def automatic_ai_since():
    """A fixed installation cutoff; never advance it on restart or resume."""
    directory=os.getenv('POSTLANE_DATA_DIR')
    if directory:
        from local_config import read_config
        value=read_config(directory).get('AI_AUTOMATIC_SINCE')
    else:
        value=os.getenv('AI_AUTOMATIC_SINCE')
    if not value:return None
    result=datetime.fromisoformat(str(value))
    if result.tzinfo is None:raise ValueError('AI start date requires a timezone.')
    return result.astimezone(timezone.utc)


def pause_ai_after_failure():
    """Persist the spending circuit breaker without saving private error content."""
    directory=os.getenv('POSTLANE_DATA_DIR')
    if directory:
        from local_config import read_config,save_config
        settings=read_config(directory)
        settings['AI_PROCESSING_PAUSED']='true'
        settings['AI_PAUSE_REASON']='Automatic AI stopped after an unsuccessful or interrupted attempt. Check the failed email before resuming.'
        save_config(directory,settings)


def ai_pause_reason():
    directory=os.getenv('POSTLANE_DATA_DIR')
    if not directory:return None
    from local_config import read_config
    try:return str(read_config(directory).get('AI_PAUSE_REASON',''))[:500] or None
    except Exception:return 'Protected AI settings could not be read. Paid processing is paused.'


def configured_account(connection, company):
    row=connection.execute('SELECT sending_account_id FROM local_settings WHERE company_id=%s',(company,)).fetchone()
    return str(row['sending_account_id']) if row else os.getenv('CONNECTED_GMAIL_ACCOUNT_ID','')


def validate_runtime():
    if os.getenv('AUTH_MODE')!='authenticated':
        raise ValueError('Customer installations require authenticated mode.')
    try:
        port=int(os.getenv('APP_PORT','8010'));n8n_port=int(os.getenv('N8N_PORT','5678'))
    except ValueError:
        raise ValueError('Application and n8n ports must be integers.') from None
    if not 1<=port<=65535 or not 1<=n8n_port<65535 or port in (n8n_port,n8n_port+1):
        raise ValueError('Choose distinct valid app, n8n and n8n worker ports.')
    origin=urlparse(os.getenv('APP_ORIGIN',''))
    host=os.getenv('APP_HOST','127.0.0.1')
    if origin.scheme not in ('http','https') or not origin.hostname:
        raise ValueError('Configure APP_ORIGIN.')
    if host not in ('127.0.0.1','localhost','::1') and (origin.scheme!='https' or not os.getenv('SSL_CERTFILE') or not os.getenv('SSL_KEYFILE')):
        raise ValueError('LAN access requires configured HTTPS certificate and key.')
    if origin.scheme=='http' and origin.hostname not in ('localhost','127.0.0.1','::1'):
        raise ValueError('HTTP is allowed only on loopback.')
    if not os.getenv('LOCAL_COMPANY_ID','').isdigit() and os.getenv('DEMO_MODE')!='true':
        raise ValueError('Configure the local installation company.')
    for key in ('N8N_GMAIL_URL','N8N_CLASSIFY_URL','N8N_SEND_URL','N8N_REPLY_URL'):
        url=urlparse(os.getenv(key,''))
        if url.scheme not in ('http','https') or url.hostname not in ('localhost','127.0.0.1','::1'):
            raise ValueError('n8n URLs must point to this local installation.')


def secure_cookie():
    origin=urlparse(os.getenv('APP_ORIGIN',''))
    if os.getenv('APP_ENV')=='local' and origin.scheme=='http' and origin.hostname in ('localhost','127.0.0.1','::1'):
        return False
    return os.getenv('APP_ENV')!='development'
