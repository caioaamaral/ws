"""Where the records go, and how a line is appended.

Each workspace keeps its own sessions' records in `<ws>/metrics/`; `$WS_HOME/metrics/` (`~/ws/metrics/`) keeps the
machine-wide ones (the OpenTelemetry events) and the tables built from all of them. The workspaces are the ones `ws`
finds (`ws_list` of `lib/ws/common.sh`). `CLAUDE_METRICS_ROOT`, when set, sends everything to one folder instead:
the tests use it.
"""
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def ws_home():
    return Path(os.environ.get('WS_HOME') or Path.home() / 'ws')


def now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def ts(value):
    """A time as ISO UTC text, from ISO text, a datetime or epoch milliseconds."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, timezone.utc).isoformat(timespec='milliseconds').replace(
            '+00:00', 'Z')
    text = str(value)
    if len(text) == 24 and text.endswith('Z'):
        return text
    try:
        moment = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError:
        return text
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return moment.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def when(text):
    """The moment of a time written by `ts`."""
    return datetime.fromisoformat(text.replace('Z', '+00:00'))


def is_workspace(path):
    return bool(path) and (Path(path) / '.ws' / 'config').is_file()


def instance_metrics():
    return Path(os.environ.get('CLAUDE_METRICS_ROOT') or ws_home() / 'metrics')


def runtime_dir():
    """`$XDG_RUNTIME_DIR`, else `/run/user/<uid>` when it exists, else `/tmp`: the hook and the receiver (a user
    service, which has the variable) must agree, and a session started without it (ssh, cron) would not."""
    base = os.environ.get('XDG_RUNTIME_DIR')
    if base:
        return Path(base)
    run = Path('/run/user') / str(os.getuid())
    return run if run.is_dir() else Path('/tmp')


def state_dir():
    """`<runtime dir>/claude-metrics/`: what the hook keeps between events, gone at the next boot."""
    folder = runtime_dir() / 'claude-metrics'
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _marker(session):
    """The marker file of a session id, or None for an id that is not a plain name (a path, `.`, `..`)."""
    session = str(session or '')
    if not session or '/' in session or session.startswith('.'):
        return None
    return state_dir() / 'sessions' / session


def mark_session(session, on=True):
    """Marks a session as a `ws` session whose events are kept: the `ws` plugin's hook ran at its start, in a
    workspace with telemetry on. The receiver keeps only marked ones; `on=False` takes the mark away. The hook calls
    it at `SessionStart` only, so a session keeps its choice until it is started or resumed again."""
    marker = _marker(session)
    if not marker:
        return
    if on:
        marker.parent.mkdir(exist_ok=True)
        marker.touch()
    else:
        marker.unlink(missing_ok=True)


def is_marked(session):
    marker = _marker(session)
    return bool(marker) and marker.exists()


COMMON_SH = Path(__file__).resolve().parent.parent / 'ws' / 'common.sh'


def workspaces():
    """(name, path) of `$WS_HOME` and of every workspace `ws` finds, deepest paths first."""
    home = ws_home()
    found = {home.resolve() if home.exists() else home: config_name(home) or home.name}
    try:
        out = subprocess.run(['bash', '-c', '. "$1" && ws_list', 'ws_list', str(COMMON_SH)],
                             capture_output=True, text=True).stdout
    except OSError:
        out = ''
    for line in out.splitlines():
        path = Path(line)
        found.setdefault(path, config_name(path) or path.name)
    return sorted(((name, path) for path, name in found.items()), key=lambda item: len(str(item[1])), reverse=True)


def config_name(path):
    try:
        return subprocess.run(['git', 'config', '-f', str(Path(path) / '.ws' / 'config'), 'workspace.name'],
                              capture_output=True, text=True).stdout.strip() or None
    except OSError:
        return None


def _config_bool(path, key):
    """A boolean key of a workspace's .ws/config: True, False, or None when unset or unreadable."""
    try:
        out = subprocess.run(['git', 'config', '-f', str(Path(path) / '.ws' / 'config'), '--type=bool', '--get', key],
                             capture_output=True, text=True).stdout.strip()
    except OSError:
        return None
    return {'true': True, 'false': False}.get(out)


def telemetry_on(workspace):
    """Whether a workspace's sessions send their OpenTelemetry events to the receiver: `metrics.telemetry` of its
    .ws/config, else of the instance's (`$WS_HOME`, unless the workspace is isolated), else on. A workspace only
    narrows the machine's setting (`~/.config/ws/config`, which `ws bootstrap` reads): off here drops its events."""
    own = _config_bool(workspace, 'metrics.telemetry')
    if own is not None:
        return own
    if _config_bool(workspace, 'workspace.isolated'):
        return True
    return _config_bool(ws_home(), 'metrics.telemetry') is not False


def workspace_from_env(env=None):
    """The session's workspace: $WS_TARGET, else $WS_ACTIVE, else $CLAUDE_PROJECT_DIR, the first holding a .ws/config;
    else $WS_HOME."""
    env = os.environ if env is None else env
    for key in ('WS_TARGET', 'WS_ACTIVE', 'CLAUDE_PROJECT_DIR'):
        if is_workspace(env.get(key)):
            return Path(env[key])
    return ws_home()


def workspace_of_path(path, roots=None):
    """The deepest workspace holding `path`, else the instance: for records found outside a session. `roots` is
    `workspaces()` when the caller already has it."""
    path = Path(path)
    for _, root in roots if roots is not None else workspaces():
        try:
            path.relative_to(root)
            return root
        except ValueError:
            pass
    return ws_home()


def metrics_of(workspace):
    if os.environ.get('CLAUDE_METRICS_ROOT'):
        return instance_metrics()
    return Path(workspace) / 'metrics'


def all_metrics():
    """Every metrics folder the build reads, once each."""
    if os.environ.get('CLAUDE_METRICS_ROOT'):
        return [instance_metrics()]
    seen, out = set(), []
    for _, root in workspaces():
        folder = (root / 'metrics').resolve()
        if folder not in seen and folder.is_dir():
            seen.add(folder)
            out.append(root / 'metrics')
    return out


def append(metrics, source, record):
    """Append one JSON line to `<metrics>/raw/<source>/<UTC day>.jsonl`, in a single write."""
    folder = Path(metrics) / 'raw' / source
    folder.mkdir(parents=True, exist_ok=True)
    line = (json.dumps(record, separators=(',', ':'), ensure_ascii=False) + '\n').encode()
    fd = os.open(folder / f'{datetime.now(timezone.utc):%Y-%m-%d}.jsonl', os.O_WRONLY | os.O_APPEND | os.O_CREAT,
                 0o600)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)


def read_jsonl(path):
    """The records of a JSON lines file, gzipped or not; a broken line (a write cut short) is skipped."""
    import gzip
    path = Path(path)
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8', errors='replace') as f:
        for number, line in enumerate(f):
            try:
                yield number, json.loads(line)
            except json.JSONDecodeError:
                continue
