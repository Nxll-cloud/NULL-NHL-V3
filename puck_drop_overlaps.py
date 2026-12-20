"""Per-game symbolic overlaps. Never a scoring probability."""
from datetime import date, datetime
from zoneinfo import ZoneInfo
from html import escape
import re

def chain(n):
    out=[int(n)]
    while out[-1]>9:
        out.append(sum(map(int,str(out[-1]))))
    return out

def clock(day,start):
    try:
        d=date.fromisoformat(str(day))
        t=datetime.fromisoformat(str(start).replace('Z','+00:00'))
        if t.tzinfo is None:
            return None, []
        t=t.astimezone(ZoneInfo('America/New_York'))
        return t,chain(sum(map(int,d.strftime('%Y%m%d')+t.strftime('%H%M'))))
    except (ValueError,TypeError):
        return None,[]

def path(ns):
    return '→'.join(map(str,ns))

MAX_EFFORT=120   # V8.6: most meters (= NHL game-log fetches) per render; later cards simply omit the meter

def render(st,day,targets,story,board,ui,results,recent=None):
    """recent=None keeps the section byte-identical. recent may be a {'games','season'} dict or a callable(ids)->that dict
    (V8.6 Effort Meter on each card; display only, never changes which players match, their lines, order or counts)."""
    st.subheader('Puck-drop overlaps')
    st.caption('GEM · name gematria | LP · Life Path | # · jersey | H · birthplace within 300 km | MS · milestone | N1/N2 · Numbers top pick/runner-up; D/A/T/J · day/arena/team/jersey.')
    st.caption('Clock = digit sum of slate YYYYMMDD + scheduled ET HHMM (24-hour), retaining every reduction step. Symbolic coincidences, not predictions.')
    if not targets:
        st.info('No slate players available.')
        return
    facts={}
    for r in story.get('rows') or []:
        if r.get('tag') in ('MILESTONE','HOMETOWN'):
            key=(str(r.get('pid')).removesuffix('.0'),r.get('team'),r.get('opp'))
            facts.setdefault(key,[]).append(r)
    if not story.get('rows'):
        st.caption('Storyline facts unavailable or still loading; hometown and milestone badges may be missing.')
    boards=board.slate_boards(targets)
    ranks=ui.pick_ranks(ui.top_picks_per_team([b['all_players'] for b in boards],ui.model_p_from_results(results)))
    games=['All games']+[b['game']['away']+' @ '+b['game']['home'] for b in boards]
    selected=st.selectbox('Puck-drop matchup',games,key='pdo_game')
    only=st.checkbox('Multiple matching categories only',key='pdo_multi')
    h=['<style>.pdo{background:#142135;color:#f1f5ff;border-radius:12px;padding:10px;margin:10px 0;font-family:inherit}.pdo-head{background:#204354;color:#8ce5d5;border-radius:8px;padding:9px;font-weight:800;display:flex;flex-wrap:wrap;justify-content:space-between;gap:5px}.pdo-sub{color:#c4d1e2;font-size:.85rem;padding:8px 0}.pdo-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}.pdo-card{background:#1c3045;border-radius:8px;padding:8px;overflow-wrap:anywhere;min-width:0}.pdo-card.gem{background:#302842}.pdo-name{font-weight:800;display:flex;justify-content:space-between;gap:5px;flex-wrap:wrap}.pdo-team{font-size:.8rem;color:#c4d1e2}.pdo-line{font-size:.85rem;line-height:1.35;margin-top:3px}.pdo-GEM{color:#d8baf8}.pdo-LP,.pdo-J{color:#9ed4ff}.pdo-MS{color:#ffd47c}.pdo-H{color:#ffb79e}.pdo-N{color:#c4d1e2}</style>']
    budget=MAX_EFFORT
    for b in boards:
        g=b['game']; label=g['away']+' @ '+g['home']
        if selected!='All games' and label!=selected: continue
        t,c=clock(day,g.get('start'))
        nums=set(c)
        if not nums:
            h.append('<div class="pdo">'+escape(label)+' · scheduled time unavailable</div>');continue
        av=g.get('arena_values') or {}
        arena=[]
        for k,lab in [('ordinal','ENG'),('reverse','REV')]:
            if av.get(k): arena.append((lab,chain(av[k])))
        ah=any(nums.intersection(v) for _,v in arena)
        h.append('<div class="pdo"><div class="pdo-head"><span>'+escape(label)+'</span><span>'+escape(t.strftime('%I:%M %p ET').lstrip('0')+' · '+path(c))+'</span></div><div class="pdo-sub">'+escape(str(g.get('arena') or 'Arena unavailable')+' · '+' · '.join(k+' '+path(v) for k,v in arena)+' · '+('ARENA-CLOCK MATCH' if ah else 'NO ARENA-CLOCK MATCH' if arena else 'ARENA DATA UNAVAILABLE'))+'</div><div class="pdo-grid">')
        cards=[]
        for p in b['all_players']:
            lines=[]
            for k,lab in [('ordinal','ENG'),('reverse','REV')]:
                val=p['values'].get(k)
                if val and nums.intersection(chain(val)):lines.append(('GEM','GEM · '+lab+' '+path(chain(val))))
            lp=list(p.get('life_path') or [])
            if lp and nums.intersection(lp):lines.append(('LP','LP '+ '/'.join(map(str,lp))))
            j=p.get('jersey')
            if j is not None and j in nums:lines.append(('J','#'+str(j)+' EXACT'))
            opp=g['home'] if p['team']==g['away'] else g['away']
            for f in facts.get((str(p.get('player_id')),p['team'],opp),[]):
                s=str(f.get('story') or ''); detail=str(f.get('detail') or '')
                if f['tag']=='HOMETOWN':lines.append(('H','H · '+s+' · '+detail))
                else:
                    m=re.fullmatch(r'(\d+) (.+) from (\d+)',s)
                    if m:
                        gap,kind,target=int(m[1]),m[2],int(m[3])
                        hit=[lab for val,lab in [(target,'TARGET'),(gap,'GAP')] if nums.intersection(chain(val))]
                        if hit:lines.append(('MS',f'MS · {target} {kind} · {gap} away · '+ ' + '.join(hit)))
            categories={k for k,_ in lines}
            if not categories.intersection({'GEM','LP','J','MS'}):continue
            if only and len(categories)<2:continue
            marks=[]
            rank=ranks.get(ui._pkey(p))
            if rank:marks.append('N'+str(rank))
            marks.extend(k for k,field in [('D','day'),('A','arena_matches'),('T','team_matches'),('J','jersey_hit')] if p.get(field))
            if marks:lines.append(('N','NUMBERS · '+' · '.join(marks)))
            body=''.join('<div class="pdo-line pdo-'+k+'">'+escape(s)+'</div>' for k,s in lines)
            card='<div class="pdo-card'+(' gem' if 'GEM' in categories else '')+'"><div class="pdo-name"><span>'+escape(p['player'])+'</span><span class="pdo-team">'+escape(p['team'])+'</span></div>'+body+'</div>'
            cards.append((len(categories),p['player'],card,p.get('player_id')))
        cards=sorted(cards,key=lambda x:(-x[0],x[1]))
        if recent is not None and cards:
            shown=cards[:max(0,budget)]; budget-=len(shown)
            try:
                import recent_sog as _rs
                data=recent([_rs.pid_key(x[3]) for x in shown if _rs.pid_key(x[3])]) if callable(recent) else recent
                if not isinstance(data,dict):data={}
                cards=[(x[0],x[1],x[2][:-6]+_rs.pdo_meter_html(x[3],data)+'</div>' if i<len(shown) else x[2],x[3]) for i,x in enumerate(cards)]
            except Exception:
                pass   # display only: a failure leaves the cards exactly as before
        h.extend(x[2] for x in cards)
        if not cards:h.append('<div class="pdo-sub">No matches with available data.</div>')
        h.append('</div></div>')
    st.markdown(''.join(h),unsafe_allow_html=True)
    st.caption('Saved slate, not confirmed lineups. Milestones use available Storylines career goals/points; other milestone types are not supplied by that feed.')
