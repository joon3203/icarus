"""The ICARUS screen: one HTML page, styled like a brokerage app. Static when opened as a file; when served by the
menu bar app (appserver.py) a small script adds the run button and live status. Every value from the web
(news text, links, names) is escaped."""
from html import escape as e
from datetime import datetime
import json
APPS={'US':'미국','KR':'한국','ALL':'통합'}
FLAG={'US':'🇺🇸','KR':'🇰🇷','ALL':'🌐'}
CANDS={'gbm_US':'트리 · 미국 학습','gbm_KR':'트리 · 한국 학습','gbm_ALL':'트리 · 통합 학습','gbm_US+SEC':'트리 · 미국+SEC 공시',
       'chronos':'Chronos-Bolt (오픈소스)','adaptive':'상황별 공식','momentum':'모멘텀 (기준선)','reversal':'단기 반전 (기준선)','random':'무작위 (기준선)'}


def pct(x,d=2,sign=True): return '—' if x is None else (f'{x:+.{d}f}%' if sign else f'{x:.{d}f}%')
def tone(x): return '' if x is None else 'up' if x>0 else 'down' if x<0 else ''
def verdict(r):
    t=r and r.get('test')
    if not t: return ('대기','muted','시험 구간 결과 없음')
    lo,hi=t['excess_ci']
    if lo>0: return ('우위 신호','up','시험 구간 95% 범위가 0보다 위')
    if hi<0: return ('열위','down','시험 구간 95% 범위가 0보다 아래')
    return ('판단 불가','muted','시험 구간 95% 범위가 0을 포함')
def link(u,label='출처'):
    return f'<a href="{e(u)}" target="_blank" rel="noopener noreferrer">{e(label)}</a>' if str(u).startswith('https://') else ''
def price(x,market):
    if x is None: return '—'
    return f'${x:,.2f}' if market=='US' else f'{x:,.0f}원'
def title(p):
    """Korean names read better than tickers; US names are long, so the ticker leads there."""
    name=str(p.get('name') or '')
    return (e(p['symbol']),e(name[:28])) if p.get('market')=='US' or not name else (e(name[:14]),e(p['symbol']))


def stock(p,n=None,extra=''):
    """One tappable row: name on the left, odds on the right, details folded."""
    o=p.get('odds') or {};v=p.get('ai') or {};st=v.get('stance')
    big,small=title(p)
    gate=p.get('gate');chip=f'<span class="chip {"buy" if gate=="buy" else "watch"}">{e(p.get("gate_label") or "")}</span>' if gate else ''
    ai='' if st is None else f'<span class="chip ai {tone(st)}">AI {st:+d}</span>'
    links=' '.join(link(u) for u in (v.get('links') or [])[:3])
    fl=' '.join(link(f.get('url',''),f"{f.get('form','')} {str(f.get('date',''))[5:]}") for f in (p.get('filings') or [])[-3:])
    reason=str(v.get('reason') or '')
    win=o.get('win')
    detail=f'''<div class="det">
<div class="kv"><span>모의 매수</span><b>{e(p.get("buy_on","—"))} 시가</b></div>
<div class="kv"><span>모의 매도</span><b>{e(p.get("sell_on","—"))} 시가</b></div>
<div class="kv"><span>오늘 순위</span><b>{o.get("rank","—")} / {o.get("of","—")} · 상위 {o.get("top","—")}%</b></div>
<div class="kv"><span>같은 순위대 과거 결과</span><b>시장 이김 {pct(win,1,False)} · 평균 초과 {pct(o.get("excess"))}</b></div>
<div class="kv"><span>마지막 종가</span><b>{price(p.get("close"),p.get("market"))}</b></div>
{f'<p class="why">{e(reason[:240])}</p>' if reason else ''}{f'<p class="links">{links} {fl}</p>' if (links or fl) else ''}
<p class="fine">{e(p.get("timing",""))}</p></div>'''
    return f'''<details class="row"><summary>
<span class="rk">{n if n is not None else ''}</span>
<span class="nm"><b>{big}</b><small>{FLAG.get(p.get("market"),"")} {small}</small></span>
<span class="rt"><b class="{tone((win or 50)-50)}">{pct(win,0,False)}</b><small>{chip}{ai}{extra}</small></span>
</summary>{detail}</details>'''


