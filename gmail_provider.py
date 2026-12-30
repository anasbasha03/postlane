"""Gmail operations through a local n8n bridge. OAuth tokens stay in n8n."""
import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ProviderError(Exception):
    def __init__(self, code, message='Mailbox service temporarily unavailable.'):
        self.code = code
        super().__init__(message)


def gmail(operation, **arguments):
    url = os.getenv('N8N_GMAIL_URL')
    secret = os.getenv('N8N_WEBHOOK_SECRET')
    if not url or not secret:
        raise ProviderError(503, 'Mailbox bridge is not configured.')
    request = Request(url, data=json.dumps({'operation':operation,**arguments}).encode(),
        headers={'Content-Type':'application/json','X-Workflow-Secret':secret}, method='POST')
    try:
        with urlopen(request, timeout=40) as response:
            raw = response.read(12_000_001)
            if len(raw)>12_000_000: raise ValueError('size')
            envelope = json.loads(raw)
        code = envelope.get('statusCode', 500)
        if code >= 400:
            raise ProviderError(code, 'Reconnect Gmail in mailbox settings.' if code in (401,403) else 'Gmail request failed; retry is scheduled.')
        body = envelope['body']
        if not isinstance(body,dict): raise ValueError('body')
        return body
    except ProviderError:
        raise
    except (HTTPError,URLError,TimeoutError,ValueError,KeyError,TypeError):
        raise ProviderError(503) from None
