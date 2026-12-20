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


def cname(c):
    if str(c).startswith('research:'):
        import research
        base,filt,H,k=c.split(':',1)[1].split('|')
        return f'연구 채택 · {research.label(base)}'+(' · 하락·출렁 때 현금' if filt=='cash' else '')
    return CANDS.get(c,c)


def research_card(res):
    if not res:
        body='<p>여러 방법(규칙·학습 모델·앙상블)을 같은 조건으로 겨뤄서, 미국과 한국 모두에서 그리고 장세가 바뀌어도 통하는 방법을 찾아요. 마지막 1년은 숨겨뒀다가 최종 후보만 한 번 확인하고, 합격하면 앱에 자동 적용해요.</p>'
    else:
        import research
        f=res['finalist'];v={'pass':('합격 · 적용됨','buy'),'weak':('조건부 · 보류','watch'),'fail':('불합격','sell')}[res['verdict']]
        hs=' · '.join(f"{APPS[n]} {pct((h.get('stats') or {}).get('month'))}/월" for n,h in res['hold'].items())
        body=(f'<p><b>{e(research.label(f["base"]))}</b> · {f["H"]}일 · {f["k"]}종목 <span class="chip {v[1]}">{v[0]}</span></p>'
              f'<p class="fine">{e(res["made"].replace("T"," "))} · 후보 {res["trials"]}개 · 홀드아웃 {hs} · 홀드아웃 확인 {res.get("holdout_looks",1)}회째</p>')
    return f'''<div class="card"><p class="eyebrow">방법 연구</p>{body}
<p class="live-only"><button data-act="research">연구 실행</button><a class="ghost btnlink" id="rlink" href="#" target="_blank">보고서 열기</a></p></div>'''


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
<p class="fine">{e(p.get("timing",""))}</p>
<p class="live-only"><button class="order" data-side="BUY" data-m="{e(p.get("market",""))}" data-s="{e(p["symbol"])}" data-p="{p.get("close") or ""}">매수 주문</button>
<button class="order ghost" data-side="SELL" data-m="{e(p.get("market",""))}" data-s="{e(p["symbol"])}" data-p="{p.get("close") or ""}">매도 주문</button></p></div>'''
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
        body+=f'''<div class="pane q{a}"><p class="fine">{e(x.get("state",""))} → {e(cname(x.get("active","")))} · {x["H"]}일 보유 · 기준 {e(x["key"] or "")} 종가</p>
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
<p class="fine">{e(cname(s["cand"]))} · {s["H"]}일 보유 · {s["k"]}종목 · {e(str(s["frozen"]))} 고정</p>
<div class="nums"><div><span>시험 구간</span><b class="{tone(s["test_excess"])}">{pct(s["test_excess"])}</b><small>시장 이김 {pct(s.get("test_beat"),0,False)}</small></div>
<div><span>실전 {s["live"]}회</span><b class="{tone(s["live_excess"])}">{pct(s["live_excess"])}</b><small>시장 이김 {pct(s["live_beat"],0,False)} · 대기 {s["pending"]}</small></div>
<div><span>다음 재선택</span><b>{s["left"]}일</b><small>새 데이터 {s["new_days"]}일</small></div></div>
<div class="prog"><i style="width:{prog}%"></i></div>
<p class="fine">{e(why)} · 실전 {s["live_min"]}회 이상에서 시장을 40% 미만으로 이기고 평균 손해면 즉시 교체</p></div>'''
    hist=''.join(f'<tr><td>{FLAG.get(h["app"],"")} {h["gen"]}세대</td><td>{e(cname(h["cand"]))}</td><td>{e(str(h.get("frozen")))}</td><td>{h["live"]}회 · {pct(h.get("live_excess"))}</td><td>{e(h["reason"])}</td></tr>'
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
    ev=(today or {}).get('events') or []
    icon={'채점':'✓','교체':'↻','고정':'◆','결론':'→','연구':'⚗'}
    timeline=''.join(f'<li><span class="t">{e(str(x["at"])[5:].replace("T"," "))}</span><b>{icon.get(x["kind"],"·")} {e(x["kind"])}</b> {e(x["text"])}</li>' for x in reversed(ev[-12:]))
    return research_card((today or {}).get('research'))+f'''<div class="card"><p class="eyebrow">루프 기록 · 최근 실행부터</p><ul class="tl">{timeline or '<li>다음 분석부터 기록돼요</li>'}</ul></div>
