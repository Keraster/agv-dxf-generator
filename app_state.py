"""User settings and read-only batch history, independent of installation folders."""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

from agv_core import UserError, read_registry


def config_path():
    return Path(os.environ.get('APPDATA', Path.home()/'.config'))/'AGV-Metki'/'settings.json'


class SettingsStore:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else config_path()
        self.warning = ''
        self.blocked = False

    def load(self):
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(data, dict) or data.get('schema') != 1:
                raise ValueError('неизвестный формат')
            if not isinstance(data.get('output'), str) or not data['output'].strip():
                raise ValueError('не задана папка учёта')
            if not Path(data['output']).is_absolute():
                raise ValueError('путь к папке учёта должен быть абсолютным')
            if not isinstance(data.get('map', ''), str):
                raise ValueError('неверный путь к карте')
            if not isinstance(data.get('geometry', {}), dict):
                raise ValueError('неверные параметры метки')
            if not isinstance(data.get('manual_drafts', {}), dict):
                raise ValueError('неверные черновики номеров')
            if any(not isinstance(k, str) or not isinstance(v, str)
                   for k, v in data.get('manual_drafts', {}).items()):
                raise ValueError('неверный текст черновика номеров')
            return data
        except (OSError, ValueError, TypeError) as exc:
            self.warning = f'Не удалось восстановить настройки: {exc}. Выберите прежнюю папку результатов, чтобы сохранить учёт номеров.'
            self.blocked = True
            return {}

    def recover(self):
        """Keep damaged settings before a user explicitly chooses an export folder."""
        if self.blocked and self.path.exists():
            self.path.rename(self.path.with_name('settings-damaged-'+uuid.uuid4().hex[:8]+'.json'))
        self.blocked = False
        self.warning = ''

    def save(self, values):
        if self.blocked:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name('.settings-'+uuid.uuid4().hex+'.tmp')
        try:
            temporary.write_text(json.dumps({'schema': 1, **values}, ensure_ascii=False, indent=2), encoding='utf-8')
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)


def batch_history(folder):
    """Only resolve registry paths inside the selected export root."""
    root = Path(folder).resolve()
    result = []
    for batch in reversed(read_registry(root)['batches']):
        if not isinstance(batch, dict):
            continue
        name = batch.get('folder', '')
        if not isinstance(name, str) or not name or Path(name).name != name:
            continue
        path = (root/name).resolve()
        if path.parent != root:
            continue
        tags = batch.get('tags', [])
        if not isinstance(tags, list) or any(type(n) is not int for n in tags):
            continue
        result.append({'path': path, 'name': name, 'tags': tags,
                       'created_at': str(batch.get('created_at', '')),
                       'exists': path.is_dir()})
    return result


def backup_registry(folder, destination):
    """A validated registry snapshot is a backup, not a new allocation."""
    root = Path(folder).resolve()
    target = Path(destination).resolve()
    if target == root/'AGV_DXF_registry.json':
        raise UserError('Выберите другой файл для резервной копии.')
    data = read_registry(root)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
