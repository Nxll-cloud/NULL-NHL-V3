"""V6.1 deploy diagnostics: which commit is running, and where (never what) the odds key was found.

* build_stamp(): the checked-out commit read from .git at runtime (no subprocess), else a commit env var, else
  'unknown'. Lets anyone compare the live app with GitHub main.
* V6.8: the odds key is PropLine's PROPLINE_API_KEY (propline_api_v68.find_key: top level, any capitalisation, a
  [propline] section, or the PROPLINE_API_KEY environment variable). Returns (value, where); `where` names the
  location only. Read on every rerun, never at import time. The old The Odds API names are no longer read.
"""
from collections.abc import Mapping
import os

import propline_api_v68 as pl

COMMIT_ENVS = ('GIT_COMMIT', 'COMMIT_SHA', 'GITHUB_SHA', 'SOURCE_COMMIT')
CODE_MARK = 'v6.8 PropLine odds'   # bump with user-visible releases; proves the code version even without .git
HERE = os.path.dirname(os.path.abspath(__file__))


def _items(m):
    try:
        return list(m.items())
    except Exception:   # st.secrets raises when no secrets file exists
        return []


def _clean(v):
    """Bare key text (forgives ` = "abc"`-style pastes); non-strings pass through unchanged."""
    return pl.clean_key(v) if isinstance(v, str) else v


def _norm(k):
    return str(k).strip().upper().replace('-', '_').replace(' ', '_')


def find_odds_key(secrets=None, environ=None):
    """The PropLine key: (value, where). See propline_api_v68.find_key."""
    return pl.find_key(secrets, environ)


SGO_NAMES = ('SGO_API_KEY', 'SPORTSGAMEODDS_API_KEY', 'SPORTS_GAME_ODDS_API_KEY', 'SGO_KEY', 'SPORTSGAMEODDS_KEY')
SECTION_KEYS = ('API_KEY', 'KEY', 'APIKEY')


def find_extra_keys(secrets=None, environ=None, primary=''):
    """Optional second odds credential, by location only (values are returned for use, never shown):
    {'backup': None,                   # V6.8: PropLine uses one key; kept for callers that read the slot
     'sgo': (value, where) | None      # SportsGameOdds key (SGO_API_KEY): merged game-line books
     'other': [names]}                 # other odds-named secrets this app does not read (e.g. retired pre-V6.8 names)"""
    environ = os.environ if environ is None else environ
    top = _items(secrets) if secrets is not None else []
    out = {'backup': None, 'sgo': None, 'other': []}
    for k, v in top:
        if out['sgo'] is None and _norm(k) in SGO_NAMES and isinstance(v, str) and v.strip():
            out['sgo'] = (_clean(v), f'secrets: top-level {k}')
    for k, v in top:
        if out['sgo'] is not None or not isinstance(v, Mapping):
            continue
        n = _norm(k)
        for sk, sv in _items(v):
            sn = _norm(sk)
            if (('SGO' in n or 'SPORTSGAMEODDS' in n.replace('_', '')) and sn in SECTION_KEYS or sn in SGO_NAMES) \
                    and isinstance(sv, str) and sv.strip():
                out['sgo'] = (_clean(sv), f'secrets: [{k}] {sk}')
                break
    for name in SGO_NAMES:
        if out['sgo'] is None and isinstance(environ.get(name), str) and environ[name].strip():
            out['sgo'] = (_clean(environ[name]), f'environment: {name}')
    known = set(pl.KEY_NAMES) | set(SGO_NAMES)
    out['other'] = sorted(k for k, v in top if isinstance(v, str) and _norm(k) not in known
                          and any(t in _norm(k) for t in ('ODDS', 'JAM', 'BOOK', 'ESPN', 'DRAFTKINGS', 'FANDUEL')))
    return out


def secret_name(where):
    """Human secret / location name from a find_* `where` string. Never a key value."""
    return pl.secret_name(where)


def odds_key_entries(secrets=None, environ=None):
    """[{'value', 'where', 'name', 'role': 'propline'}]: the PropLine key, or [] when none is set."""
    return pl.key_entries(secrets, environ)


def missing_key_help(secrets=None, environ=None):
    """Accurate 'no odds key' help: the recognised name and which names exist in this app's secrets (names only)."""
    return pl.missing_key_help(secrets, environ)


def extra_caption(extra):
    """Sidebar stamp addition: locations only."""
    x = extra or {}
    parts = [f"SportsGameOdds key: found ({x['sgo'][1]}; game-line books)" if x.get('sgo') else 'SportsGameOdds key: not found']
    if x.get('other'):
        parts.append('Other odds-named secrets (not used by this app): ' + ', '.join(x['other']))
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
    odds = (f'PropLine key: found ({key_where})' if key_where
            else 'PropLine key: not found in Streamlit secrets (expected top-level PROPLINE_API_KEY)')
    return f'{build} · {odds}' + (f' · {extra_caption(extra)}' if extra is not None else '')
