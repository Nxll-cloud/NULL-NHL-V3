from html.parser import HTMLParser

import pandas as pd

import matchup_display as display
from v54_testkit import run_app


class Cards(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.summary = []
        self.cards = []
        self.reading_summary = False
        self.feed(markup)

    def handle_starttag(self, tag, attrs):
        if tag == 'details' and 'mc-goalie' in dict(attrs).get('class', '').split():
            self.cards.append(dict(attrs))
        if tag == 'summary':
            self.reading_summary = True

    def handle_endtag(self, tag):
        if tag == 'summary':
            self.reading_summary = False

    def handle_data(self, data):
        if self.reading_summary:
            self.summary.append(data)


def test_goals_allowed_summary_is_team_total_and_details_are_closed():
    summary = {'Team': 'VAN', 'GA': 133, 'Goalies': 2, 'GAA': 4.19, 'Tone': 'opportunity'}
    rows = [{'Goalie': 'Actual Club Goalie', 'GA': 20, 'GP': 12, 'GS': 11, 'GAA': 2.20, 'SV%': .910}]
    rendered = display.goalie_card(summary, rows, '<span>Actual Opposing Shooter</span>')
    cards = Cards(rendered)
    assert len(cards.cards) == 1 and 'open' not in cards.cards[0]
    summary_text = ' '.join(cards.summary)
    for x in ('Vancouver Canucks', 'Leaky Opportunity', '133 GA', '4.19 GAA'):
        assert x in summary_text
    for x in ('Actual Club Goalie', 'Actual Opposing Shooter'):
        assert x not in summary_text and x in rendered


def test_player_badges_use_source_identity_not_name_and_never_guess():
    records = pd.DataFrame([
        {'Team': 'VAN', 'Player ID': 8480011, 'Position': 'C', 'Jersey': 40, 'Player': 'Elias Pettersson'},
        {'Team': 'VAN', 'Player ID': 8480012, 'Position': 'D', 'Jersey': 25, 'Player': 'Elias Pettersson'},
    ])
    metadata = display.player_metadata(records)
    first = display.player_label({'player': 'Elias Pettersson', 'player_id': 8480011}, 'VAN', metadata)
    second = display.player_label({'player': 'Elias Pettersson', 'player_id': 8480012}, 'VAN', metadata)
    unknown = display.player_label({'player': 'Elias Pettersson'}, 'VAN', metadata)
    assert '#40' in first and 'title="Center"' in first and '#25' not in first
    assert '#25' in second and 'title="Defenseman"' in second and '#40' not in second
    assert 'mc-player-meta' not in unknown


def test_real_app_matchup_game_uses_collapsed_cards_and_full_player_name(monkeypatch, tmp_path):
    at = run_app(monkeypatch, tmp_path, session={'v54_mc_game': '2026020154'})
    assert not at.exception
    blocks = [x.value for x in at.tabs[1].markdown]
    page = ' '.join(blocks)
    cards = [card for block in blocks if block.startswith('<div class="gtgrid np-gk-grid') for card in Cards(block).cards]
    assert len(cards) == 2 and all('open' not in c for c in cards)
    assert 'Confirmed starter' in page and 'Michael DiPietro' in page
    assert 'mc-target-grid' in page and 'David Pastrnak' in page and 'mc-position' in page
