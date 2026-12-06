"""Runtime paths for the Agenten-Zentrale.

This module never creates directories, reads credentials, or starts a process.
An environment override is deliberate: an invalid value must not silently fall
back to another installation or another workspace.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import sys


def _directory(env, name, default):
    raw = env.get(name)
    if raw is None:
        return Path(default)
    if not isinstance(raw, str) or not raw.strip() or any(c in raw for c in '\x00\r\n'):
        raise ValueError(f'{name}: Bitte einen gültigen absoluten Ordnerpfad angeben.')
    path = Path(raw.strip()).expanduser()
    if not path.is_absolute():
        raise ValueError(f'{name}: Relative Pfade sind nicht zulässig.')
    if path.exists() and not path.is_dir():
        raise ValueError(f'{name}: Der angegebene Pfad ist kein Ordner.')
    return path


def _executable(env, name, default, which, *, allow_name=True):
    raw = env.get(name)
    if raw is None:
        return Path(default) if default else None
    if not isinstance(raw, str) or not raw.strip() or any(c in raw for c in '\x00\r\n'):
        raise ValueError(f'{name}: Bitte ein gültiges Programm angeben.')
    raw = raw.strip()
    path = Path(raw).expanduser()
    if not path.is_absolute():
        if not allow_name:
            raise ValueError(f'{name}: Bitte einen absoluten Programmpfad angeben.')
        # A bare command is looked up without a shell. Relative file paths and
        # strings containing command-line arguments are intentionally rejected.
        if '/' in raw or '\\' in raw or path.name != raw:
            raise ValueError(f'{name}: Einen absoluten Programmpfad oder Programmnamen angeben.')
        found = which(raw)
        if not found:
            raise ValueError(f'{name}: Das angegebene Programm wurde nicht gefunden.')
        path = Path(found)
    if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError(f'{name}: Das angegebene Programm ist nicht ausführbar.')
    return path


@dataclass(frozen=True)
class RuntimeConfig:
    platform: str
    home: Path
    codex_home: Path
    workspace: Path
    data: Path
    python: Path
    codex_candidates: tuple

    def paths(self):
        return {name: str(getattr(self, name)) for name in
                ('codex_home', 'workspace', 'data', 'python')}


def load_runtime(env=None, *, platform=None, home=None, which=None):
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    home = Path.home() if home is None else Path(home)
    which = shutil.which if which is None else which
    windows = platform == 'win32'
    if windows:
        # Windows' profile location replaces macOS Library/Application Support.
        appdata = _directory(env, 'LOCALAPPDATA', home / 'AppData' / 'Local')
        default_data = appdata / 'Agenten-Zentrale-Public'
    else:
        default_data = home / 'Library' / 'Application Support' / 'Agenten-Zentrale-Public'

    codex_home = _directory(env, 'CODEX_HOME', home / '.codex')
    workspace = _directory(env, 'AGENTEN_ZENTRALE_WORKSPACE', home / 'Documents' / 'Agenten-Arbeitsbereich')
    data = _directory(env, 'AGENTEN_ZENTRALE_DATA_DIR', default_data)
    python = _executable(env, 'AGENTEN_ZENTRALE_PYTHON', Path(sys.executable), which, allow_name=False)
    explicit_codex = _executable(env, 'AGENTEN_ZENTRALE_CODEX_BIN', None, which)
    if explicit_codex is not None:
        candidates = [explicit_codex]
    else:
        candidates = []
        if not windows:
            candidates.extend([
                Path('/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex'),
                Path('/Applications/Codex.app/Contents/Resources/codex'),
                home / '.local/bin/codex', Path('/opt/homebrew/bin/codex'),
            ])
        found = which('codex.exe' if windows else 'codex')
        if found:
            candidates.append(Path(found))
    return RuntimeConfig(platform, home, codex_home, workspace, data,
                         python, tuple(dict.fromkeys(candidates)))


def secure_skill_operations_available():
    """Check capabilities, without attempting any file operation."""
    return (hasattr(os, 'O_DIRECTORY') and hasattr(os, 'O_NOFOLLOW')
            and hasattr(os, 'fchmod') and os.open in os.supports_dir_fd
            and os.stat in os.supports_dir_fd and os.link in os.supports_dir_fd
            and os.unlink in os.supports_dir_fd and os.rename in os.supports_dir_fd)
