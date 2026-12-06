"""Local stdio bridge for roles, skills and Codex conversations."""
import atexit
import hashlib
import json
import os
import queue
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import unicodedata
from pathlib import Path

# Keep the signed application bundle unchanged when importing local helpers.
sys.dont_write_bytecode = True
import tomlkit
import yaml
from runtime_config import load_runtime, secure_skill_operations_available

RUNTIME = load_runtime()
HOME = RUNTIME.home
CODEX_HOME = RUNTIME.codex_home
WORKSPACE = RUNTIME.workspace
DATA = RUNTIME.data
CLI_CANDIDATES = list(RUNTIME.codex_candidates)
OUT_LOCK = threading.Lock()
SERVICE_LOCK_INIT = threading.Lock()


def check_job_workspace(workspace):
    """Check folder access before starting Codex and create a new workspace if needed."""
    try:
        workspace = Path(workspace)
        workspace.mkdir(mode=0o700, parents=True, exist_ok=True)
        with os.scandir(workspace) as entries:
            next(entries, None)
    except OSError as exc:
        raise ValueError(
            'Der Arbeitsordner ist nicht zugänglich. Bitte AGENTEN_ZENTRALE_WORKSPACE '
            'und die Zugriffsrechte des Ordners prüfen.'
        ) from exc


def thread_identity(t):
    source = t.get('source')
    sub = source.get('subAgent', {}) if isinstance(source, dict) else {}
    spawn = sub.get('thread_spawn', {}) if isinstance(sub, dict) else {}
    parent = t.get('parentThreadId') or spawn.get('parent_thread_id')
    path = spawn.get('agent_path') or ''
    nickname = t.get('agentNickname') or spawn.get('agent_nickname') or ''
    role = t.get('agentRole') or spawn.get('agent_role') or ''
    task = path.rsplit('/', 1)[-1].replace('_', ' ').strip()
    name = t.get('name') or (' · '.join(x for x in [nickname, task] if x)) or ('Subagent' if parent or sub else 'Chat ohne Titel')
    return {'parentId':parent, 'child':bool(parent or sub), 'name':name,
            'nickname':nickname, 'agentRole':role, 'agentPath':path, 'taskLabel':task,
            'automatic':bool(sub) and not spawn and not nickname}


def thread_hierarchy(t, catalog):
    identity = thread_identity(t)
    lineage, seen, current = [], {t['id']}, identity.get('parentId')
    while current and current not in seen:
        seen.add(current)
        parent = catalog.get(current)
        if not parent:
            lineage.append({'id':current, 'name':'Hauptchat nicht verfügbar'})
            break
        info = thread_identity(parent)
        lineage.append({'id':current, 'name':info['name']})
        current = info.get('parentId')
    return {**identity, 'lineage':list(reversed(lineage)),
            'rootId':lineage[-1]['id'] if lineage else t['id'],
            'rootName':lineage[-1]['name'] if lineage else identity['name'],
            'parentName':lineage[0]['name'] if lineage else '', 'depth':len(lineage)}


