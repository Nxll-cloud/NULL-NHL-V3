import numbers_player_context as npc
import numbers_v58_ui as numbers


def test_context_only_current_game_and_matching_nhl_player():
    game = {'Away': 'VAN', 'Home': 'CBJ'}
    rows = [
        {'tag': 'HOMETOWN', 'pid': 1, 'team': 'VAN', 'opp': 'CBJ', 'story': 'Near home: born in Test City'},
        {'tag': 'MILESTONE', 'pid': 2, 'team': 'VAN', 'opp': 'CBJ', 'story': '1 goal from 100'},
        {'tag': 'MILESTONE', 'pid': 1, 'team': 'VAN', 'opp': 'BOS', 'story': 'Wrong game'},
        {'tag': 'NEWS', 'pid': 1, 'team': 'VAN', 'opp': 'CBJ', 'story': 'News not shown'},
    ]
    threat = {('VAN', 'CBJ'): {'pid': 1, 'team': 'VAN', 'goalie_name': 'Not Announced',
                               'goalie_status': 'season GS leader (starter not announced)'}}
    built = npc.build([game], rows, threat)
    p = {'team': 'VAN', 'player_id': '1.0', 'player': 'Elias Pettersson'}
    assert npc.for_player(built, game, p) == [
        ('Hometown', 'Near home: born in Test City'),
        ('Top matchup threat', 'Matchup Center’s top threat vs CBJ goaltending')]
    assert npc.for_player(built, game, {**p, 'player_id': 2}) == [('Milestone', '1 goal from 100')]
    assert not npc.for_player(built, game, {**p, 'player_id': None})
    assert not npc.build([game, {**game}], rows, threat)


def test_numbers_row_context_is_compact_escaped_and_does_not_change_pick():
    p = {'tier': 'hot', 'colour': '#ff0', 'threat': 80, 'team': 'VAN', 'player': 'Elias Pettersson'}
    regular = numbers.player_row(p, rank=1)
    note = numbers.player_row(p, rank=1, player_context=[('Milestone', '1 <goal> from 100')])
    assert 'TOP PICK' in note and 'TOP PICK' in regular
    assert '<details class="npr-context"><summary>Milestone</summary>' in note
    assert '1 &lt;goal&gt; from 100' in note and '<goal>' not in note
    assert 'npr-context' not in regular


def test_numbers_reads_completed_shared_storylines_in_same_app_run(monkeypatch, tmp_path):
    import sys
    from datetime import date
    from types import SimpleNamespace
    import storylines_v58 as slx
    from v54_testkit import run_app, slate

    snapshot = slate()
    opp = {g[a]: g[b] for g in snapshot['games'] for a, b in [('Away', 'Home'), ('Home', 'Away')]}
    rows = [slx.row(slx.G_VS, 'MILESTONE', {'pid': int(r['Player ID']), 'team': r['Team'], 'opp': opp[r['Team']]},
                    '1 goal from 100', 'Fixture') for r in snapshot['rankings'] if r['Team'] in opp]
    job = SimpleNamespace(running=False, error=None, _t=SimpleNamespace(join=lambda **kwargs: None),
                          result={'rows': rows, 'built_at': '2026-10-22T14:12:00Z', 'n_players': len(rows),
                                  'feeds_ok': True, 'sources': {}})
    monkeypatch.setitem(sys.modules, '_np_module_mtimes', SimpleNamespace(seen={}, last=0))
    monkeypatch.setattr(slx, 'job_for', lambda *args, **kwargs: job)
    app = run_app(monkeypatch, tmp_path, session={'playbook_v42_date': date(2026, 10, 22)})
    assert not app.exception
    tab = next(t for t in app.tabs if t.label == '🔮 Numbers')
    board = next(x.value for x in tab.get('html') if 'nbgrid ngrid' in x.value)
    assert '<details class="npr-context"><summary>Milestone' in board
    assert '1 goal from 100' in board and 'TOP PICK' in board and 'RUNNER-UP' in board
    storyline = next(t for t in app.tabs if t.label == '📰 Storylines')
    assert any('class="sl-t"' in element.value for element in storyline.markdown)
