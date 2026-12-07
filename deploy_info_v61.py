"""V6.1 deploy diagnostics: which commit is running, and where (never what) the odds key was found.

* build_stamp(): the checked-out commit read from .git at runtime (no subprocess), else a commit env var, else
  'unknown'. Lets anyone compare the live app with GitHub main.
* find_odds_key(secrets, environ): the documented top-level ODDS_API_KEY wins unchanged (including the existing
  'non-string = configuration error' behaviour). Only when it is absent: case variants / common aliases at top level,
  then an odds-named secrets section ([odds] api_key, [the_odds_api] key, ...), then the ODDS_API_KEY environment
  variable. Returns (value, where); `where` names the location only. Read on every rerun, never at import time.
"""
from collections.abc import Mapping
import os

ALIASES = ('ODDS_API_KEY', 'THE_ODDS_API_KEY', 'THEODDSAPI_KEY', 'ODDSAPI_KEY', 'ODDS_KEY')
SECTION_KEYS = ('ODDS_API_KEY', 'API_KEY', 'KEY', 'APIKEY')
ENV_NAMES = ('ODDS_API_KEY', 'THE_ODDS_API_KEY')
COMMIT_ENVS = ('GIT_COMMIT', 'COMMIT_SHA', 'GITHUB_SHA', 'SOURCE_COMMIT')
CODE_MARK = 'v6.1 price-gap scope'   # bump with user-visible releases; proves the code version even without .git
HERE = os.path.dirname(os.path.abspath(__file__))


def _items(m):
    try:
        return list(m.items())
    except Exception:   # st.secrets raises when no secrets file exists
        return []


def _clean(v):
    """Bare key text (forgives ` = "abc"`-style pastes); non-strings pass through unchanged."""
    if not isinstance(v, str):
        return v
    from odds_api_v45 import clean_key
    return clean_key(v)


def _norm(k):
    return str(k).strip().upper().replace('-', '_').replace(' ', '_')


def find_odds_key(secrets=None, environ=None):
    environ = os.environ if environ is None else environ
    top = _items(secrets) if secrets is not None else []
    for k, v in top:
        if k == 'ODDS_API_KEY':                       # documented location: unchanged semantics
            return _clean(v), 'secrets: top-level ODDS_API_KEY'
    for k, v in top:
        if _norm(k) in ALIASES and isinstance(v, str) and _clean(v):
            return _clean(v), f'secrets: top-level {k}'
    for k, v in top:
        if isinstance(v, Mapping) and 'ODDS' in _norm(k):
            for sk, sv in _items(v):
                if _norm(sk) in SECTION_KEYS + ALIASES and isinstance(sv, str) and _clean(sv):
                    return _clean(sv), f'secrets: [{k}] {sk}'
    for k, v in top:                                   # any section holding an ODDS_API_KEY-style name
        if isinstance(v, Mapping):
            for sk, sv in _items(v):
                if _norm(sk) in ALIASES and isinstance(sv, str) and _clean(sv):
                    return _clean(sv), f'secrets: [{k}] {sk}'
    for name in ENV_NAMES:
        v = environ.get(name)
        if isinstance(v, str) and _clean(v):
            return _clean(v), f'environment: {name}'
    return '', None


BACKUP_NAMES = ('ODDS_API_KEY_2', 'ODDS_API_KEY2', 'ODDS_API_KEY_BACKUP', 'ODDS_API_KEY_SECONDARY', 'ODDS_API_KEY_ALT',
                'ODDS_API_KEY_FALLBACK', 'BACKUP_ODDS_API_KEY', 'SECONDARY_ODDS_API_KEY', 'THE_ODDS_API_KEY_2',
                'ODDS_API_BACKUP_KEY', 'ODDS_KEY_2', 'ODDS_API_KEY_TWO', 'THE_ODDS_API_KEY2', 'PAID_ODDS_API_KEY',
                'ODDS_PAID_API_KEY', 'ODDS_API_PAID_KEY', 'FREE_ODDS_API_KEY')
LIST_NAMES = ('ODDS_API_KEYS', 'THE_ODDS_API_KEYS')
BACKUP_SECTION_KEYS = ('API_KEY_2', 'KEY_2', 'BACKUP', 'BACKUP_KEY', 'BACKUP_API_KEY', 'SECONDARY', 'SECONDARY_KEY',
                       'SECONDARY_API_KEY', 'FALLBACK_KEY', 'ALT_KEY') + BACKUP_NAMES
SGO_NAMES = ('SGO_API_KEY', 'SPORTSGAMEODDS_API_KEY', 'SPORTS_GAME_ODDS_API_KEY', 'SGO_KEY', 'SPORTSGAMEODDS_KEY')