def hero(today,ledger):
    c=(today or {}).get('call')
    if not c:
        return '<section class="hero"><p class="eyebrow">오늘의 결론</p><h1>분석이 끝나면 여기에 결론이 나와요</h1></section>'
    pick=c.get('pick')
    big=''
    if pick:
        o=pick.get('odds') or {};t,s=title(pick)
        big=f'''<div class="best"><div><p class="eyebrow">가장 나은 종목</p><p class="bn">{t}</p><p class="bs">{FLAG.get(pick.get("market"),"")} {s} · {e(pick.get("buy_on",""))} 매수 → {e(pick.get("sell_on",""))} 매도</p></div>
<div class="bw"><b>{pct(o.get("win"),0,False)}</b><small>같은 순위대 시장 이긴 비율</small></div></div>'''
    looks=today.get('looks') or {}
    tiles=''
    for a in ('US','KR','ALL'):
        v=looks.get(a)
        if a not in looks: continue
        on=' on' if c.get('where')==a else ''
        if not v:
            tiles+=f'<div class="tile{on}"><span>{FLAG[a]} {APPS[a]}</span><b class="muted">기록 없음</b></div>';continue
        tiles+=f'''<div class="tile{on}"><span>{FLAG[a]} {APPS[a]}</span><b class="{tone(v["month"])}">{pct(v["month"],1)}<i>/월</i></b>
<small>수익 확률 {v["win"]:.0f}% · {e(v["basis"])} {v["n"]}회{f" (실전 {v['live']})" if v.get("live") else ""}</small></div>'''
    mix=today.get('mix') or {}
    mixs=' · '.join(f'{APPS[k]} {v}종목' for k,v in sorted(mix.items(),key=lambda x:-x[1]))
    return f'''<section class="hero {e(c["code"])}"><p class="eyebrow">오늘의 결론</p><h1>{e(c["title"])}</h1><p class="sub">{e(c["why"])}</p>
{big}<div class="tiles">{tiles}</div>{f'<p class="fine">통합 순위 상위 구성 · {e(mixs)}</p>' if mixs else ''}</section>'''


def picks_tab(apps,latest):
    seg=body=''
    for i,a in enumerate(apps):
        x=latest.get(a)
        if not x: continue
        seg+=f'<input type="radio" name="p" id="p{a}"{" checked" if not seg else ""}><label for="p{a}">{FLAG[a]} {APPS[a]}</label>'
        rows=''.join(stock(p,n) for n,p in enumerate(x['picks'],1))
        out=[q for q in x.get('quant',[]) if not any(p['symbol']==q['symbol'] and p['market']==q['market'] for p in x['picks'])]
        veto=f'<p class="fine">정량 순위엔 있었지만 AI 판단으로 빠짐 · {e(", ".join(q["market"]+" "+q["symbol"] for q in out))}</p>' if out else ''
        body+=f'''<div class="pane q{a}"><p class="fine">{e(x.get("state",""))} → {e(CANDS.get(x.get("active",""),x.get("active","")))} · {x["H"]}일 보유 · 기준 {e(x["key"] or "")} 종가</p>
<div class="list">{rows}</div>{veto}</div>'''
    css=''.join(f'#p{a}:checked~.pane.q{a}{{display:block}}#p{a}:checked+label{{background:var(--card);color:var(--ink);box-shadow:0 1px 3px #0002}}' for a in apps)
    return f'<div class="seg">{seg}{body}</div><style>{css}</style>' if seg else '<p class="empty">아직 추천 결과가 없어요</p>'


