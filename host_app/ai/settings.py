"""Strict configuration. No prompts, clips, credentials or user-entered text."""
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .types import AIError, REVIEW_SCOPES, VISION_MODELS

POLICY_VERSION = 1


def atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix='.' + path.name + '.', suffix='.tmp',
                            delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
            out.close()
            tmp.replace(path)
        finally:
            out.close()
            tmp.unlink(missing_ok=True)


def fields(data, allowed, required=()):
    if (not isinstance(data, dict) or not set(data) <= set(allowed)
            or not set(required) <= set(data)):
        raise AIError('invalid')


@dataclass(frozen=True)
class Settings:
    provider: str = 'local'
    model: str = VISION_MODELS[0]
    cloud: bool = False
    scopes: frozenset = frozenset()
    updated: int = 0

    def change(self, data, demo=False):
        fields(data, ('provider', 'cloudEnabled', 'map'))
        if not data:
            raise AIError('invalid')
        active = data.get('provider', self.provider)
        if active not in (('local', 'map', 'mock') if demo else ('local', 'map')):
            raise AIError('unsupported')
        values = data.get('map', {})
        fields(values, ('model',))
        model = values.get('model', self.model)
        if model not in VISION_MODELS:
            raise AIError('unsupported')
        cloud = data.get('cloudEnabled', self.cloud)
        if type(cloud) is not bool:
            raise AIError('invalid')
        if cloud and 'text' not in self.scopes:
            raise AIError('consent_required')
        return replace(self, provider=active, model=model, cloud=cloud)

    def consent(self, data):
        fields(data, ('granted', 'scopes'), ('granted',))
        scopes = data.get('scopes', [])
        granted = data['granted']
        if (type(granted) is not bool or not isinstance(scopes, list)
                or not all(type(s) is str and s in REVIEW_SCOPES for s in scopes)
                or len(scopes) != len(set(scopes))
                or granted != bool(scopes)):
            raise AIError('invalid')
        return replace(self, scopes=frozenset(scopes),
                       cloud=self.cloud and 'text' in scopes,
                       updated=int(datetime.now(timezone.utc).timestamp()))

    def public(self):
        return dict(active=self.provider, cloudEnabled=self.cloud, map={'model': self.model},
                    consent=dict(granted=bool(self.scopes), scopes=sorted(self.scopes),
                                 policyVersion=POLICY_VERSION, updatedAt=self.updated))


class SettingsStore:
    def __init__(self, directory=None):
        self.path = Path(directory) / 'ai.json' if directory is not None else None
        self.warning = False

    def load(self):
        if self.path is None:
            return Settings()
        try:
            with self.path.open('rb') as src:
                raw = src.read(4097)
            if len(raw) > 4096:
                raise ValueError()
            data = json.loads(raw)
            keys = ('active', 'cloudEnabled', 'map', 'consent')
            fields(data, keys, keys)
            consent = data['consent']
            keys = ('policyVersion', 'scopes', 'granted', 'updatedAt')
            fields(consent, keys, keys)
            if (type(consent['policyVersion']) is not int or consent['policyVersion'] != POLICY_VERSION
                    or type(consent['updatedAt']) is not int or not 0 <= consent['updatedAt'] < 10**11):
                raise ValueError()
            settings = Settings().consent(dict(granted=consent['granted'], scopes=consent['scopes']))
            fields(data['map'], ('model',), ('model',))
            settings = settings.change(dict(provider=data['active'], cloudEnabled=data['cloudEnabled'],
                                            map=data['map']))
            return replace(settings, updated=consent['updatedAt'])
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, AIError, RecursionError):
            self.warning = True
        return Settings()

    def save(self, settings):
        if self.path is None:
            return
        try:
            atomic_write(self.path, json.dumps(settings.public(), sort_keys=True).encode())
            self.warning = False
        except OSError:
            self.warning = True
            raise AIError('settings_store') from None