def emit(value):
    with OUT_LOCK:
        sys.stdout.write(json.dumps(value, ensure_ascii=False) + '\n')
        sys.stdout.flush()


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_suffix('.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        os.chmod(tmp, 0o600)
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def elicitation_confirmation(params):
    """Describe an MCP confirmation that can be answered without form input.

    Computer Use requests app access through an empty form. Other MCP forms
    may request credentials or structured values; never turn those into a
    blanket approval or invent their contents.
    """
    if not isinstance(params, dict) or params.get('mode') not in ('form', 'openai/form', 'openaiForm'):
        raise ValueError('Diese Art der Werkzeug-Rückfrage wird noch nicht unterstützt.')
    schema = params.get('requestedSchema')
    allowed = {'type', 'properties', 'required', 'additionalProperties', 'title', 'description', '$schema'}
    if (not isinstance(schema, dict) or schema.get('type') != 'object'
            or schema.get('properties') != {} or schema.get('required', []) != []
            or set(schema) - allowed
            or ('additionalProperties' in schema and not isinstance(schema['additionalProperties'], bool))):
        raise ValueError('Dieses Werkzeug benötigt ein Eingabeformular. Die Freigabe wurde nicht erteilt.')
    message, server = params.get('message'), params.get('serverName')
    if not isinstance(message, str) or not message.strip() or not isinstance(server, str) or not server.strip():
        raise ValueError('Die Werkzeug-Rückfrage ist unvollständig. Die Freigabe wurde nicht erteilt.')
    meta = params.get('_meta')
    meta = meta if isinstance(meta, dict) else {}
    app = meta.get('tool_params')
    app_id = app.get('app', '') if isinstance(app, dict) else ''
    app_id = app_id if isinstance(app_id, str) else ''
    app_name = app_id
    displays = meta.get('tool_params_display')
    if isinstance(displays, list):
        for field in displays:
            if isinstance(field, dict) and field.get('name') == 'app' and isinstance(field.get('value'), str):
                app_name = field['value']
                break
    persistence = meta.get('persist')
    return {'kind': 'computerUse' if meta.get('connector_id') == 'computer-use' and app_id.strip() else 'mcpConfirmation',
            'message': message, 'serverName': server, 'appId': app_id, 'appName': app_name,
            'warning': meta.get('subtitle') if isinstance(meta.get('subtitle'), str) else '',
            'toolName': meta.get('tool_name') if isinstance(meta.get('tool_name'), str) else '',
            'persistence': [value for value in ('session', 'always') if isinstance(persistence, list) and value in persistence]}


def load_organisation(agents_root):
    """Read configured responsibilities, without granting capabilities or editing files."""
    path = Path(agents_root).parent / 'agenten-organisation.json'
    try:
        with path.open('rb') as stream:
            raw = stream.read(128 * 1024 + 1)
        if len(raw) > 128 * 1024:
            raise ValueError('Datei ist grösser als 128 KiB')
        try:
            organisation = json.loads(raw)
        except (ValueError, UnicodeError):
            raise ValueError('ungültiges JSON') from None
        if not isinstance(organisation, dict) or type(organisation.get('schema_version')) is not int or organisation['schema_version'] != 1:
            raise ValueError('nicht unterstützte Organisationsversion')
        safe_id = lambda value: isinstance(value, str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,99}', value)
        root = organisation.get('root')
        if not safe_id(root):
            raise ValueError('ungültige zentrale Rolle')
        coordinator = organisation.get('coordinator')
        if 'coordinator' in organisation and (not safe_id(coordinator) or coordinator == root):
            raise ValueError('ungültige Ausführungskoordination')
        groups = {}
        for key in ('leaders', 'oversight'):
            values = organisation.get(key)
            if (not isinstance(values, list) or not all(safe_id(value) for value in values)
                    or len(values) != len(set(values))):
                raise ValueError('ungültige oder doppelte Zuordnung in ' + key)
            groups[key] = set(values)
        if not groups['leaders'] or root in groups['leaders'] | groups['oversight'] or groups['leaders'] & groups['oversight']:
            raise ValueError('Leitung und unabhängige Aufsicht müssen getrennt sein')
        if coordinator in groups['leaders'] | groups['oversight']:
            raise ValueError('Ausführungskoordination muss von Fachleitung und Aufsicht getrennt sein')
        rows = organisation.get('nodes')
        if not isinstance(rows, list) or not 1 <= len(rows) <= 256:
            raise ValueError('ungültige Rollenliste')
        nodes = {}
        kinds = {'executive', 'coordinator', 'leader', 'manager', 'specialist', 'oversight'}
        for node in rows:
            if not isinstance(node, dict) or not safe_id(node.get('id')) or node['id'] in nodes:
                raise ValueError('ungültige oder doppelte Rollen-ID')
            if not isinstance(node.get('kind'), str) or node['kind'] not in kinds:
                raise ValueError('ungültige Rollenebene')
            if 'parent' not in node or (node['parent'] is not None and not safe_id(node['parent'])):
                raise ValueError('ungültige übergeordnete Rolle')
            for key, limit in (('title', 200), ('domain', 200), ('summary', 2000)):
                if not isinstance(node.get(key), str) or not node[key].strip() or len(node[key]) > limit:
                    raise ValueError('ungültige Rollenbeschreibung: ' + key)
            nodes[node['id']] = node
        if root not in nodes or not (groups['leaders'] | groups['oversight']).issubset(nodes):
            raise ValueError('referenzierte Rolle fehlt in der Organisation')
        if coordinator is not None and coordinator not in nodes:
            raise ValueError('Ausführungskoordination fehlt in der Organisation')
        learning_lead = organisation.get('learning_lead')
        if 'learning_lead' in organisation and (
                not safe_id(learning_lead) or learning_lead not in groups['leaders']
                or learning_lead not in nodes or nodes[learning_lead]['kind'] != 'leader'
                or learning_lead in {root, coordinator} or learning_lead in groups['oversight']):
            raise ValueError('Ausbildungsleitung muss eine vorhandene operative Fachleitung sein')
        if nodes[root]['kind'] != 'executive' or nodes[root]['parent'] is not None:
            raise ValueError('zentrale Rolle muss die operative Wurzel sein')
        if {nid for nid, node in nodes.items() if node['kind'] == 'executive'} != {root}:
            raise ValueError('es darf nur eine zentrale Leitung geben')
        if {nid for nid, node in nodes.items() if node['kind'] == 'coordinator'} != ({coordinator} if coordinator else set()):
            raise ValueError('Ausführungskoordination und Rollenebene stimmen nicht überein')
        if coordinator and nodes[coordinator]['parent'] != root:
            raise ValueError('Ausführungskoordination muss unmittelbar der zentralen Leitung unterstellt sein')
        if {nid for nid, node in nodes.items() if node['kind'] == 'leader'} != groups['leaders']:
            raise ValueError('Leiterliste und Rollenebenen stimmen nicht überein')
        if {nid for nid, node in nodes.items() if node['kind'] == 'oversight'} != groups['oversight']:
            raise ValueError('Aufsichtsliste und Rollenebenen stimmen nicht überein')
        for nid, node in nodes.items():
            parent = node['parent']
            if nid in groups['oversight']:
                if parent is not None:
                    raise ValueError('unabhängige Aufsicht darf keinem Bereich unterstellt sein')
                continue
            if nid == root:
                continue
            if node['kind'] == 'executive' or parent not in nodes or parent in groups['oversight']:
                raise ValueError('ungültige operative Elternzuordnung')
            if nid == coordinator:
                continue
            if coordinator and parent == root:
                raise ValueError('unter der zentralen Leitung ist ausschliesslich die Ausführungskoordination vorgesehen')
            if (nid in groups['leaders']) != (parent == (coordinator or root)):
                raise ValueError('Fachleiter müssen unmittelbar der Ausführungskoordination zugeordnet sein')
            seen, cursor = {nid}, parent
            while cursor != root:
                if cursor in seen:
                    raise ValueError('zyklische Rollenunterordnung')
                seen.add(cursor)
                ancestor = nodes.get(cursor)
                if ancestor is None or ancestor['parent'] is None:
                    raise ValueError('operative Rolle ist nicht mit der Zentrale verbunden')
                cursor = ancestor['parent']
        return organisation, []
    except FileNotFoundError:
        return None, []
    except (OSError, ValueError) as exc:
        return None, ['agenten-organisation.json: ' + str(exc)]


class AgentStore:
    def __init__(self, root=CODEX_HOME / 'agents', backup_root=None):
        self.root = Path(root)
        self.backup_root = Path(backup_root) if backup_root else DATA / 'regel-sicherungen'
        self.write_lock = threading.Lock()

    def list(self):
        organisation, errors = load_organisation(self.root)
        titles = {node['id']: node['title'] for node in organisation['nodes']} if organisation else {}
        result = []
        for path in sorted(self.root.glob('*.toml')):
            try:
                raw = path.read_bytes()
                d = tomllib.loads(raw.decode('utf-8'))
                if not all(isinstance(d.get(k), str) and d[k].strip() for k in ('name','description','developer_instructions')):
                    raise ValueError('Name, Beschreibung oder Regeln fehlen')
                result.append({'id': path.stem, 'name': titles.get(path.stem, d['name']),
                    'role': d['name'], 'description': d['description'],
                    'instructions': d['developer_instructions'],
                    'effort': d.get('model_reasoning_effort', 'medium'),
                    'readOnly': d.get('sandbox_mode') == 'read-only',
                    'version': hashlib.sha256(raw).hexdigest()})
            except Exception as e:
                errors.append(f'{path.name}: {e}')
        configured_root = organisation['root'] if organisation else 'agenten_zentrale'
        result.sort(key=lambda x: (x['id'] != configured_root, x['name']))
        return result, errors

    def get(self, agent_id):
        roles, _ = self.list()
        return next((r for r in roles if r['id'] == agent_id), None)

    def update(self, params):
        if RUNTIME.platform == 'win32':
            raise ValueError('Agentenregeln werden unter Windows erst nach Prüfung der sicheren Dateirechte bearbeitet.')
        aid = params.get('agentId', '')
        if not isinstance(aid, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', aid):
            raise ValueError('Ungültiger Agent.')
        description, instructions = params.get('description'), params.get('instructions')
        if (not isinstance(description, str) or not isinstance(instructions, str)
                or not 5 <= len(description.strip()) <= 1000
                or not 10 <= len(instructions.strip()) <= 100000):
            raise ValueError('Bitte eine Zuständigkeit und konkrete Arbeitsregeln ausfüllen (höchstens 100 000 Zeichen).')
        path = self.root / (aid + '.toml')
        with self.write_lock:
            if path.is_symlink() or not path.is_file():
                raise ValueError('Agent nicht gefunden oder extern verknüpft. Bitte die Originaldatei bearbeiten.')
            raw = path.read_bytes()
            version = hashlib.sha256(raw).hexdigest()
            if params.get('version') != version:
                raise ValueError('Die Regeln wurden inzwischen an anderer Stelle geändert. Dein Entwurf bleibt erhalten. Lade den aktuellen Stand, bevor du speicherst.')
            original = tomllib.loads(raw.decode('utf-8'))
            changes = {'description': description, 'developer_instructions': instructions}
            if all(original.get(k) == v for k, v in changes.items()):
                return {'agent': self.get(aid), 'changed': False}
            doc = tomlkit.parse(raw.decode('utf-8'))
            for key, value in changes.items():
                if original.get(key) != value:
                    doc[key] = tomlkit.string(value, multiline='\n' in value)
            content = tomlkit.dumps(doc).encode('utf-8')
            # Unknown settings, nested tables and access restrictions must survive.
            if tomllib.loads(content.decode('utf-8')) != {**original, **changes}:
                raise ValueError('Die Agentendatei konnte nicht sicher aktualisiert werden.')
            backup_dir = self.backup_root / aid
            backup_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            backup = backup_dir / (version + '.toml')
            try:
                fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                if backup.read_bytes() != raw:
                    raise ValueError('Die vorhandene Sicherung stimmt nicht überein. Es wurde nichts geändert.')
            else:
                with os.fdopen(fd, 'wb') as f:
                    f.write(raw); f.flush(); os.fsync(f.fileno())
            fd, temp = tempfile.mkstemp(prefix='.' + aid + '-', suffix='.tmp', dir=self.root)
            try:
                with os.fdopen(fd, 'wb') as f:
                    os.fchmod(f.fileno(), path.stat().st_mode & 0o777)
                    f.write(content); f.flush(); os.fsync(f.fileno())
                if path.is_symlink() or path.read_bytes() != raw:
                    raise ValueError('Die Datei wurde während des Speicherns geändert. Bitte den aktuellen Stand laden.')
                os.replace(temp, path)
            finally:
                if os.path.exists(temp): os.unlink(temp)
            return {'agent': self.get(aid), 'changed': True}

    def create(self, params):
        if RUNTIME.platform == 'win32':
            raise ValueError('Agentenregeln werden unter Windows erst nach Prüfung der sicheren Dateirechte angelegt.')
        name = str(params.get('name', '')).strip()
        description = str(params.get('description', '')).strip()
        instructions = str(params.get('instructions', '')).strip()
        if not (2 <= len(name) <= 70 and 5 <= len(description) <= 1000 and 10 <= len(instructions) <= 20000):
            raise ValueError('Bitte Name, kurze Beschreibung und konkrete Arbeitsregeln ausfüllen.')
        slug = unicodedata.normalize('NFKD', name).encode('ascii','ignore').decode().lower()
        slug = re.sub(r'[^a-z0-9]+', '_', slug).strip('_')
        if not slug or not slug[0].isalpha():
            slug = 'agent_' + slug
        if slug in {'default','worker','explorer','enabled','max_threads','max_depth'}:
            raise ValueError('Dieser Name ist reserviert. Bitte einen anderen wählen.')
        existing, _ = self.list()
        if any(r['id'] == slug or r['name'].casefold() == name.casefold() for r in existing):
            raise ValueError('Ein Agent mit diesem Namen existiert bereits.')
        # A real standalone Codex agent, discovered by fresh Codex sessions.
        values = {'name': slug, 'description': description, 'model_reasoning_effort': 'high',
                  'developer_instructions': instructions}
        content = '\n'.join(k + ' = ' + json.dumps(v, ensure_ascii=False) for k,v in values.items()) + '\n'
        tomllib.loads(content)
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / (slug + '.toml')
        # O_EXCL prevents overwriting an agent created in another window.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        return slug, name


class SkillStore:
    """A catalog of installed skills. Only personal, original files can be saved."""
    MAX_BYTES = 1024 * 1024

    def __init__(self, codex_home=CODEX_HOME, agents_home=HOME / '.agents', backup_root=None):
        self.codex_home = Path(codex_home).absolute()
        self.agents_home = Path(agents_home).absolute()
        self.backup_root = Path(backup_root) if backup_root else DATA / 'skill-sicherungen'
        self.write_lock = threading.Lock()

    @staticmethod
    def _json(path):
        return json.loads(path.read_text(encoding='utf-8'))

    @staticmethod
    def _manifest(root):
        for name in ('.codex-plugin/plugin.json', 'plugin.json', '.claude-plugin/plugin.json'):
            path = root / name
            if path.is_file():
                return SkillStore._json(path)
        return {}

    def _sources(self):
        sources = [(self.codex_home / 'skills', 'Eigener Skill', True),
                   (self.agents_home / 'skills', 'Eigener Skill', True),
                   (self.codex_home / 'skills/.system', 'System', False)]
        self.source_keys = {str(self.codex_home / 'skills'):'personal:codex',
                            str(self.agents_home / 'skills'):'personal:agents',
                            str(self.codex_home / 'skills/.system'):'system:codex'}
        self.source_alias_roots = {}
        errors = []
        try:
            config_path = self.codex_home / 'config.toml'
            config = tomllib.loads(config_path.read_text()) if config_path.is_file() else {}
        except (OSError, ValueError):
            # Do not include configuration values or parser excerpts in the UI.
            config = {}
            errors.append('Das lokale Plugin-Register konnte nicht gelesen werden.')
        settings = config.get('plugins', {})
        cache = self.codex_home / 'plugins/cache'

        def active_root(market, name, source=None):
            installed = cache / market / name
            if source is not None:
                manifest = self._manifest(source)
                version = manifest.get('version')
                if isinstance(version, str) and (installed / version).is_dir():
                    return installed / version
                if source.is_dir():
                    return source
            # A single installed version is unambiguous. Never pick an arbitrary
            # cached version when an old version is still present.
            versions = [p for p in installed.iterdir() if p.is_dir() and not p.name.startswith('.')
                        and self._manifest(p)] if installed.is_dir() else []
            if len(versions) == 1:
                return versions[0]
            if len(versions) > 1:
                errors.append(f'{name}: Die aktive Plugin-Version ist im lokalen Register nicht eindeutig.')
            return None

        for key, setting in settings.items():
            if not isinstance(setting, dict) or setting.get('enabled') is not True or '@' not in key:
                continue
            name, market = key.rsplit('@', 1)
            if not all(re.fullmatch(r'[A-Za-z0-9_.-]+', value) for value in (name, market)):
                continue
            try:
                source = None
                market_setting = config.get('marketplaces', {}).get(market, {})
                if market_setting.get('source_type') == 'local':
                    market_root = Path(market_setting.get('source', ''))
                    registry_path = market_root / '.agents/plugins/marketplace.json'
                    if registry_path.is_file():
                        registry = self._json(registry_path)
                        entry = next((p for p in registry.get('plugins', []) if p.get('name') == name), None)
                        entry_source = entry.get('source', {}) if entry else {}
                        if entry_source.get('source') == 'local' and isinstance(entry_source.get('path'), str):
                            source = (market_root / entry_source['path']).resolve()
                root = active_root(market, name, source)
                if root:
                    sources.append((root / 'skills', 'Plugin · ' + name, False))
                    self.source_keys[str(root / 'skills')] = 'plugin:' + key
                    if source and self._manifest(source).get('version') == self._manifest(root).get('version'):
                        self.source_alias_roots[str(root / 'skills')] = [source / 'skills']
            except (OSError, ValueError, TypeError):
                errors.append(f'{name}: Das lokale Plugin-Register konnte nicht gelesen werden.')

        # Remote plugins carry an installation marker instead of a config entry.
        # Its ID is not a credential; the marker itself need not be exposed.
        remote = cache / 'openai-curated-remote'
        for marker in sorted(remote.glob('*/.codex-remote-plugin-install.json')):
            name = marker.parent.name
            key = name + '@openai-curated-remote'
            if key in settings:  # Already handled, including explicit disabled entries.
                continue
            try:
                if not isinstance(self._json(marker).get('remote_plugin_id'), str):
                    continue
                root = active_root('openai-curated-remote', name)
                if root:
                    sources.append((root / 'skills', 'Plugin · ' + name, False))
                    self.source_keys[str(root / 'skills')] = 'plugin:' + key
            except (OSError, ValueError, TypeError):
                errors.append(f'{name}: Die installierte Plugin-Version konnte nicht gelesen werden.')
        # Personal plugins can be installed without a marketplace-source entry.
        # Accept their original path only for one active package, matching
        # manifest identity/version; individual skill bytes are checked below.
        for root, origin, _ in sources:
            if not origin.startswith('Plugin · ') or str(root) in self.source_alias_roots:continue
            name=origin.removeprefix('Plugin · ')
            candidate=self.codex_home/'plugins'/name
            if len([s for s in sources if s[1]==origin])!=1:continue
            try:
                original=self._manifest(candidate);active=self._manifest(root.parent)
                if original.get('name')==name and original.get('version') and original.get('version')==active.get('version'):
                    self.source_alias_roots[str(root)]=[candidate/'skills']
            except (OSError,ValueError):pass
        return sources, errors

    @staticmethod
    def _directory(root, path):
        """Open a directory beneath root without following skill symlinks."""
        if RUNTIME.platform == 'win32' or not secure_skill_operations_available():
            raise ValueError('Sichere Skill-Dateizugriffe sind auf dieser Plattform noch nicht freigegeben.')
        relative = path.relative_to(root)
        if any(part in ('.', '..') for part in relative.parts) or root.is_symlink():
            raise ValueError('Verknüpfte oder externe Skill-Dateien werden nicht geöffnet.')
        fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
        try:
            for part in root.absolute().parts[1:] + relative.parts:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = child
            return fd
        except Exception:
            os.close(fd)
            raise

    @classmethod
    def _read_at(cls, directory_fd):
        fd = os.open('SKILL.md', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > cls.MAX_BYTES:
                raise ValueError('Die Skill-Datei ist ungültig oder grösser als 1 MB.')
            raw = stream.read(cls.MAX_BYTES + 1)
            if len(raw) > cls.MAX_BYTES:
                raise ValueError('Die Skill-Datei ist grösser als 1 MB.')
            return raw, info

    @staticmethod
    def _parse(content):
        if not isinstance(content, str) or '\x00' in content:
            raise ValueError('Bitte eine gültige Skill-Anleitung eingeben.')
        match = re.match(r'\A---[ \t]*\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)', content, re.DOTALL | re.MULTILINE)
        if not match:
            raise ValueError('Die Skill-Datei braucht einen YAML-Kopf zwischen zwei Zeilen mit --- .')
        try:
            # Reject duplicate keys and aliases, so a visible field cannot silently
            # override another one and recursive metadata cannot exhaust the app.
            for token in yaml.scan(match[1]):
                if isinstance(token, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken)):
                    raise ValueError('YAML-Verweise werden in Skill-Metadaten nicht unterstützt.')
            class UniqueLoader(yaml.SafeLoader):
                pass
            def mapping(loader, node, deep=False):
                result = {}
                for key_node, value_node in node.value:
                    key = loader.construct_object(key_node, deep=deep)
                    if not isinstance(key, str) or key in result:
                        raise ValueError('Der YAML-Kopf enthält doppelte oder ungültige Felder.')
                    result[key] = loader.construct_object(value_node, deep=deep)
                return result
            UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
            fields = yaml.load(match[1], Loader=UniqueLoader)
        except (yaml.YAMLError, RecursionError, TypeError):
            raise ValueError('Der YAML-Kopf ist ungültig. Bitte Name und Kurzbeschreibung prüfen.') from None
        if not isinstance(fields, dict) or not all(isinstance(fields.get(k), str) and fields[k].strip() for k in ('name', 'description')):
            raise ValueError('Im YAML-Kopf fehlen ein gültiger Name oder eine Kurzbeschreibung.')
        if len(fields['name']) > 200 or len(fields['description']) > 10000:
            raise ValueError('Name oder Kurzbeschreibung sind zu lang.')
        return fields, match, content[match.end():]

    def _catalog(self):
        sources, errors = self._sources()
        records, seen = {}, set()
        for root, origin, editable in sources:
            if not root.is_dir():
                continue
            if root.is_symlink():
                errors.append(f'{origin}: Ein verknüpfter Skill-Ordner wird ausgelassen.')
                continue
            for base, dirs, files in os.walk(root, followlinks=False):
                dirs[:] = sorted(d for d in dirs if not d.startswith('.') and not (Path(base) / d).is_symlink())
                if 'SKILL.md' not in files:
                    continue
                path = Path(base) / 'SKILL.md'
                key = str(path.absolute())
                if key in seen:
                    continue
                seen.add(key)
                try:
                    directory_fd = self._directory(root, path.parent)
                    try:
                        raw, _ = self._read_at(directory_fd)
                    finally:
                        os.close(directory_fd)
                    content = raw.decode('utf-8')
                    fields, _, body = self._parse(content)
                    skill_id = hashlib.sha256(key.encode()).hexdigest()
                    summary = {'id':skill_id, 'name':fields['name'], 'description':fields['description'],
                               'origin':origin, 'editable':editable,
                               'reference':{'source':self.source_keys[str(root)],'name':fields['name']}}
                    # Display metadata is optional and grants no additional access.
                    try:
                        metadata_fd = self._directory(root, path.parent / 'agents')
                        try:
                            fd = os.open('openai.yaml', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=metadata_fd)
                            with os.fdopen(fd, 'rb') as stream:
                                info = os.fstat(stream.fileno())
                                if stat.S_ISREG(info.st_mode) and info.st_size <= 65536:
                                    metadata = yaml.safe_load(stream.read(65537))
                                    display = metadata.get('interface', {}).get('display_name') if isinstance(metadata, dict) else None
                                    if isinstance(display, str) and 0 < len(display.strip()) <= 200:
                                        summary['displayName'] = display.strip()
                        finally:
                            os.close(metadata_fd)
                    except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError, RecursionError):
                        pass
                    if not editable:
                        summary['readOnlyReason'] = ('Dieser Skill gehört zu Codex und wird bei Updates verwaltet.'
                                                    if origin == 'System' else 'Dieser Skill gehört zu einem installierten Plugin und wird bei Plugin-Updates verwaltet.')
                    reference_paths=[str(path)]
                    for alias_root in self.source_alias_roots.get(str(root),[]):
                        alias=alias_root/path.relative_to(root)
                        try:
                            alias_fd=self._directory(alias_root,alias.parent)
                            try:alias_raw,_=self._read_at(alias_fd)
                            finally:os.close(alias_fd)
                            if alias_raw==raw:reference_paths.append(str(alias))
                        except (OSError,ValueError):pass
                    records[skill_id] = {'summary':summary, 'root':root, 'path':path, 'raw':raw,
                                         'reference_paths':reference_paths,
                                         'content':content, 'body':body}
                except (OSError, ValueError, UnicodeError):
                    errors.append(f'{path.parent.name}: Die Skill-Datei ist ungültig oder extern verknüpft und wurde ausgelassen.')
        return records, errors

    @staticmethod
    def _detail(record):
        return {**record['summary'], 'content':record['content'], 'body':record['body'],
                'version':hashlib.sha256(record['raw']).hexdigest(), 'path':str(record['path'])}

    def list(self):
        records, errors = self._catalog()
        return sorted((r['summary'] for r in records.values()), key=lambda x:(not x['editable'], x['name'].casefold(), x['origin'])), errors

    def read(self, skill_id):
        records, _ = self._catalog()
        if not isinstance(skill_id, str) or skill_id not in records:
            raise ValueError('Skill nicht gefunden. Bitte die Liste aktualisieren.')
        return self._detail(records[skill_id])

    def update(self, params):
        with self.write_lock:
            records, _ = self._catalog()
            record = records.get(params.get('id')) if isinstance(params.get('id'), str) else None
            if not record:
                raise ValueError('Skill nicht gefunden. Bitte die Liste aktualisieren.')
            if not record['summary']['editable']:
                raise ValueError(record['summary']['readOnlyReason'])
            raw = record['raw']
            version = hashlib.sha256(raw).hexdigest()
            if params.get('version') != version:
                raise ValueError('Der Skill wurde inzwischen an anderer Stelle geändert. Dein Entwurf bleibt erhalten. Lade den aktuellen Stand, bevor du speicherst.')
            if 'content' in params:
                content = params['content']
            else:
                description, body = params.get('description'), params.get('body')
                if not isinstance(description, str) or not description.strip() or not isinstance(body, str) or not body.strip():
                    raise ValueError('Bitte eine Kurzbeschreibung und eine konkrete Anleitung ausfüllen.')
                if description == record['summary']['description'] and body == record['body']:
                    return {'skill':self._detail(record), 'changed':False}
                fields, match, _ = self._parse(record['content'])
                # Patch the description node only; preserve all other YAML fields,
                # comments and formatting rather than reconstructing the header.
                node = yaml.compose(match[1], Loader=yaml.SafeLoader)
                desc_node = next(value for key, value in node.value if key.value == 'description')
                header = match[1]
                suffix = header[desc_node.end_mark.index:]
                replacement = json.dumps(description, ensure_ascii=False)
                if desc_node.style in ('|', '>') and suffix and not suffix.startswith(('\n', '\r\n')):
                    replacement += '\n'
                header = header[:desc_node.start_mark.index] + replacement + suffix
                # Block scalars consume their final newline; the closing delimiter
                # must still start on a separate line.
                header = header.rstrip('\r\n') + '\n'
                content = '---\n' + header + '---\n' + body
            fields, _, body = self._parse(content)
            if not body.strip() or len(content.encode('utf-8')) > self.MAX_BYTES:
                raise ValueError('Bitte eine konkrete Anleitung mit höchstens 1 MB speichern.')
            updated = content.encode('utf-8')
            if updated == raw:
                return {'skill':self._detail(record), 'changed':False}
            path = record['path']
            directory_fd = self._directory(record['root'], path.parent)
            temp_name = '.skill-' + secrets.token_hex(12) + '.tmp'
            try:
                current, info = self._read_at(directory_fd)
                if current != raw:
                    raise ValueError('Der Skill wurde während des Speicherns geändert. Bitte den aktuellen Stand laden.')
                # Backups contain the exact original bytes and are never overwritten.
                self.backup_root.mkdir(parents=True, exist_ok=True, mode=0o700)
                backup_root_fd = self._directory(self.backup_root, self.backup_root)
                try:
                    backup_dir = record['summary']['id']
                    try:
                        os.mkdir(backup_dir, 0o700, dir_fd=backup_root_fd)
                    except FileExistsError:
                        pass
                    backup_fd = os.open(backup_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=backup_root_fd)
                    try:
                        filename = version + '.md'
                        try:
                            fd = os.open(filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=backup_fd)
                        except FileExistsError:
                            fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=backup_fd)
                            with os.fdopen(fd, 'rb') as f:
                                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode) or f.read(self.MAX_BYTES + 1) != raw:
                                    raise ValueError('Die vorhandene Sicherung stimmt nicht überein. Es wurde nichts geändert.')
                        else:
                            with os.fdopen(fd, 'wb') as f:
                                f.write(raw); f.flush(); os.fsync(f.fileno())
                    finally:
                        os.close(backup_fd)
                finally:
                    os.close(backup_root_fd)
                fd = os.open(temp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, info.st_mode & 0o777, dir_fd=directory_fd)
                with os.fdopen(fd, 'wb') as f:
                    f.write(updated); f.flush(); os.fsync(f.fileno())
                current, _ = self._read_at(directory_fd)
                if current != raw:
                    raise ValueError('Der Skill wurde während des Speicherns geändert. Bitte den aktuellen Stand laden.')
                os.replace(temp_name, 'SKILL.md', src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
                os.fsync(directory_fd)
            finally:
                try:
                    os.unlink(temp_name, dir_fd=directory_fd)
                except FileNotFoundError:
                    pass
                os.close(directory_fd)
            result = self._detail({**record, 'raw':updated, 'content':content, 'body':body,
                                   'summary':{**record['summary'], 'name':fields['name'], 'description':fields['description']}})
            return {'skill':result, 'changed':True, 'backupPath':str(self.backup_root / record['summary']['id'] / (version + '.md'))}

    def create(self, params):
        if RUNTIME.platform == 'win32' or not secure_skill_operations_available():
            raise ValueError('Sichere Skill-Dateizugriffe sind auf dieser Plattform noch nicht freigegeben.')
        name, description, body = (params.get(k) for k in ('name','description','body'))
        if not isinstance(name,str) or not re.fullmatch(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*',name) or len(name)>63:
            raise ValueError('Bitte einen Namen mit kleinen Buchstaben, Zahlen und Bindestrichen eingeben (höchstens 63 Zeichen).')
        if not isinstance(description,str) or not 5<=len(description.strip())<=4000 or not isinstance(body,str) or not 10<=len(body.strip())<=200000:
            raise ValueError('Bitte beschreiben, wann der Skill hilft, und eine konkrete Anleitung ausfüllen.')
        content='---\nname: '+json.dumps(name)+'\ndescription: '+json.dumps(description,ensure_ascii=False)+'\n---\n\n'+body.strip()+'\n'
        self._parse(content)
        with self.write_lock:
            records,_=self._catalog()
            if any(r['summary']['reference']=={'source':'personal:codex','name':name} for r in records.values()):
                raise ValueError('Ein persönlicher Skill mit diesem Namen existiert bereits.')
            # Create only the fixed personal root, following no symlink component.
            root=self.codex_home/'skills'
            fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY)
            try:
                for part in root.absolute().parts[1:]:
                    try:os.mkdir(part,0o700,dir_fd=fd)
                    except FileExistsError:pass
                    child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
                    os.close(fd);fd=child
                try:os.mkdir(name,0o700,dir_fd=fd)
                except FileExistsError:raise ValueError('Dieser Skill-Ordner existiert bereits. Es wurde nichts überschrieben.') from None
                child=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
                temp='.skill-create-'+secrets.token_hex(12)+'.tmp'
                try:
                    out=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=child)
                    with os.fdopen(out,'wb') as stream:
                        stream.write(content.encode());stream.flush();os.fsync(stream.fileno())
                    os.link(temp,'SKILL.md',src_dir_fd=child,dst_dir_fd=child,follow_symlinks=False)
                    os.unlink(temp,dir_fd=child);os.fsync(child);os.fsync(fd)
                finally:
                    try:os.unlink(temp,dir_fd=child)
                    except FileNotFoundError:pass
                    os.close(child)
            except OSError:
                raise ValueError('Der persönliche Skill-Ordner ist nicht sicher beschreibbar. Es wurde kein vorhandener Skill überschrieben.') from None
            finally:os.close(fd)
            sid=hashlib.sha256(str((root/name/'SKILL.md').absolute()).encode()).hexdigest()
            return {'skill':self.read(sid)}