def dist(d,label):
    if not d: return ''
    lo,hi=min(d['p10'],-15),max(d['p90'],15);span=hi-lo
    x=lambda v:(v-lo)/span*100
    return f'''<div class="dist"><span class="dl">{e(label)}</span><div class="bar"><i class="zero" style="left:{x(0):.1f}%"></i>
<i class="rng" style="left:{x(d["p10"]):.1f}%;width:{x(d["p90"])-x(d["p10"]):.1f}%"></i><i class="mid" style="left:{x(d["p50"]):.1f}%"></i></div>
<span class="dv">{pct(d["p10"],0)} ~ {pct(d["p90"],0)}</span></div>'''


def risk_tab(latest):
    seg=body=''
    for a in ('US','KR'):
        x=latest.get(a);rk=(x or {}).get('risky')
        if not rk: continue
        seg+=f'<input type="radio" name="r" id="r{a}"{" checked" if not seg else ""}><label for="r{a}">{FLAG[a]} {APPS[a]}</label>'
        h,al=rk.get('hot'),rk.get('all')
        card=''
        if h:
            card=f'''<div class="card"><p class="eyebrow">변동성 상위 20% 종목의 과거 {rk["H"]}일 결과 (시험 구간 · 비용 차감)</p>
<div class="nums"><div><span>수익 확률</span><b>{h["win"]:.0f}%</b><small>전체 {al["win"]:.0f}%</small></div>
<div><span>+10% 이상</span><b class="up">{h["big"]:.0f}%</b><small>전체 {al["big"]:.0f}%</small></div>
<div><span>−10% 이하</span><b class="down">{h["crash"]:.0f}%</b><small>전체 {al["crash"]:.0f}%</small></div></div>
{dist(h,"고위험")}{dist(al,"전체")}<p class="fine">막대는 아래 10% ~ 위 10% 범위, 가운데 선은 중앙값. 이 종목들에 대한 약속이 아니라 비슷한 종목들의 과거 분포예요.</p></div>''' if al else ''
        rows=''
        for n,p in enumerate(rk['picks'],1):
            p=dict(p,market=a)
            extra=f'<span class="chip warn">변동 {p["vol"]:.0f}%</span>' if p.get('vol') is not None else ''
            rows+=stock(p,n,extra).replace('<p class="fine"></p>',f'<p class="fine">최근 20일 {pct(p.get("r20"),1)} · 연환산 변동성 {pct(p.get("vol"),0,False)}</p>')
        body+=f'<div class="pane z{a}">{card}<div class="list">{rows}</div></div>'
    css=''.join(f'#r{a}:checked~.pane.z{a}{{display:block}}#r{a}:checked+label{{background:var(--card);color:var(--ink);box-shadow:0 1px 3px #0002}}' for a in ('US','KR'))
    if not seg: return '<p class="empty">다음 분석부터 고위험 후보가 나와요</p>'
    return f'''<p class="banner">크게 벌 수도, 크게 잃을 수도 있는 종목이에요. 모델 상위 1/3 중 가장 많이 출렁이는 종목을 골랐어요. 넣는다면 잃어도 되는 금액만.</p>
<div class="seg">{seg}{body}</div><style>{css}</style>'''


def mine_tab(latest):
    seen={};
    for a in ('US','KR','ALL'):
        for h in (latest.get(a) or {}).get('holdings') or []:
            k=(h['market'],h['symbol'])
            if k not in seen or a==h['market']: seen[k]=h
    if not seen: return '<p class="empty">계좌를 연결하면 보유 종목의 매수·매도 신호가 나와요 · 설정 → 보유 계좌 연결</p>'
    rows=''
    code={'buy':'buy','sell':'sell'}
    for h in seen.values():
        o=h.get('odds') or {};big,small=title(h)
        rows+=f'''<details class="row"><summary><span class="rk"></span><span class="nm"><b>{big}</b><small>{FLAG.get(h["market"],"")} {small} · {h.get("qty",0):g}주</small></span>
<span class="rt"><b class="{tone(h.get("ret"))}">{pct(h.get("ret"))}</b><small><span class="chip {code.get(h.get("code"),"watch")}">{e(h.get("label",""))}</span></small></span></summary>
<div class="det"><div class="kv"><span>오늘 순위</span><b>{o.get("rank","—")} / {o.get("of","—")}</b></div><div class="kv"><span>같은 순위대 과거</span><b>시장 이김 {pct(o.get("win"),1,False)}</b></div>
<p class="fine">{e(h.get("when",""))}</p></div></details>'''
    return f'<div class="list">{rows}</div><p class="fine">규칙(미리 정함): 순위 상위 20% 유지·추가 매수 후보 · 20~50% 유지 · 50~80% 매도 검토 · 하위 20% 매도 후보</p>'


