"""Run n8n with allowlisted operational logs, never raw workflow/provider output."""
import logging
import os
from pathlib import Path
import subprocess
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime_logging import configure_logs


def event_for(line):
    text = line.lower()
    for fragment, event in (
        ('initializing n8n', 'n8n_initializing'),
        ('editor is now accessible', 'n8n_editor_ready'),
        ('activated workflow', 'n8n_workflow_activated'),
        ('activation failed', 'n8n_workflow_activation_failed'),
        ('eaddrinuse', 'n8n_port_in_use'),
        ('already in use', 'n8n_port_in_use'),
        ('database is locked', 'n8n_database_locked'),
        ('grant token expired', 'n8n_runner_token_expired'),
        ('registered runner', 'n8n_runner_registered'),
        ('error', 'n8n_error_inspect_local_configuration'),
    ):
        if fragment in text: return event
    return None


def main():
    root = Path(__file__).resolve().parents[1]
    configure_logs(Path(os.environ['POSTLANE_DATA_DIR']) / 'logs', 'n8n')
    log = logging.getLogger('postlane.n8n')
    command = [os.getenv('NODE_EXE', 'node'), os.getenv('N8N_SCRIPT', str(root / 'runtime/node_modules/n8n/bin/n8n')), 'start']
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, encoding='utf-8', errors='replace', creationflags=subprocess.CREATE_NO_WINDOW)
    # Parent Windows job owns this process and all descendants.
    for line in process.stdout:
        event = event_for(line)
        if event: log.info(event)
    raise SystemExit(process.wait())


if __name__ == '__main__':
    main()