def find_extra_keys(secrets=None, environ=None, primary=''):
    """Second odds credentials, by location only (values are returned for use, never shown):
    {'backup': (value, where) | None   # a second The Odds API key: failover on 401/403/429
     'sgo': (value, where) | None      # SportsGameOdds key (SGO_API_KEY): merged game-line books
     'other': [names]}                 # other odds-named secrets this app has no documented adapter for (not used)"""
    environ = os.environ if environ is None else environ
    top = _items(secrets) if secrets is not None else []
    out, used = {'backup': None, 'sgo': None, 'other': []}, set()
    primary = _clean(primary) if isinstance(primary, str) else ''

    def ok(v):
        return isinstance(v, str) and bool(_clean(v)) and _clean(v) != primary

    for k, v in top:
        n = _norm(k)
        if out['backup'] is None and n in BACKUP_NAMES and ok(v):
            out['backup'] = (_clean(v), f'secrets: top-level {k}'); used.add(k)
        elif out['sgo'] is None and n in SGO_NAMES and isinstance(v, str) and v.strip():
            out['sgo'] = (_clean(v), f'secrets: top-level {k}'); used.add(k)
    for k, v in top:
        if not isinstance(v, Mapping):
            continue
        n = _norm(k)
        for sk, sv in _items(v):
            sn = _norm(sk)
            if out['sgo'] is None and (('SGO' in n or 'SPORTSGAMEODDS' in n.replace('_', '')) and sn in SECTION_KEYS
                                       or sn in SGO_NAMES) and isinstance(sv, str) and sv.strip():
                out['sgo'] = (_clean(sv), f'secrets: [{k}] {sk}')
            elif out['backup'] is None and ('ODDS' in n and sn in BACKUP_SECTION_KEYS or sn in BACKUP_NAMES) and ok(sv):
                out['backup'] = (_clean(sv), f'secrets: [{k}] {sk}')
    if out['backup'] is None:   # a second alias at top level holding a DIFFERENT value than the primary key
        for k, v in top:
            if k != 'ODDS_API_KEY' and _norm(k) in ALIASES and ok(v) and primary:
                out['backup'] = (_clean(v), f'secrets: top-level {k}'); used.add(k)
                break
    for name in BACKUP_NAMES:
        if out['backup'] is None and ok(environ.get(name)):
            out['backup'] = (_clean(environ[name]), f'environment: {name}')
    for name in SGO_NAMES:
        if out['sgo'] is None and isinstance(environ.get(name), str) and environ[name].strip():
            out['sgo'] = (_clean(environ[name]), f'environment: {name}')
    if out['backup'] is None:
        paid = _paid_from_list(secrets, environ, primary)
        if paid:
            out['backup'] = paid
    known = set(ALIASES) | set(BACKUP_NAMES) | set(SGO_NAMES) | set(LIST_NAMES)
    out['other'] = sorted(k for k, v in top if isinstance(v, str) and _norm(k) not in known
                          and any(t in _norm(k) for t in ('ODDS', 'JAM', 'BOOK', 'ESPN', 'DRAFTKINGS', 'FANDUEL')))
    return out


def _list_values(value):
    if isinstance(value, (list, tuple)):
        return [x.strip() for x in value if isinstance(x, str) and x.strip()]
    if isinstance(value, str) and value.strip():
        if ',' in value:
            return [p.strip() for p in value.split(',') if p.strip()]
        return [value.strip()]
    return []


def _paid_from_list(secrets, environ, primary=''):
    """A list secret (ODDS_API_KEYS) can supply the fallback key: the first value that is not the paid primary."""
    top = _items(secrets) if secrets is not None else []
    environ = environ if environ is not None else {}
    for k, v in top:
        if _norm(k) in LIST_NAMES:
            extras = [x for x in _list_values(v) if x != primary]
            if extras:
                return extras[0], f'secrets: top-level {k}'
            if not primary and _list_values(v):
                # only the list is present: first value is the only / paid key
                return _list_values(v)[0], f'secrets: top-level {k}'
    for name in LIST_NAMES:
        extras = [x for x in _list_values(environ.get(name)) if x != primary]
        if extras:
            return extras[0], f'environment: {name}'
        vals = _list_values(environ.get(name))
        if not primary and vals:
            return vals[0], f'environment: {name}'
    return None


def secret_name(where):
    """Human secret / location name from a find_* `where` string. Never a key value."""
    if not where:
        return ''
    for prefix in ('secrets: top-level ', 'environment: ', 'secrets: '):
        if where.startswith(prefix):
            return where[len(prefix):]
    return where