def loop_tab(cfg,today,apps):
    loop=(today or {}).get('loop') or {}
    cards=''
    for a in apps:
        s=loop.get(a);p=cfg['apps'].get(a)
        if not s or not p: continue
        tag,cls,why=verdict(p)
        prog=min(100,round(100*s['new_days']/max(1,s['new_days']+s['left'])))
        cards+=f'''<div class="card"><div class="ch"><b>{FLAG[a]} {APPS[a]} · {s["gen"]}세대</b><span class="chip {cls}">{tag}</span></div>
<p class="fine">{e(CANDS.get(s["cand"],s["cand"]))} · {s["H"]}일 보유 · {s["k"]}종목 · {e(str(s["frozen"]))} 고정</p>
<div class="nums"><div><span>시험 구간</span><b class="{tone(s["test_excess"])}">{pct(s["test_excess"])}</b><small>시장 이김 {pct(s.get("test_beat"),0,False)}</small></div>
<div><span>실전 {s["live"]}회</span><b class="{tone(s["live_excess"])}">{pct(s["live_excess"])}</b><small>시장 이김 {pct(s["live_beat"],0,False)} · 대기 {s["pending"]}</small></div>
<div><span>다음 재선택</span><b>{s["left"]}일</b><small>새 데이터 {s["new_days"]}일</small></div></div>
<div class="prog"><i style="width:{prog}%"></i></div>
<p class="fine">{e(why)} · 실전 {s["live_min"]}회 이상에서 시장을 40% 미만으로 이기고 평균 손해면 즉시 교체</p></div>'''
    hist=''.join(f'<tr><td>{FLAG.get(h["app"],"")} {h["gen"]}세대</td><td>{e(CANDS.get(h["cand"],h["cand"]))}</td><td>{e(str(h.get("frozen")))}</td><td>{h["live"]}회 · {pct(h.get("live_excess"))}</td><td>{e(h["reason"])}</td></tr>'
                 for h in reversed((today or {}).get('history') or []))
    rows=''
    for c,label in CANDS.items():
        cells=''
        for a in apps:
            rs=[r for r in cfg['apps'][a]['rows'] if r['cand']==c]
            if not rs: cells+='<td class="muted">—</td>';continue
            b=max(rs,key=lambda r:r['select']['excess']);t=b.get('test') or {}
            cells+=f'<td class="{"chosen" if c==cfg["apps"][a]["cand"] else ""}"><b class="{tone(t.get("excess"))}">{pct(t.get("excess"))}</b><small>선택 {pct(b["select"]["excess"])} · {b["H"]}일/{b["k"]}</small></td>'
        rows+=f'<tr><th>{e(label)}</th>{cells}</tr>'
    return f'''<div class="card loop"><p class="eyebrow">재귀 검증 루프</p>
<ol class="steps"><li>고정된 전략으로 예측</li><li>보유 기간이 끝나면 실제 결과 채점</li><li>시험 구간 + 실전 기록으로 승률 갱신</li><li>미리 정한 규칙에 걸리면 최신 데이터로 재선택 → 다음 세대</li></ol>
<p class="fine">규칙은 오늘 후보를 보기 전에 정해져 있고, 새 세대는 자기가 못 본 날로만 평가돼요. 그래서 숫자를 좋게 보이려고 고칠 수 없어요.</p></div>
{cards}
{f'<details class="card"><summary>지난 세대 {len((today or {}).get("history") or [])}개</summary><table><tr><th>세대</th><th>전략</th><th>고정</th><th>실전</th><th>교체 이유</th></tr>{hist}</table></details>' if hist else ''}
<details class="card"><summary>연구 상세 · 학습 범위 × 적용 시장</summary><table class="mx"><tr><th></th>{"".join(f"<th>{APPS[a]}</th>" for a in apps)}</tr>{rows}</table>
<p class="fine">시험 구간의 기간당 시장 대비 초과수익(비용 차감). 파란 칸이 고정된 전략.</p></details>'''


