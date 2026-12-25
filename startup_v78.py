"""Bounded on-demand tab planning (no provider calls)."""

PRIMARY_TAB_KEY = 'np_primary_tab'
TAB_NAMES = {
    '🏠 Home': 'home', '🎯 Matchup Center': 'matchup', '⚡ Odds': 'odds',
    '📊 Research': 'research', '🔮 Numbers': 'numbers', '📈 Track Record': 'track',
    '🧪 EdgeLab': 'edgelab', '⏱ Live Next Goal': 'nextgoal', '🚩 Edge Flags': 'edgeflags',
    '📰 Storylines': 'storylines', '🧠 Prediction Models': 'predmodels',
    '📋 Slate Intelligence': 'slate_intelligence', '🥅 Zero Goal Skaters': 'zero_goal_skaters',
    '🔬 Scouting Reports': 'scouting',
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

