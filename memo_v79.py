"""V7.9 load time: small, bounded content-keyed memos for pure functions of the shared odds frames.

Streamlit re-runs the whole script on every click, tab switch and fragment rerun, and the odds feed hands back a
fresh copy of the SAME quotes each time (odds_feed_cache_v60, 30-min cache). Pure transforms of those quotes
(price comparison, slate mapping) were recomputed from scratch on every rerun. These helpers key a result on the
frame's CONTENT (index, columns, dtypes and every value; ~4 ms for 6,000 rows) and return copies, so callers get
exactly what a fresh call returns and can still mutate their copy. Anything that cannot be hashed falls back to
the original uncached call. Each memo keeps at most a few entries (memory stays bounded).
"""
import copy
import hashlib
import threading
from collections import OrderedDict

import pandas as pd


def frame_digest(frame):
    """Content digest of a DataFrame (values, index, columns, dtypes; not attrs), or None when unhashable."""
    try:
        if not isinstance(frame, pd.DataFrame):
            return None
        h = hashlib.blake2b(digest_size=16)
        h.update(repr((tuple(map(str, frame.columns)), tuple(map(str, frame.dtypes)), frame.shape)).encode())
        if len(frame):
            h.update(pd.util.hash_pandas_object(frame, index=True).values.tobytes())
        return h.hexdigest()
    except Exception:
        return None


def value_digest(value):
    """Digest of a plain value (dict/list/tuple/str/number nesting) via a deterministic repr, or None."""
    try:
        return hashlib.blake2b(_canon(value).encode(), digest_size=16).hexdigest()
    except Exception:
        return None


def _canon(v):
    if isinstance(v, dict):
        return '{' + ','.join(sorted(f'{_canon(k)}:{_canon(x)}' for k, x in v.items())) + '}'
    if isinstance(v, (list, tuple)):
        return ('[' if isinstance(v, list) else '(') + ','.join(_canon(x) for x in v) + ']'
    if isinstance(v, (set, frozenset)):
        return '{' + ','.join(sorted(_canon(x) for x in v)) + '}'
    if v is None or isinstance(v, (str, int, float, bool)):
        return f'{type(v).__name__}:{v!r}'
    raise TypeError(type(v))


class Memo:
    """Thread-safe LRU of at most ``size`` results; ``get(key, compute, clone)``."""

    def __init__(self, size=4):
        self.size, self.data, self.lock = size, OrderedDict(), threading.Lock()
        self.hits = self.misses = 0

    def get(self, key, compute, clone=copy.deepcopy):
        if key is None or any(k is None for k in (key if isinstance(key, tuple) else (key,))):
            return compute()
        with self.lock:
            if key in self.data:
                self.data.move_to_end(key)
                self.hits += 1
                return clone(self.data[key])
        value = compute()
        with self.lock:
            self.misses += 1
            self.data[key] = value
            self.data.move_to_end(key)
            while len(self.data) > self.size:
                self.data.popitem(last=False)
        return clone(value)

    def clear(self):
        with self.lock:
            self.data.clear()


def clone_frames(value):
    """(DataFrame, DataFrame) -> deep copies (attrs included, like a fresh result)."""
    return tuple(x.copy(deep=True) if isinstance(x, pd.DataFrame) else copy.deepcopy(x) for x in value)