<div class="card loop"><p class="eyebrow">재귀 검증 루프</p>
<ol class="steps"><li>고정된 전략으로 예측</li><li>보유 기간이 끝나면 실제 결과 채점</li><li>시험 구간 + 실전 기록으로 승률 갱신</li><li>미리 정한 규칙에 걸리면 최신 데이터로 재선택 → 다음 세대</li></ol>
<p class="fine">규칙은 오늘 후보를 보기 전에 정해져 있고, 새 세대는 자기가 못 본 날로만 평가돼요. 그래서 숫자를 좋게 보이려고 고칠 수 없어요.</p></div>
{cards}
{f'<details class="card"><summary>지난 세대 {len((today or {}).get("history") or [])}개</summary><table><tr><th>세대</th><th>전략</th><th>고정</th><th>실전</th><th>교체 이유</th></tr>{hist}</table></details>' if hist else ''}
<details class="card"><summary>연구 상세 · 학습 범위 × 적용 시장</summary><table class="mx"><tr><th></th>{"".join(f"<th>{APPS[a]}</th>" for a in apps)}</tr>{rows}</table>
<p class="fine">시험 구간의 기간당 시장 대비 초과수익(비용 차감). 파란 칸이 고정된 전략.</p></details>'''


def loopline(today):
    t=today or {}
    lp=t.get('loop') or {}
    pend=sum(x.get('pending',0) for x in lp.values())
    made=str(t.get('made') or '')[5:16].replace('T',' ')
    return f'마지막 루프 {made or "—"} · 채점 대기 {pend}건' if made else '아직 루프가 돈 적 없어요'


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
.live-only,.live-only-block{display:none}body.live .live-only{display:inline-block}body.live .live-only-block{display:block}body.live .static-only{display:none}
p.live-only{margin:10px 0 0}body.live p.live-only{display:flex;gap:6px}
.loopbar{display:flex;align-items:center;gap:10px;background:var(--card);border-radius:16px;padding:12px 16px;margin-top:10px;font-size:13.5px}
.loopbar span{flex:1}.loopbar button{font-size:12.5px;padding:7px 11px}
.dot{width:9px;height:9px;border-radius:50%;background:var(--sub);flex:none}.dot.on{background:#20c05c}.dot.run{background:var(--blue);animation:pulse 1.2s infinite}
@keyframes pulse{50%{opacity:.3}}
.tl{list-style:none;margin:8px 0 0;padding:0;font-size:13px}.tl li{padding:6px 0;border-bottom:1px solid var(--line)}.tl li:last-child{border:0}.tl .t{color:var(--sub);font-size:12px;margin-right:8px}
.order{font-size:13px;padding:8px 14px;background:var(--up)}.order.ghost{background:var(--down);color:#fff}
.acc{background:var(--card);border-radius:20px;padding:20px;margin-bottom:12px}.acc .big{font-size:26px;font-weight:800;letter-spacing:-.8px;margin:4px 0}
.acc .cash{display:flex;gap:18px;color:var(--sub);font-size:13px;margin-top:6px}.acc .cash b{color:var(--ink)}
.hbtn{display:flex;gap:6px;margin-top:8px}.hbtn button{font-size:12.5px;padding:6px 12px}
dialog#sheet{border:0;border-radius:22px;padding:20px;width:min(420px,92vw);background:var(--card);color:var(--ink)}
dialog#sheet::backdrop{background:#0008}
.sh{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px}.sh b{font-size:19px}.x{padding:6px 10px;font-size:12.5px}
.side{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-bottom:8px}.side input{display:none}
.side label{text-align:center;padding:10px;border-radius:12px;background:var(--soft);font-weight:700;cursor:pointer;color:var(--sub)}
#sB:checked+label{background:var(--up);color:#fff}#sS:checked+label{background:var(--down);color:#fff}
.pt label{padding:8px;font-size:13px}#pM:checked+label,#pL:checked+label{background:var(--ink);color:var(--card)}
.f{display:block;font-size:12.5px;color:var(--sub);margin:8px 0}.f input,.f select{display:block;width:100%;margin-top:4px;font:600 16px inherit;font-family:inherit;padding:11px 12px;border-radius:12px;border:1px solid var(--line);background:var(--soft);color:var(--ink)}
.wide{width:100%;margin-top:8px;padding:13px}.red{background:var(--up)}
.btnlink{display:inline-block;font:600 14px inherit;font-family:inherit;border-radius:12px;padding:9px 14px;background:var(--soft);color:var(--ink);text-decoration:none}
.sum{white-space:pre-wrap;background:var(--soft);border-radius:12px;padding:12px;font-size:14px}
@media(max-width:520px){.tiles{grid-template-columns:1fr 1fr}.hero h1{font-size:22px}.det{padding-left:18px}}
'''

