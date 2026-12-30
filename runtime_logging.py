import json
import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime, timezone
from pathlib import Path


class SafeJSON(logging.Formatter):
    def format(self, record):
        data={'time':datetime.now(timezone.utc).isoformat(),'level':record.levelname,'event':record.getMessage()}
        for key in ('account','job','count','code','attempt','component','email_id','model','input_tokens','output_tokens','automatic'):
            if hasattr(record,key): data[key]=getattr(record,key)
        # Exception messages/stacks can contain credentials or email content.
        if record.exc_info: data['exception_type']=record.exc_info[0].__name__
        return json.dumps(data)


def configure_logs(directory, component='application'):
    directory=Path(directory); directory.mkdir(parents=True,exist_ok=True)
    handler=RotatingFileHandler(directory/(component+'.jsonl'),maxBytes=5_000_000,backupCount=5,encoding='utf-8')
    handler.setFormatter(SafeJSON())
    logger=logging.getLogger('postlane');logger.setLevel(logging.INFO);logger.addHandler(handler)
