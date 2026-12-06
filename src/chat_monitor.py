"""Local handoff for the single ChatGPT chat selected for monitoring.

The ChatGPT desktop reader supplies a limited snapshot. The Zentrale reads
it without using a ChatGPT session, authentication data or a network call.
"""
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time
from uuid import UUID

from runtime_config import load_runtime


SNAPSHOT_NAME = 'chatgpt-monitor.json'
MAX_BYTES = 64 * 1024
FRESH_SECONDS = 120


def valid_timestamp(value):
    return type(value) in (int, float) and 0 < value < 4_102_444_800


def short_text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError('Ungültiger Text im Chatstand.')
    return value


def validate(raw):
    if not isinstance(raw, dict) or type(raw.get('schemaVersion')) is not int or raw['schemaVersion'] != 1:
        raise ValueError('Unbekanntes Format des Chatstands.')
    project_id = short_text(raw.get('projectId'), 80)
    chat_id = short_text(raw.get('chatId'), 36)
    if not re.fullmatch(r'g-p-[a-zA-Z0-9-]+', project_id) or str(UUID(chat_id)) != chat_id:
        raise ValueError('Ungültige Chat- oder Projektkennung.')
    observed = raw.get('observedAt')
    updated = raw.get('sourceUpdatedAt')
    if not valid_timestamp(observed) or (updated is not None and not valid_timestamp(updated)):
        raise ValueError('Ungültige Zeitangabe im Chatstand.')
    if raw.get('status') not in ('active', 'idle', 'unknown') or type(raw.get('replyPending')) is not bool:
        raise ValueError('Ungültiger Chatstatus.')
    messages = raw.get('messages')
    if not isinstance(messages, list) or len(messages) > 8:
        raise ValueError('Ungültige Nachrichtenliste.')
    visible = []
    for message in messages:
        if not isinstance(message, dict) or message.get('role') not in ('user', 'assistant'):
            raise ValueError('Ungültige Nachricht.')
        visible.append({'role': message['role'], 'text': short_text(message.get('text'), 2500)})
    return {
        'schemaVersion': 1, 'projectId': project_id, 'chatId': chat_id,
        'projectTitle': short_text(raw.get('projectTitle'), 160),
        'chatTitle': short_text(raw.get('chatTitle'), 160),
        'observedAt': observed, 'sourceUpdatedAt': updated, 'status': raw['status'],
        'replyPending': raw['replyPending'], 'messages': visible,
    }


def read_snapshot(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError('Der Chatstand muss eine private lokale Datei sein.')
        raw = source.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('Der Chatstand ist zu gross.')
    return validate(json.loads(raw))


def monitor_state(data_dir, now=None):
    try:
        snapshot = read_snapshot(Path(data_dir) / SNAPSHOT_NAME)
    except FileNotFoundError:
        return {'state': 'missing', 'snapshot': None}
    except (OSError, ValueError):
        return {'state': 'invalid', 'snapshot': None}
    age = (time.time() if now is None else now) - snapshot['observedAt']
    return {
        'state': 'fresh' if -5 <= age <= FRESH_SECONDS else 'stale',
        'snapshot': snapshot,
    }


def publish_snapshot(data_dir, raw):
    snapshot = validate(raw)
    encoded = (json.dumps(snapshot, ensure_ascii=False) + '\n').encode()
    if len(encoded) > MAX_BYTES:
        raise ValueError('Der Chatstand ist zu gross.')
    path = Path(data_dir) / SNAPSHOT_NAME
    try:
        previous = read_snapshot(path)
    except FileNotFoundError:
        previous = None
    if previous:
        if (previous['projectId'], previous['chatId']) != (snapshot['projectId'], snapshot['chatId']):
            raise ValueError('Dieser Monitor ist bereits einem anderen Chat zugeordnet.')
        if snapshot['observedAt'] < previous['observedAt']:
            raise ValueError('Ein neuerer Chatstand liegt bereits vor.')
    fd, temp = tempfile.mkstemp(prefix='.chatgpt-monitor.', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as dest:
            dest.write(encoded)
            dest.flush()
            os.fsync(dest.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return snapshot


if __name__ == '__main__':
    data = sys.stdin.buffer.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise SystemExit('Der Chatstand ist zu gross.')
    snapshot = publish_snapshot(load_runtime().data, json.loads(data))
    print(json.dumps({key: snapshot[key] for key in ('chatId', 'observedAt', 'sourceUpdatedAt')}))