CSS='''
:root{--bg:#f2f4f6;--card:#fff;--ink:#191f28;--sub:#6b7684;--line:#e5e8eb;--blue:#3182f6;--up:#f04452;--down:#3182f6;--soft:#f9fafb}
@media(prefers-color-scheme:dark){:root{--bg:#101013;--card:#1b1b20;--ink:#ececf0;--sub:#9a9aa5;--line:#2c2c34;--blue:#4b93ff;--up:#ff5b67;--down:#4b93ff;--soft:#232329}}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Pretendard",system-ui,sans-serif;font-variant-numeric:tabular-nums;letter-spacing:-.2px}
main{max-width:720px;margin:0 auto;padding:0 16px 80px}
.bar0{position:sticky;top:0;z-index:5;background:color-mix(in srgb,var(--bg) 88%,transparent);backdrop-filter:blur(14px);display:flex;align-items:center;gap:10px;padding:14px 2px 10px}
.logo{font-weight:800;font-size:20px;letter-spacing:-.6px}.logo i{font-style:normal;color:var(--blue)}
.when{color:var(--sub);font-size:12.5px;flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.live{display:none;align-items:center;gap:8px}.live.on{display:flex}
.tools{display:none;flex-wrap:wrap;gap:6px;margin:20px 0 0}.tools.on{display:flex}.tools button{font-size:12.5px;padding:7px 11px}
.pill{font-size:12.5px;color:var(--sub);background:var(--card);border-radius:99px;padding:5px 11px;max-width:260px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pill.run{color:var(--blue)}
button{font:600 14px inherit;font-family:inherit;border:0;border-radius:12px;padding:9px 14px;background:var(--blue);color:#fff;cursor:pointer}
button.ghost{background:var(--card);color:var(--ink)}button:disabled{opacity:.45;cursor:default}
.hero{background:var(--card);border-radius:22px;padding:24px 22px 18px;margin-top:6px}
.eyebrow{margin:0;color:var(--sub);font-size:13px;font-weight:600}
.hero h1{margin:6px 0 8px;font-size:25px;line-height:1.3;letter-spacing:-.8px}
.hero.wait h1{color:var(--sub)}
.sub{margin:0;color:var(--sub);font-size:13.5px}
.best{display:flex;justify-content:space-between;align-items:center;gap:12px;margin:18px 0 4px;padding:16px;border-radius:16px;background:var(--soft)}
.bn{margin:4px 0 0;font-size:22px;font-weight:800;letter-spacing:-.6px}.bs{margin:2px 0 0;color:var(--sub);font-size:12.5px}
.bw{text-align:right}.bw b{font-size:28px;color:var(--up);letter-spacing:-1px}.bw small{display:block;color:var(--sub);font-size:11.5px}
.tiles{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:14px}
.tile{border-radius:14px;padding:12px;background:var(--soft);border:1.5px solid transparent}.tile.on{border-color:var(--blue)}
.tile span{font-size:12.5px;color:var(--sub);font-weight:600}.tile b{display:block;font-size:19px;margin-top:2px}.tile b i{font-style:normal;font-size:11px;color:var(--sub);margin-left:2px}
.tile small{display:block;color:var(--sub);font-size:11px;line-height:1.35;margin-top:2px}
.tabs{margin-top:18px}.tabs>input{display:none}
.tabs>label{display:inline-block;font-weight:700;font-size:17px;color:var(--sub);margin:0 16px 10px 4px;cursor:pointer}
.tab{display:none}
#tA:checked~.tA,#tB:checked~.tB,#tC:checked~.tC,#tD:checked~.tD{display:block}
#tA:checked+label,#tB:checked+label,#tC:checked+label,#tD:checked+label{color:var(--ink)}
.seg>input{display:none}.seg>label{display:inline-block;padding:7px 14px;border-radius:10px;font-size:13.5px;font-weight:600;color:var(--sub);cursor:pointer;margin:0 2px 8px 0;background:transparent}
.pane{display:none}
.list{background:var(--card);border-radius:20px;padding:4px 0;overflow:hidden}
.row{border-bottom:1px solid var(--line)}.row:last-child{border-bottom:0}
.row summary{list-style:none;display:flex;align-items:center;gap:12px;padding:14px 18px;cursor:pointer}.row summary::-webkit-details-marker{display:none}
.row summary:hover{background:var(--soft)}
.rk{width:18px;color:var(--blue);font-weight:700;font-size:14px;text-align:center}
.nm{flex:1;min-width:0}.nm b{display:block;font-size:16px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.nm small{color:var(--sub);font-size:12.5px;white-space:nowrap}
.rt{text-align:right}.rt b{display:block;font-size:17px}.rt small{display:flex;gap:4px;justify-content:flex-end;flex-wrap:wrap;margin-top:2px}
.chip{display:inline-block;font-size:11px;font-weight:700;padding:2px 7px;border-radius:6px;background:var(--soft);color:var(--sub);white-space:nowrap}
.chip.buy{background:color-mix(in srgb,var(--up) 14%,transparent);color:var(--up)}.chip.sell{background:color-mix(in srgb,var(--down) 14%,transparent);color:var(--down)}
.chip.up{color:var(--up)}.chip.down{color:var(--down)}.chip.warn{background:color-mix(in srgb,#ff9500 16%,transparent);color:#e08600}.chip.muted{color:var(--sub)}
.det{padding:2px 18px 14px 48px}.kv{display:flex;justify-content:space-between;font-size:13.5px;padding:3px 0}.kv span{color:var(--sub)}
.why{font-size:13.5px;margin:8px 0 4px}.links a{color:var(--blue);font-size:13px;margin-right:10px;text-decoration:none}
.fine{color:var(--sub);font-size:12px;margin:8px 4px}
.up{color:var(--up)}.down{color:var(--down)}.muted{color:var(--sub)}
.banner{background:color-mix(in srgb,#ff9500 12%,var(--card));border-radius:14px;padding:12px 14px;font-size:13.5px;margin:0 0 12px}
.card{background:var(--card);border-radius:20px;padding:18px;margin-bottom:12px}
.card summary{cursor:pointer;font-weight:700}
.ch{display:flex;justify-content:space-between;align-items:center}
.nums{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:12px 0 6px}
.nums span{display:block;color:var(--sub);font-size:12px}.nums b{font-size:20px}.nums small{display:block;color:var(--sub);font-size:11.5px}
.dist{display:grid;grid-template-columns:52px 1fr 96px;align-items:center;gap:10px;margin-top:10px;font-size:12.5px}
.dl{color:var(--sub)}.dv{text-align:right;font-weight:600}
.bar{position:relative;height:10px;background:var(--soft);border-radius:99px}
.bar i{position:absolute;top:0;bottom:0}.bar .rng{background:color-mix(in srgb,var(--blue) 45%,transparent);border-radius:99px}
.bar .mid{width:2px;background:var(--ink)}.bar .zero{width:1px;background:var(--sub);top:-3px;bottom:-3px}
.prog{height:6px;background:var(--soft);border-radius:99px;overflow:hidden}.prog i{display:block;height:100%;background:var(--blue)}
.steps{margin:10px 0 4px;padding-left:20px;font-size:14px}.steps li{margin:3px 0}
table{width:100%;border-collapse:collapse;font-size:12.5px;margin-top:10px}th,td{text-align:left;padding:7px 6px;border-bottom:1px solid var(--line);vertical-align:top}
td small{display:block;color:var(--sub)}td.chosen{box-shadow:inset 3px 0 0 var(--blue)}
.empty{background:var(--card);border-radius:20px;padding:28px;text-align:center;color:var(--sub)}
footer{color:var(--sub);font-size:12px;margin:28px 4px}
@media(max-width:520px){.tiles{grid-template-columns:1fr 1fr}.hero h1{font-size:22px}.det{padding-left:18px}}
'''