def odds_key_entries(secrets=None, environ=None):
    """The Odds API keys in request order: paid (ODDS_API_KEY / aliases) first, then backup (PAID_ODDS_API_KEY / ...).

    Each entry is {'value', 'where', 'name', 'role'} with role 'paid', 'backup', or 'only' (a single key).
    Duplicate values are dropped. A non-string top-level ODDS_API_KEY is skipped here; find_odds_key still
    reports that configuration error for the paid slot.
    """
    paid_val, paid_where = find_odds_key(secrets, environ)
    paid_val = _clean(paid_val) if isinstance(paid_val, str) else ''
    if not paid_val:
        paid_where = None
    extra = find_extra_keys(secrets, environ, primary=paid_val)
    backup = extra.get('backup')
    entries = []
    if paid_val:
        entries.append({'value': paid_val, 'where': paid_where,
                        'name': secret_name(paid_where) or 'ODDS_API_KEY', 'role': 'paid'})
    if backup and isinstance(backup[0], str) and _clean(backup[0]) and _clean(backup[0]) != paid_val:
        entries.append({'value': _clean(backup[0]), 'where': backup[1], 'name': secret_name(backup[1]), 'role': 'backup'})
    if len(entries) == 1:
        entries[0]['role'] = 'only'
    return entries


def missing_key_help(secrets=None, environ=None):
    """Accurate 'no odds key' help: which secret names are recognised (primary / fallback) and which names exist in
    this app's secrets (names only, never values; section names and their key names are listed too)."""
    environ = os.environ if environ is None else environ
    top = _items(secrets) if secrets is not None else []
    present = []
    for k, v in top:
        if isinstance(v, Mapping):
            present.append(f'[{k}] (' + ', '.join(str(sk) for sk, _ in _items(v)) + ')')
        else:
            present.append(str(k))
    env_hits = [n for n in ENV_NAMES + BACKUP_NAMES if isinstance(environ.get(n), str) and environ.get(n).strip()]
    return ('No Odds API key found. Recognised primary names (any capitalisation): ODDS_API_KEY, THE_ODDS_API_KEY. '
            'Recognised fallback names: ' + ', '.join(BACKUP_NAMES[:3]) + ', PAID_ODDS_API_KEY, FREE_ODDS_API_KEY, ... '
            '(a fallback-named key alone is used as the only key). '
            'Secret names present in this app: ' + (', '.join(present) if present else 'none') + '. '
            'Environment variables: ' + (', '.join(env_hits) if env_hits else 'none') + '.')


def extra_caption(extra):
    """Sidebar stamp addition, same style as the primary 'Odds key: found (...)': locations only."""
    x = extra or {}
    parts = []
    if x.get('backup'):
        parts.append(f"Backup Odds API key (fallback): found ({x['backup'][1]}); tried after paid ODDS_API_KEY")
    else:
        parts.append('Backup Odds API key (fallback): not found')
    parts.append(f"SportsGameOdds key: found ({x['sgo'][1]}; game-line books)" if x.get('sgo') else 'SportsGameOdds key: not found')
    if x.get('other'):
        parts.append('Other odds-named secrets (no adapter, not used): ' + ', '.join(x['other']))
    return ' · '.join(parts)


def _read(path):
    try:
        with open(path, encoding='utf-8') as fh:
            return fh.read().strip()
    except OSError:
        return ''


def build_stamp(root=HERE, environ=None):
    """{'commit': 12-char sha or 'unknown', 'source': 'git'|'env'|None, 'branch': name or ''}."""
    environ = os.environ if environ is None else environ
    git = os.path.join(root, '.git')
    if os.path.isfile(git):                           # worktree / submodule: 'gitdir: <path>'
        g = _read(git)
        git = os.path.join(root, g[7:].strip()) if g.startswith('gitdir:') else git
    head = _read(os.path.join(git, 'HEAD'))
    sha, branch = '', ''
    if head.startswith('ref:'):
        ref = head[4:].strip()
        branch = ref.rsplit('/', 1)[-1]
        sha = _read(os.path.join(git, *ref.split('/')))
        if not sha:
            for line in _read(os.path.join(git, 'packed-refs')).splitlines():
                parts = line.split()
                if len(parts) == 2 and parts[1] == ref:
                    sha = parts[0]
    elif len(head) >= 7:
        sha = head
    if sha and all(c in '0123456789abcdef' for c in sha.lower()):
        return {'commit': sha[:12], 'source': 'git', 'branch': branch}
    for name in COMMIT_ENVS:
        v = str(environ.get(name) or '').strip()
        if v:
            return {'commit': v[:12], 'source': 'env', 'branch': ''}
    return {'commit': 'unknown', 'source': None, 'branch': ''}


def sidebar_caption(stamp, key_where, extra=None):
    b = stamp or {}
    build = f"Build {b.get('commit', 'unknown')}" + (f" ({b['branch']})" if b.get('branch') else '') + f' · {CODE_MARK}'
    odds = f'Odds key: found ({key_where})' if key_where else 'Odds key: not found in Streamlit secrets (expected top-level ODDS_API_KEY)'
    return f'{build} · {odds}' + (f' · {extra_caption(extra)}' if extra is not None else '')
