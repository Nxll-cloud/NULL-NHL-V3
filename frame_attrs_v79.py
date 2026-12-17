"""V7.9 load time: cheap DataFrame.attrs for the shared odds frames.

pandas deep-copies ``DataFrame.attrs`` on EVERY derived frame (each filter, copy, groupby group, ``.loc`` row).
The PropLine quote frame carries ``attrs['ev_no_prices']`` (~2,000 tuple-keyed prices) and ``attrs['feed_status']``,
so the shared price comparison alone spent ~15 s per rerun deep-copying them (measured live: 14.9 s -> 0.23 s).

``SharedAttr`` is a plain ``dict`` (same keys, values, ``.get`` and equality) whose copy/deepcopy return itself, so
pandas propagates it in O(1). Nothing in the app mutates these attrs after the fetch; readers copy them
(``dict(frame.attrs.get('feed_status') or {})``). Pickles as a normal dict subclass (st.cache_data safe).
"""


class SharedAttr(dict):
    __slots__ = ()

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self

    def __reduce__(self):
        return (SharedAttr, (dict(self),))


def share(value):
    """dict -> SharedAttr (same content); anything else unchanged."""
    return value if isinstance(value, SharedAttr) or not isinstance(value, dict) else SharedAttr(value)


def share_attrs(frame):
    """Wrap every dict value of ``frame.attrs`` in place; returns the frame. Never raises."""
    try:
        attrs = getattr(frame, 'attrs', None)
        if attrs:
            for k, v in list(attrs.items()):
                attrs[k] = share(v)
    except Exception:
        pass
    return frame
