"""Snapshot-first startup and bounded on-demand tab planning (no provider calls)."""
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

PRIMARY_TAB_KEY = 'np_primary_tab'
TAB_NAMES = {
    '🏠 Home': 'home', '🎯 Matchup Center': 'matchup', '⚡ Odds': 'odds',
    '📊 Research': 'research', '🔮 Numbers': 'numbers', '📈 Track Record': 'track',
    '🧪 EdgeLab': 'edgelab', '⏱ Live Next Goal': 'nextgoal', '🚩 Edge Flags': 'edgeflags',
    '📰 Storylines': 'storylines', '🧠 Prediction Models': 'predmodels',
    '📋 Slate Intelligence': 'slate_intelligence', '🥅 Zero Goal Skaters': 'zero_goal_skaters',
}

# Home supplies shared ranking/track context and records the same locked cards as before.
# Other tabs run only on selection or when a selected tab requires their real inputs.
# Prediction Models uses Odds, Numbers and Storylines; Slate/Zero use SGO odds from Odds,
# and Zero's PP badges use Matchup. Numbers' team names are supplied by the shared map.
DEPENDENCIES = {
    'home': {'storylines'}, 'numbers': {'storylines'},
    'predmodels': {'odds', 'numbers', 'storylines'},
    'slate_intelligence': {'odds'}, 'zero_goal_skaters': {'odds', 'matchup'},
}


def eager_mode(value):
    return str(value or '').strip().lower() in {'1', 'true', 'yes', 'on'}


def tab_plan(labels, open_flags, *, eager=False):
    """Return selected tab and dependency closure; fallback to old eager behavior."""
    labels = list(labels)
    all_names = {TAB_NAMES[label] for label in labels}
    selected = [TAB_NAMES[label] for label, opened in zip(labels, open_flags) if opened is True]
    if eager or len(selected) != 1:
        return (selected[0] if len(selected) == 1 else 'home'), all_names
    active = selected[0]
    needed = {'home', active}
    # Home's storyline enrichment is needed when Home is visible, not for unrelated tabs.
    pending = [active]
    while pending:
        name = pending.pop()
        for dep in DEPENDENCIES.get(name, ()):
            if dep in all_names and dep not in needed:
                needed.add(dep)
                pending.append(dep)
    return active, needed


def needs_firstgoal(plan):
    return bool({'odds', 'research', 'predmodels'} & set(plan))


def _time(value):
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if dt.tzinfo is None:
            return 'Time unavailable'
        return dt.astimezone(ZoneInfo('America/New_York')).strftime('%I:%M %p ET').lstrip('0')
    except (TypeError, ValueError, OverflowError):
        return 'Time unavailable'


def snapshot_html(snapshot, day):
    """Immediate saved schedule, not live odds, injuries, or model picks."""
    if not isinstance(snapshot, dict) or snapshot.get('day') != day:
        return ('<div style="padding:14px 0"><strong>Loading the selected slate…</strong>'
                '<p>No saved slate is available for this date. The live refresh is continuing.</p></div>')
    games = [g for g in (snapshot.get('games') or []) if isinstance(g, dict) and g.get('Away') and g.get('Home')][:32]
    updated = snapshot.get('updated_at')
    rows = ''.join(f'<div style="border:1px solid #64748b55;border-radius:10px;padding:10px 12px;display:flex;justify-content:space-between;gap:8px;align-items:center">'
                   f'<strong>{escape(str(g["Away"]))} @ {escape(str(g["Home"]))}</strong>'
                   f'<small>{escape(_time(g.get("Start (UTC)")))}</small></div>' for g in games)
    if not rows:
        rows = '<p>No games in the saved slate.</p>'
    return (f'<section style="padding:12px 0"><h3 style="margin:0 0 6px">Saved slate · {escape(day)}</h3>'
            f'<p style="margin:0 0 12px;opacity:.85">Snapshot: {escape(str(updated or "timestamp unavailable"))}. '
            'Live odds, goalies and injury information are refreshing. This schedule is not a current lineup or betting recommendation.</p>'
            '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:8px">'
            f'{rows}</div></section>')