LIVE_JS='''
(function(){var I=window.ICARUS;if(!I)return;var bar=document.querySelector('.live');bar.classList.add('on');var tl=document.querySelector('.tools');if(tl)tl.classList.add('on');
var pill=bar.querySelector('.pill'),go=bar.querySelector('#go'),was=null,stamp=I.stamp;
function act(name){fetch('/act/'+name,{method:'POST',headers:{'X-Token':I.token}});setTimeout(poll,600)}
go.onclick=function(){act('start')};
document.querySelectorAll('[data-act]').forEach(function(b){b.onclick=function(){act(b.dataset.act)}});
function poll(){fetch('/status',{headers:{'X-Token':I.token}}).then(function(r){return r.json()}).then(function(s){
 pill.textContent=s.line;pill.classList.toggle('run',s.running);go.disabled=s.running||!s.can_run;
 if(s.stamp&&stamp&&s.stamp!==stamp&&!s.running)location.reload();
 if(was&&!s.running&&s.stamp!==stamp)location.reload();was=s.running}).catch(function(){pill.textContent='앱이 꺼져 있어요'})}
poll();setInterval(poll,3000)})();
'''


def write(cfg,ledger,markets,path,today=None):
    apps=[a for a in ('US','KR','ALL') if a in cfg['apps']]
    latest={}
    for x in ledger:
        if x['app'] in apps: latest[x['app']]=x
    head=' · '.join(f'{APPS[n]} {v["last"]}' for n,v in markets.items())
    html=f'''<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark"><title>ICARUS</title><style>{CSS}</style></head><body><main>
<div class="bar0"><span class="logo">ICAR<i>U</i>S</span><span class="when">{e(head)} 종가 기준 · {datetime.now().strftime("%m/%d %H:%M")}</span>
<span class="live"><span class="pill">…</span><button id="go">분석 실행</button></span></div>
{hero(today,ledger)}
<!--manual--><!--endmanual-->
<div class="tabs">
<input type="radio" name="t" id="tA" checked><label for="tA">추천</label>
<input type="radio" name="t" id="tB"><label for="tB">고위험 고수익</label>
<input type="radio" name="t" id="tC"><label for="tC">내 주식</label>
<input type="radio" name="t" id="tD"><label for="tD">검증</label>
<section class="tab tA">{picks_tab(apps,latest)}<p class="fine">오른쪽 %는 같은 순위대 종목이 과거 시험 구간에서 보유 기간 동안 비용 빼고 시장 평균을 이긴 비율(50%면 동전 던지기). '매수 후보'는 그 비율 55% 이상이고 그 시장의 추천 묶음도 과거에 벌었던 경우만.</p></section>
<section class="tab tB">{risk_tab(latest)}</section>
<section class="tab tC">{mine_tab(latest)}</section>
<section class="tab tD">{loop_tab(cfg,today,apps)}</section>
</div>
<div class="tools"><button class="ghost" data-act="analyze">저장 자료로 다시 분석</button><button class="ghost" data-act="schedule-on">평일 22:40 자동 실행 켜기</button><button class="ghost" data-act="schedule-off">자동 실행 끄기</button><button class="ghost" data-act="toss">토스 키</button><button class="ghost" data-act="claude">Claude 로그인</button><button class="ghost" data-act="account">보유 계좌 연결</button><button class="ghost" data-act="sec">SEC 이메일</button><button class="ghost" data-act="manual">수동 실주문 창</button><button class="ghost" data-act="log">진행 기록</button></div>
<footer>정량 모델이 후보를 고르고 Claude가 공시·뉴스를 검색해 −2~+2로 판단해요. 모든 수치는 과거 데이터와 모의 매매 결과이고 투자 조언이 아니에요. 실제 주문은 직접 판단해서 하세요.</footer>
</main><script>{LIVE_JS}</script></body></html>'''
    from pathlib import Path
    tmp=Path(path).with_suffix('.html.tmp')
    tmp.write_text(html,encoding='utf8')
    tmp.replace(path)
    return path