class RPCRejected(RuntimeError):
    """A definitive JSON-RPC error response, distinct from lost transport."""


class RPC:
    def __init__(self, on_event):
        executable = next((p for p in CLI_CANDIDATES if p.is_file() and os.access(p, os.X_OK)), None)
        if executable is None:
            raise RuntimeError('Codex wurde nicht gefunden. Bitte die Codex CLI installieren oder AGENTEN_ZENTRALE_CODEX_BIN setzen.')
        self.on_event = on_event
        self.pending = {}
        self.lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.seq = 0
        self.closed = False
        DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.process = subprocess.Popen([str(executable), 'app-server'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding='utf-8', bufsize=1, cwd=str(DATA))
        try:
            threading.Thread(target=self._read, daemon=True).start()
            self.call('initialize', {'clientInfo': {'name':'agentenzentrale','title':'Agenten-Zentrale','version':'2.0.18'},
                'capabilities': {'experimentalApi': True}})
            self.write({'method':'initialized','params':{}})
        except BaseException:
            # A failed constructor is never assigned to Service.rpc. Reap its
            # child here so refreshing cannot accumulate abandoned servers.
            self.close()
            raise

    def write(self, obj):
        with self.write_lock:
            if self.closed:
                raise RuntimeError('Codex-Verbindung beendet. Bitte die App neu öffnen.')
            self.process.stdin.write(json.dumps(obj) + '\n')
            self.process.stdin.flush()

    def call(self, method, params, timeout=45):
        with self.lock:
            self.seq += 1
            req_id = self.seq
            q = queue.Queue()
            self.pending[req_id] = q
        try:
            self.write({'id': req_id, 'method': method, 'params': params})
            result = q.get(timeout=timeout)
            if 'error' in result:
                error_type = RPCRejected if type(result['error'].get('code')) is int else RuntimeError
                raise error_type(result['error'].get('message', 'Codex-Anfrage fehlgeschlagen'))
            return result.get('result', {})
        except queue.Empty:
            raise RuntimeError('Codex antwortet nicht rechtzeitig. Bitte aktualisieren.')
        finally:
            with self.lock:
                self.pending.pop(req_id, None)

    def _read(self):
        try:
            for line in self.process.stdout:
                try:
                    msg = json.loads(line)
                    if 'method' not in msg and 'id' in msg:
                        with self.lock:
                            q = self.pending.get(msg['id'])
                        if q: q.put(msg)
                    else:
                        self.on_event(msg)
                except (ValueError, KeyError, TypeError):
                    continue
        finally:
            self.closed = True
            with self.lock:
                for q in self.pending.values():
                    q.put({'error':{'message':'Codex-Verbindung beendet. Bitte die App neu öffnen.'}})
            emit({'event':'disconnected'})

    def close(self):
        self.closed = True
        if self.process.poll() is None:
            try: self.process.terminate()
            except ProcessLookupError: pass
            try: self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try: self.process.kill()
                except ProcessLookupError: pass
                self.process.wait(timeout=3)


class Service:
    def __init__(self):
        self.agents = AgentStore()
        self.skills = SkillStore()
        self.state_path = DATA / 'zuordnung.json'
        self.state = {'assignments':{}, 'labels':{}}
        if self.state_path.exists():
            self.state = json.loads(self.state_path.read_text())
        self.running = {}
        self.approvals = {}
        self.approval_lock = threading.Lock()
        self.rpc = None
        self.thread_ids = set()
        self.start_lock = threading.RLock()
        self.state_lock = threading.RLock()
        self.connection_lock = threading.Lock()
        self.pending_starts = set()
        self.pending_start_checks = {}
        self.starting_count = 0
        self.closing = False
    def coordination(self):
        # Tests can construct a lightweight service around an in-memory RPC transport.
        with SERVICE_LOCK_INIT:
            for name, factory in (('start_lock', threading.RLock),
                                  ('state_lock', threading.RLock),
                                  ('connection_lock', threading.Lock)):
                if not hasattr(self, name): setattr(self, name, factory())
            if not hasattr(self, 'pending_starts'): self.pending_starts = set()
            if not hasattr(self, 'pending_start_checks'): self.pending_start_checks = {}
            if not hasattr(self, 'starting_count'): self.starting_count = 0
            if not hasattr(self, 'closing'): self.closing = False

    def connect(self):
        self.coordination()
        with self.connection_lock:
            if self.closing: raise RuntimeError('Die Agenten-Zentrale wird beendet.')
            if self.rpc is None:
                connection = RPC(self.event)
                if self.closing:
                    connection.close()
                    raise RuntimeError('Die Agenten-Zentrale wird beendet.')
                self.rpc = connection

    def save(self):
        self.coordination()
        with self.state_lock:
            atomic_json(self.state_path, self.state)

    def reconcile_pending_starts(self):
        """Bounded read-only reconciliation; never infer a lost start did not run.

        These are new threads, so an actually recorded terminal turn proves that
        their reserved slot is no longer active. Empty/unknown threads remain
        reserved instead of being restarted or silently treated as inactive.
        """
        self.coordination()
        if not self.rpc: return
        with self.approval_mutex():
            pending = list(self.pending_starts)
        now = time.monotonic()
        for tid in pending[:4]:
            if now - self.pending_start_checks.get(tid, now) < 5:
                continue
            self.pending_start_checks[tid] = now + 25  # at most once per 30 seconds
            try:
                thread = self.rpc.call('thread/read', {'threadId': tid, 'includeTurns': True}, timeout=2).get('thread', {})
                turns = thread.get('turns', [])
                if (thread.get('status', {}).get('type') == 'idle' and isinstance(turns, list) and turns and
                        all(turn.get('status') in ('completed', 'failed', 'interrupted') for turn in turns)):
                    with self.approval_mutex():
                        self.pending_starts.discard(tid)
                        self.pending_start_checks.pop(tid, None)
            except (RuntimeError, AttributeError, KeyError, TypeError):
                pass

    def approval_mutex(self):
        # Also permits lightweight Service test doubles created with __new__.
        if not hasattr(self, 'approval_lock'):
            self.approval_lock = threading.Lock()
        return self.approval_lock

    def resolve_approvals(self, predicate):
        with self.approval_mutex():
            keys = [key for key, request in self.approvals.items() if predicate(request)]
            for key in keys:
                self.approvals.pop(key, None)
        for key in keys:
            emit({'event': 'approvalResolved', 'requestId': key})

    def event(self, msg):
        method, p = msg.get('method',''), msg.get('params',{})
        tid = p.get('threadId')
        if 'id' in msg:
            supported = ['item/commandExecution/requestApproval','item/fileChange/requestApproval','item/tool/requestUserInput']
            if method == 'mcpServer/elicitation/request':
                try:
                    confirmation = elicitation_confirmation(p)
                except ValueError as error:
                    self.rpc.write({'id':msg['id'],'error':{'code':-32602,'message':str(error)}})
                    emit({'event':'notice','text':str(error)})
                    return
                p = {**p, 'elicitation': confirmation}
            if method in supported or method == 'mcpServer/elicitation/request':
                key = str(msg['id'])
                with self.approval_mutex():
                    if key in self.approvals:
                        return
                    self.approvals[key] = msg
                emit({'event':'approval','requestId':key,'method':method,'params':p})
            else:
                self.rpc.write({'id':msg['id'],'error':{'code':-32601,'message':'Diese Interaktion ist in der Agenten-Zentrale noch nicht verfügbar.'}})
                emit({'event':'notice','text':'Eine benötigte Interaktion wird von dieser App noch nicht unterstützt: ' + method})
        elif method == 'serverRequest/resolved':
            request_id = p.get('requestId')
            if request_id is not None:
                self.resolve_approvals(lambda request: str(request['id']) == str(request_id))
        elif method == 'turn/started':
            with self.approval_mutex():
                self.running[tid] = p['turn']['id']
                getattr(self, 'pending_starts', set()).discard(tid)
                getattr(self, 'pending_start_checks', {}).pop(tid, None)
            emit({'event':'started','threadId':tid})
        elif method == 'item/agentMessage/delta':
            emit({'event':'delta','threadId':tid,'itemId':p.get('itemId'),'text':p.get('delta','')})
        elif method == 'item/started':
            item = p.get('item',{})
            if item.get('type') not in ['agentMessage','reasoning','userMessage']:
                emit({'event':'activity','threadId':tid,'type':item.get('type')})
        elif method == 'turn/completed':
            with self.approval_mutex():
                self.running.pop(tid, None)
                getattr(self, 'pending_starts', set()).discard(tid)
                getattr(self, 'pending_start_checks', {}).pop(tid, None)
            turn_id = p.get('turn', {}).get('id')
            self.resolve_approvals(lambda request: request.get('params', {}).get('threadId') == tid
                and (turn_id is None or request.get('params', {}).get('turnId') in (None, turn_id)))
            emit({'event':'completed','threadId':tid,'status':p.get('turn',{}).get('status'), 'error':p.get('turn',{}).get('error')})
        elif method == 'error':
            emit({'event':'notice','text':p.get('error',{}).get('message','Codex meldet einen Fehler.')})

    def dispatch(self, action, p):
        if action != 'start':
            return self._dispatch(action, p)
        self.coordination()
        # Approval replies and RPC events remain responsive while starts are serialized.
        with self.start_lock:
            self.reconcile_pending_starts()
            with self.approval_mutex():
                if self.closing: raise ValueError('Die Agenten-Zentrale wird beendet.')
                if len(set(self.running) | self.pending_starts) + self.starting_count >= 4:
                    raise ValueError('Es laufen bereits vier Aufträge. Bitte einen abschliessen lassen.')
                self.starting_count += 1
            try:
                return self._dispatch(action, p)
            finally:
                with self.approval_mutex():
                    self.starting_count -= 1

    def _dispatch(self, action, p):
        if action == 'watchedChat':
            from chat_monitor import monitor_state
            return monitor_state(DATA)
        if action == 'status':
            return {'running': list(self.running)}
        if action == 'skills':
            if hasattr(self,'agents'):
                from skill_links import SkillLinks
                skills, errors = SkillLinks(self.agents,self.skills).skills_with_roles()
            else:skills, errors = self.skills.list()
            return {'skills':skills, 'errors':errors}
        if action == 'readSkill':
            detail=self.skills.read(p.get('id'))
            if hasattr(self,'agents'):
                from skill_links import SkillLinks
                rows,_=SkillLinks(self.agents,self.skills).skills_with_roles()
                detail['agents']=next((r.get('agents',[]) for r in rows if r['id']==detail['id']),[])
            return {'skill':detail}
        if action == 'updateSkill':
            return self.skills.update(p)
        if action == 'createSkill':
            return self.skills.create(p)
        if action == 'updateAgentSkills':
            from skill_links import SkillLinks
            result=SkillLinks(self.agents,self.skills).update(p)
            result['agent']['name']=self.state.get('labels',{}).get(result['agent']['id'],result['agent']['name'])
            return result
        if action == 'agents':
            if hasattr(self,'skills'):
                from skill_links import SkillLinks
                links=SkillLinks(self.agents,self.skills)
                roles, errors = links.roles()
                errors=errors+links.errors
            else:roles, errors = self.agents.list()
            for role in roles:
                role['name'] = self.state['labels'].get(role['id'], role['name'])
            organisation, organisation_errors = load_organisation(self.agents.root)
            errors += [error for error in organisation_errors if error not in errors]
            return {'agents':roles,'errors':errors,'vault':str(WORKSPACE),'organisation':organisation}
        if action == 'createAgent':
            slug, name = self.agents.create(p)
            self.coordination()
            with self.state_lock:
                self.state['labels'][slug] = name
                self.save()
            return {'id':slug}
        if action == 'updateAgent':
            result = self.agents.update(p)
            role = result['agent']
            role['name'] = self.state['labels'].get(role['id'], role['name'])
            return result
        if action == 'assign':
            tid, aid = p['threadId'], p.get('agentId','')
            if tid not in self.thread_ids: raise ValueError('Chat nicht geladen. Bitte aktualisieren.')
            if aid and not self.agents.get(aid): raise ValueError('Agent nicht gefunden.')
            self.coordination()
            with self.state_lock:
                if aid: self.state['assignments'][tid] = aid
                else: self.state['assignments'][tid] = ''
                self.save()
            return {}
        self.connect()
        if action == 'threads':
            selected_archive = bool(p.get('archived'))
            catalog = {}
            selected = {}
            def pages(filters):
                cursor = None
                while True:
                    params = {'limit':100,'sortKey':'updated_at','useStateDbOnly':True,**filters}
                    if cursor: params['cursor'] = cursor
                    page = self.rpc.call('thread/list',params)
                    yield from page.get('data',[])
                    cursor = page.get('nextCursor')
                    if not cursor: break
            # Keep both root catalogs for correct ancestry of archived children.
            for archived in [False, True]:
                for t in pages({'archived':archived,'sourceKinds':['cli','vscode','appServer','exec','subAgent','subAgentThreadSpawn','subAgentOther','subAgentReview','subAgentCompact','unknown']}):
                    catalog[t['id']] = t
                    if archived == selected_archive: selected[t['id']] = t
            # Some CLI versions omit spawned agents from sourceKinds listings.
            # The explicit ancestor filter retrieves all depths, without that filter.
            roots = [t for t in catalog.values() if not thread_identity(t)['child']]
            for root in roots:
                for child in pages({'ancestorThreadId':root['id'],'archived':selected_archive}):
                    catalog[child['id']] = child
                    selected[child['id']] = child
            # A child can outlive or be archived separately from its parent.
            pending = [thread_identity(t).get('parentId') for t in selected.values()]
            attempted = set()
            while pending:
                tid = pending.pop()
                if not tid or tid in catalog or tid in attempted: continue
                attempted.add(tid)
                try:
                    parent = self.rpc.call('thread/read',{'threadId':tid,'includeTurns':False})['thread']
                    catalog[tid] = parent
                    pending.append(thread_identity(parent).get('parentId'))
                except RuntimeError: pass
            data = list(selected.values())
            data.sort(key=lambda t:t.get('updatedAt',0), reverse=True)
            roles, _ = self.agents.list()
            result=[]
            for t in data:
                self.thread_ids.add(t['id'])
                aid = self.state['assignments'].get(t['id'])
                if aid is None:
                    name = re.sub(r'^[^\w]+','',t.get('name') or '').strip().casefold()
                    aid = next((r['id'] for r in roles if t.get('agentRole') == r['role'] or name == r['name'].casefold()), '')
                result.append({'id':t['id'],**thread_hierarchy(t,catalog),'agentId':aid,
                    'updatedAt':t.get('updatedAt',0),'cwd':t.get('cwd',''),
                    'task':(t.get('preview') or '')[:1200] if thread_identity(t)['child'] else '',
                    'running':t['id'] in self.running})
            self.catalog = catalog
            return {'threads':result,'running':list(self.running),'at':time.time()}
        if action == 'threadInfo':
            tid = p['threadId']
            catalog = getattr(self,'catalog',{})
            t = catalog.get(tid) or self.rpc.call('thread/read',{'threadId':tid,'includeTurns':False})['thread']
            self.thread_ids.add(tid)
            return {'id':tid, **thread_hierarchy(t,catalog),
                    'agentId':self.state['assignments'].get(tid,''),
                    'updatedAt':t.get('updatedAt',0),'cwd':t.get('cwd','')}
        if action == 'history':
            params = {'threadId':p['threadId'],'limit':100,'sortDirection':'desc'}
            if p.get('cursor'):params['cursor'] = p['cursor']
            page = self.rpc.call('thread/items/list',params)
            messages=[]
            for entry in reversed(page.get('data',[])):
                item = entry.get('item',{})
                kind = item.get('type')
                if kind == 'agentMessage':
                    text = item.get('text','')
                    role = 'assistant'
                elif kind == 'userMessage':
                    text = '\n'.join(c.get('text','') for c in item.get('content',[]) if c.get('type')=='text')
                    # Show the user's actual request, not injected app context.
                    if '## My request:' in text: text = text.split('## My request:',1)[1].strip()
                    role = 'user'
                else: continue
                if text:messages.append({'id':item.get('id',''),'role':role,'text':text})
            return {'messages':messages,'cursor':page.get('nextCursor')}
        if action == 'start':
            agent = self.agents.get(p.get('agentId'))
            prompt = str(p.get('prompt','')).strip()
            mode = p.get('mode', 'default')
            if mode not in ('default', 'plan'):
                raise ValueError('Unbekannter Auftragsmodus.')
            if not agent:raise ValueError('Bitte einen Agenten auswählen.')
            if not prompt or len(prompt)>40000:raise ValueError('Bitte einen Auftrag mit höchstens 40 000 Zeichen eingeben.')
            access = 'read-only' if agent['readOnly'] or p.get('access') != 'write' else 'workspace-write'
            role_instructions = agent['instructions']
            if hasattr(self,'skills'):
                from skill_links import SkillLinks
                role_instructions=SkillLinks(self.agents,self.skills).runtime_instructions(agent)
            instructions = (role_instructions + '\n\nDu arbeitest in der Agenten-Zentrale. '
                            'Nutze die Werkzeuge, die für diesen Auftrag verfügbar sind. '
                            'Versende externe Nachrichten nur auf ausdrücklichen Auftrag.')
            check_job_workspace(WORKSPACE)
            start_params = {'cwd':str(WORKSPACE),'sandbox':access,
                            'approvalPolicy':'on-request','developerInstructions':instructions}
            result = self.rpc.call('thread/start', start_params, timeout=180)
            tid = result['thread']['id']
            self.thread_ids.add(tid)
            with self.state_lock:
                self.state['assignments'][tid] = agent['id']
                self.save()
            title = self.state['labels'].get(agent['id'],agent['name']) + ' · ' + prompt.split('\n')[0][:65]
            self.rpc.call('thread/name/set',{'threadId':tid,'name':title})
            turn = {'threadId':tid, 'effort':agent['effort'],
                    'input':[{'type':'text','text':prompt,'text_elements':[]}]}
            if mode == 'plan':
                turn['collaborationMode'] = {
                    'mode':'plan',
                    'settings':{'model':result['model'], 'reasoning_effort':agent['effort'],
                                'developer_instructions':None},
                }
            with self.approval_mutex():
                self.pending_starts.add(tid)
                self.pending_start_checks[tid] = time.monotonic()
            try:
                started = self.rpc.call('turn/start', turn)
            except RPCRejected:
                with self.approval_mutex():
                    self.pending_starts.discard(tid)
                    self.pending_start_checks.pop(tid, None)
                raise
            started_turn = started.get('turn') if isinstance(started, dict) else None
            turn_id = started_turn.get('id') if isinstance(started_turn, dict) else None
            return {'threadId':tid,'name':title, **({'turnId': turn_id} if isinstance(turn_id, str) else {})}
        if action == 'stop':
            tid=p['threadId']
            if tid in self.running:self.rpc.call('turn/interrupt',{'threadId':tid,'turnId':self.running[tid]})
            return {}
        if action == 'answer':
            key = str(p['requestId'])
            with self.approval_mutex():
                req = self.approvals.get(key)
                if req is None:raise ValueError('Diese Rückfrage ist nicht mehr offen.')
                if req['method']=='item/tool/requestUserInput':
                    result={'answers':p.get('answers',{})}
                elif req['method']=='mcpServer/elicitation/request':
                    elicitation_confirmation(req['params'])
                    # No persistence metadata: this is an explicit current-request
                    # response, never a saved or automatic app permission.
                    accept = p.get('accept') is True
                    result={'action':'accept' if accept else 'decline',
                            'content':{} if accept else None, '_meta':None}
                else:result={'decision':'accept' if p.get('accept') is True else 'decline'}
                self.rpc.write({'id':req['id'],'result':result})
                # A failed handoff must not silently discard the pending question.
                if self.approvals.get(key) is req:
                    self.approvals.pop(key, None)
            return {}
        raise ValueError('Unbekannte Aktion')

    def close(self):
        self.closing = True
        if self.rpc:
            self.rpc.close()



class RequestDispatcher:
    """Run bounded job starts without blocking navigation or pending approvals."""
    def __init__(self, service):
        self.service = service
        self.native_starts = threading.BoundedSemaphore(4)

    def execute(self, request):
        try:
            result=self.service.dispatch(request['action'],request.get('params',{}))
            emit({'id':request['id'],'result':result})
        except Exception as e:
            emit({'id':request.get('id'),'error':str(e)})

    def submit(self, request):
        action = request.get('action')
        if action != 'start':
            self.execute(request)
            return
        if not self.native_starts.acquire(blocking=False):
            emit({'id':request.get('id'),'error':'Es warten bereits vier Auftragsstarts. Bitte den aktuellen Stand prüfen.'})
            return

        def work():
            try:
                self.execute(request)
            finally:
                self.native_starts.release()
        try:
            threading.Thread(target=work, name='job-start', daemon=True).start()
        except Exception:
            self.native_starts.release()
            emit({'id':request.get('id'),'error':'Auftrag konnte nicht gestartet werden.'})


def main():
    service=Service()
    atexit.register(service.close)
    dispatcher = RequestDispatcher(service)
    for line in sys.stdin:
        request = {}
        try:
            request=json.loads(line)
            if not isinstance(request, dict):
                raise ValueError('Anfrage muss ein Objekt sein.')
            dispatcher.submit(request)
        except Exception as e:
            emit({'id':request.get('id') if isinstance(request, dict) else None,'error':str(e)})


if __name__=='__main__':main()