LIVE_JS=r'''
(function(){var I=window.ICARUS;if(!I)return;document.body.classList.add('live');
var $=function(q){return document.querySelector(q)};
var bar=$('.live');bar.classList.add('on');var tl=$('.tools');if(tl)tl.classList.add('on');
var pill=bar.querySelector('.pill'),go=$('#go'),was=null,stamp=I.stamp;
function H(x){var h={'X-Token':I.token};if(x)h['Content-Type']='application/json';return h}
function act(n){fetch('/act/'+n,{method:'POST',headers:H()});setTimeout(poll,800)}
if(go)go.onclick=function(){act('start')};
document.querySelectorAll('[data-act]').forEach(function(b){b.addEventListener('click',function(){act(b.dataset.act)})});
var dot=$('.loopbar .dot'),ll=$('#loopline'),ab=$('#autoBtn');
function poll(){fetch('/status',{headers:H()}).then(function(r){return r.json()}).then(function(s){
 pill.textContent=s.line;pill.classList.toggle('run',s.running);if(go)go.disabled=s.running||!s.can_run;
 var L=s.loop||{};
 if(dot){dot.className='dot'+(s.running?' run':L.auto?' on':'');
  if(s.running)ll.textContent='지금 루프가 돌고 있어요 · '+s.line;
  else if(L.auto)ll.textContent='자동 루프 켜짐 · 다음 '+L.next+(L.pending?' · 채점 대기 '+L.pending+'건'+(L.next_score?' ('+L.next_score.slice(5)+' 매도 뒤 채점)':''):'');
  else ll.textContent='자동 루프 꺼짐 · 켜면 평일 22:40마다 채점 → 재검증 → 추천을 반복해요';
  if(ab)ab.style.display=L.auto?'none':''}
 if(s.stamp&&stamp&&s.stamp!==stamp&&!s.running)location.reload();
 if(was&&!s.running&&s.stamp!==stamp)location.reload();was=s.running}).catch(function(){pill.textContent='앱이 꺼져 있어요'})}
poll();setInterval(poll,3000);

function el(t,c,x){var n=document.createElement(t);if(c)n.className=c;if(x!=null)n.textContent=x;return n}
function money(v,cur){if(v==null||v==='')return '—';var n=Number(v);if(!isFinite(n))return '—';
 return cur==='USD'?(n<0?'-':'')+'$'+Math.abs(n).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2}):Math.round(n).toLocaleString('ko-KR')+'원'}
function signed(v,cur){return (v>0?'+':'')+money(v,cur)}
function loadAcct(){var box=$('#acct');if(!box)return;fetch('/api/account',{headers:H()}).then(function(r){return r.json()}).then(function(a){
 box.textContent='';
 if(a.error){box.appendChild(el('p','empty',a.error));return}
 if(!a.connected){var d=el('div','empty');d.appendChild(el('p',null,'토스 키와 계좌를 연결하면 여기서 잔고를 보고 바로 주문할 수 있어요'));
  var b=el('button',null,'계좌 연결');b.onclick=function(){act('account')};d.appendChild(b);box.appendChild(d);return}
 var t={KR:[0,0],US:[0,0]};a.holdings.forEach(function(h){var px=h.price||h.avg;t[h.market][0]+=h.qty*px;t[h.market][1]+=h.qty*(px-h.avg)});
 var c=el('div','acc');c.appendChild(el('p','eyebrow','토스증권 · 계좌 '+a.mask));
 c.appendChild(el('p','big',money(t.KR[0],'KRW')+(t.US[0]?' + '+money(t.US[0],'USD'):'')));
 var pl=el('p',null,'평가손익 ');var k=el('b',t.KR[1]>0?'up':t.KR[1]<0?'down':'',signed(t.KR[1],'KRW'));pl.appendChild(k);
 if(t.US[0]){pl.appendChild(document.createTextNode(' · '));pl.appendChild(el('b',t.US[1]>0?'up':t.US[1]<0?'down':'',signed(t.US[1],'USD')))}
 c.appendChild(pl);
 var cs=el('div','cash');[['KRW','원화'],['USD','달러']].forEach(function(x){var s=el('span',null,'주문 가능 '+x[1]+' ');s.appendChild(el('b',null,money(a.cash[x[0]],x[0])));cs.appendChild(s)});c.appendChild(cs);
 var hb=el('div','hbtn');var nb=el('button',null,'새 주문');nb.onclick=function(){openSheet('BUY','KR','','')};var rb=el('button','ghost','새로고침');rb.onclick=loadAcct;hb.appendChild(nb);hb.appendChild(rb);c.appendChild(hb);
 box.appendChild(c);
 var list=el('div','list');
 if(!a.holdings.length)list.appendChild(el('p','empty','보유 종목이 없어요'));
 a.holdings.forEach(function(h){var cur=h.market==='US'?'USD':'KRW',px=h.price||h.avg,r=h.avg?(px/h.avg-1)*100:0;
  var row=el('div','row');var sm=el('div',null);sm.style.cssText='display:flex;align-items:center;gap:12px;padding:14px 18px';
  var nm=el('span','nm');nm.appendChild(el('b',null,h.market==='US'||!h.name?h.symbol:h.name));nm.appendChild(el('small',null,(h.market==='US'?'🇺🇸 ':'🇰🇷 ')+(h.market==='US'?h.name:h.symbol)+' · '+h.qty+'주 · 평균 '+money(h.avg,cur)));
  var rt=el('span','rt');rt.appendChild(el('b',r>0?'up':r<0?'down':'',(r>0?'+':'')+r.toFixed(2)+'%'));var sub=el('small');sub.appendChild(el('span','chip',money(h.qty*px,cur)));
  if(h.signal&&h.signal.label)sub.appendChild(el('span','chip '+(h.signal.code==='buy'?'buy':h.signal.code==='sell'?'sell':'watch'),h.signal.label));rt.appendChild(sub);
  sm.appendChild(nm);sm.appendChild(rt);row.appendChild(sm);
  var bb=el('div','hbtn');bb.style.cssText='padding:0 18px 14px';var b1=el('button','order','매수');b1.onclick=function(){openSheet('BUY',h.market,h.symbol,px)};
  var b2=el('button','order ghost','매도');b2.onclick=function(){openSheet('SELL',h.market,h.symbol,px,h.qty)};bb.appendChild(b1);bb.appendChild(b2);row.appendChild(bb);list.appendChild(row)});
 box.appendChild(list);
 var ids=Object.keys(a.orders||{});if(ids.length){var oc=el('div','card');oc.appendChild(el('p','eyebrow','이번에 접수한 주문 · 체결 여부는 토스에서 확인'));
  ids.forEach(function(id){var l=el('div','kv');l.appendChild(el('span',null,a.orders[id]));var x=el('button','ghost','취소');x.style.cssText='padding:4px 10px;font-size:12px';x.onclick=function(){sheet.showModal();preview({action:'cancel',id:id})};l.appendChild(x);oc.appendChild(l)});box.appendChild(oc)}
 }).catch(function(){box.textContent='';box.appendChild(el('p','empty','계좌를 불러오지 못했어요'))})}
var rl=$('#rlink');if(rl)rl.href='/research?t='+encodeURIComponent(I.token);
var tc=$('label[for=tC]');if(tc)tc.addEventListener('click',function(){setTimeout(loadAcct,0)});
// dialogs (key, account) open in front of this window: re-read the account when it comes back, and keep
// checking while the tab is open and not yet connected
function acctOn(){var r=$('#tC');return r&&r.checked}
window.addEventListener('focus',function(){if(acctOn())loadAcct()});
setInterval(function(){var b=$('#acct');if(acctOn()&&b&&b.querySelector('.empty button'))loadAcct()},4000);

var sheet=$('#sheet'),tk=null,timer=null;
function tick(p,m){if(!isFinite(p)||p<=0)return '';if(m==='US')return p<1?p.toFixed(4):p.toFixed(2);
 var t=p<2000?1:p<5000?5:p<20000?10:p<50000?50:p<200000?100:p<500000?500:1000;return String(Math.round(p/t)*t)}
function reset(){tk=null;clearInterval(timer);$('#ostep1').hidden=false;$('#ostep2').hidden=true;$('#omsg').textContent='';$('#ogo').disabled=false}
function market(){return $('#sS').checked&&$('#pM').checked}
function sync(){var sell=$('#sS').checked;$('#ptype').style.display=sell?'':'none';$('#oplabel').style.display=market()?'none':'';
 $('#onote').textContent=market()?'시장가: 지금 시장 가격으로 바로 팔려요. 체결 가격은 화면 가격과 조금 다를 수 있어요. 다음 화면에서 한 번 더 확인해야 전송돼요.'
  :'당일 지정가 주문이에요. 다음 화면에서 한 번 더 확인해야 실제로 전송돼요.';reset()}
['#sB','#sS','#pM','#pL'].forEach(function(q){$(q).addEventListener('change',sync)});
function openSheet(side,m,s,p,q){$(side==='SELL'?'#sS':'#sB').checked=true;$('#pM').checked=true;$('#om').value=m||'KR';$('#os').value=s||'';$('#oq').value=q?String(q):'1';$('#op').value=p?tick(Number(p),m):'';sync();sheet.showModal()}
function post(path,d){return fetch(path,{method:'POST',headers:H(true),body:JSON.stringify(d)}).then(function(r){return r.json()})}
function preview(d){reset();$('#omsg').textContent='확인 중…';post('/api/order/preview',d).then(function(v){
 if(v.error){$('#omsg').textContent=v.error;return}
 tk=v.token;$('#osum').textContent=v.summary;$('#ostep1').hidden=true;$('#ostep2').hidden=false;$('#omsg').textContent='';
 var n=60;$('#ocnt').textContent=n;timer=setInterval(function(){n--;$('#ocnt').textContent=n;if(n<=0){reset();$('#omsg').textContent='1분이 지나 취소됐어요 · 다시 확인하세요'}},1000)})}
$('#oprev').onclick=function(){var d={action:document.querySelector('input[name=side]:checked').value,market:$('#om').value,
 symbol:$('#os').value.trim().toUpperCase(),quantity:$('#oq').value.trim(),orderType:market()?'MARKET':'LIMIT'};
 if(!market())d.price=$('#op').value.trim();preview(d)};
$('#ogo').onclick=function(){if(!tk)return;var t=tk;tk=null;clearInterval(timer);$('#ogo').disabled=true;
 post('/api/order/confirm',{token:t}).then(function(v){reset();$('#omsg').textContent=v.error||('접수됐어요 · 주문번호 '+v.id+' · 체결은 토스에서 확인하세요');loadAcct()})};
$('#oback').onclick=reset;$('#sclose').onclick=function(){reset();sheet.close()};
document.querySelectorAll('button.order[data-side]').forEach(function(b){b.onclick=function(e){e.preventDefault();openSheet(b.dataset.side,b.dataset.m,b.dataset.s,b.dataset.p)}});
})();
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
<div class="loopbar"><i class="dot"></i><span id="loopline">{e(loopline(today))}</span><button class="ghost live-only" id="autoBtn" data-act="schedule-on">자동 루프 켜기</button></div>
<!--manual--><!--endmanual-->
<div class="tabs">
<input type="radio" name="t" id="tA" checked><label for="tA">추천</label>
<input type="radio" name="t" id="tB"><label for="tB">고위험 고수익</label>
<input type="radio" name="t" id="tC"><label for="tC">내 계좌</label>
<input type="radio" name="t" id="tD"><label for="tD">검증</label>
<section class="tab tA">{picks_tab(apps,latest)}<p class="fine">오른쪽 %는 같은 순위대 종목이 과거 시험 구간에서 보유 기간 동안 비용 빼고 시장 평균을 이긴 비율(50%면 동전 던지기). '매수 후보'는 그 비율 55% 이상이고 그 시장의 추천 묶음도 과거에 벌었던 경우만.</p></section>
<section class="tab tB">{risk_tab(latest)}</section>
<section class="tab tC"><div id="acct" class="live-only-block"><p class="empty">계좌 불러오는 중…</p></div>
<div class="static-only"><p class="banner">ICARUS 앱에서 열면 잔고·보유 종목을 실시간으로 보고 바로 주문할 수 있어요.</p>{mine_tab(latest)}</div></section>
<section class="tab tD">{loop_tab(cfg,today,apps)}</section>
</div>
<div class="tools"><button class="ghost" data-act="analyze">저장 자료로 다시 분석</button><button class="ghost" data-act="schedule-on">평일 22:40 자동 실행 켜기</button><button class="ghost" data-act="schedule-off">자동 실행 끄기</button><button class="ghost" data-act="toss">토스 키</button><button class="ghost" data-act="claude">Claude 로그인</button><button class="ghost" data-act="account">보유 계좌 연결</button><button class="ghost" data-act="sec">SEC 이메일</button><button class="ghost" data-act="log">진행 기록</button></div>
<footer>정량 모델이 후보를 고르고 Claude가 공시·뉴스를 검색해 −2~+2로 판단해요. 모든 수치는 과거 데이터와 모의 매매 결과이고 투자 조언이 아니에요. 실제 주문은 직접 판단해서 하세요.</footer>
</main>
<dialog id="sheet"><form method="dialog" id="oform">
<div class="sh"><b id="stitle">주문</b><button type="button" class="ghost x" id="sclose">닫기</button></div>
<div class="side"><input type="radio" name="side" id="sB" value="BUY" checked><label for="sB">매수</label><input type="radio" name="side" id="sS" value="SELL"><label for="sS">매도</label></div>
<div class="side pt" id="ptype"><input type="radio" name="pt" id="pM" value="MARKET" checked><label for="pM">시장가 · 바로 매도</label><input type="radio" name="pt" id="pL" value="LIMIT"><label for="pL">지정가</label></div>
<label class="f">시장<select id="om"><option value="KR">🇰🇷 한국 · 원</option><option value="US">🇺🇸 미국 · 달러</option></select></label>
<label class="f">종목 코드<input id="os" autocomplete="off" spellcheck="false"></label>
<label class="f">수량 (주)<input id="oq" inputmode="numeric" value="1"></label>
<label class="f" id="oplabel">지정가<input id="op" inputmode="decimal"></label>
<p class="fine" id="onote"></p>
<div id="ostep1"><button type="button" id="oprev" class="wide">주문 확인</button></div>
<div id="ostep2" hidden><p id="osum" class="sum"></p><button type="button" id="ogo" class="wide red">실제로 주문하기 · <span id="ocnt">60</span>초</button><button type="button" id="oback" class="wide ghost">돌아가기</button></div>
<p id="omsg" class="fine"></p></form></dialog>
<script>{LIVE_JS}</script></body></html>'''
    from pathlib import Path
    tmp=Path(path).with_suffix('.html.tmp')
    tmp.write_text(html,encoding='utf8')
    tmp.replace(path)
    return path
