"""Static dashboard for the daily judgment. Every value from the web (news text, links) is escaped."""
from html import escape as e
from datetime import datetime
import json
APPS={'US':'미국','KR':'한국','ALL':'통합'}
CANDS={'gbm_US':'트리 · 미국 학습','gbm_KR':'트리 · 한국 학습','gbm_ALL':'트리 · 통합 학습','gbm_US+SEC':'트리 · 미국+SEC 공시',
       'chronos':'Chronos-Bolt (오픈소스)','adaptive':'상황별 공식','momentum':'모멘텀 (기준선)','reversal':'단기 반전 (기준선)','random':'무작위 (기준선)'}
def pct(x,d=2,sign=True): return '—' if x is None else (f'{x:+.{d}f}%' if sign else f'{x:.{d}f}%')
def tone(x): return '' if x is None else 'pos' if x>0 else 'neg'
def verdict(r):
    t=r and r.get('test')
    if not t: return ('대기','muted','시험 구간 결과 없음')
    lo,hi=t['excess_ci']
    if lo>0: return ('우위 신호','pos','시험 구간 95% 범위가 0보다 위')
    if hi<0: return ('열위','neg','시험 구간 95% 범위가 0보다 아래')
    return ('판단 불가','muted','시험 구간 95% 범위가 0을 포함')
def spark(vals,w=260,h=56):
    if len(vals)<2: return '<div class="empty">결과가 쌓이면 그래프가 그려집니다</div>'
    c=[0];[c.append(c[-1]+v) for v in vals];lo,hi=min(c),max(c);span=(hi-lo) or 1
    pts=' '.join(f'{i*w/(len(c)-1):.1f},{h-4-(v-lo)/span*(h-8):.1f}' for i,v in enumerate(c))
    z=h-4-(0-lo)/span*(h-8)
    return f'<svg viewBox="0 0 {w} {h}" class="spark"><line x1="0" x2="{w}" y1="{z:.1f}" y2="{z:.1f}" class="zero"/><polyline points="{pts}" class="{tone(c[-1])}"/></svg>'
def rank(o): return '—' if not o else f'{o["rank"]}/{o["of"]}<small>상위 {o["top"]:.0f}%</small>'
CODES={'buy':'up','hold':'flat','watch':'flat','sell':'down','none':''}
def research(x):
    v=x.get('research') or {}
    if not v: return '<p class="meta">AI 사용 기록 없음 · 분석 설정과 로그인 확인</p>'
    n=sum(bool((p.get('ai') or {}).get('links')) for p in x['picks'])
    return (f'<p class="meta">{e(v["model"])} · 출처 확인 {n}/{len(x["picks"])}종목 · 실행 누적 요청 {v["calls"]}/{v["limit"]}'
            f' · 검색 {v["searches"]} · {e(v["failure"])}</p>')

def paired(x):
    v=x.get('paired')
    if not v: return ''
    return (f'<p class="meta">저변동성 비교 · {e(v["status"])} · 완료 {v["done"]}/{v["total"]}기간'
            f' · 비용 후 시장 대비 정량 {pct(v.get("base_net"))} / 저변동 {pct(v.get("low_net"))}'
            f' · 차이 {pct(v.get("delta")).replace("%","%p")} · 탐색용</p><p class="meta">최근 고정 저변동 후보 · {e(v.get("symbols","대기"))}</p>')

def held(x):
    rows=x.get('holdings') or []
    if not rows: return ''
    body=''
    for h in rows:
        o=h.get('odds') or {};v=h.get('ai') or {};st=v.get('stance')
        links=''.join(f'<a href="{e(u)}" target="_blank" rel="noopener noreferrer">출처</a>' for u in v.get('links',[])[:2] if str(u).startswith('https://'))
        body+=f'''<tr><td><span class="mk">{e(h["market"])}</span> <span class="sym">{e(h["symbol"])}</span><small>{e(h.get("name",""))} · {h["qty"]:g}주</small></td>
<td class="num {tone(h.get("ret"))}">{pct(h.get("ret"))}</td><td class="num">{pct(o.get("win"),1,False)}<small>{rank(o)}</small></td>
<td><span class="ai {CODES.get(h["code"],"")}">{e(h["label"])}</span><small>{e(h.get("when",""))}</small></td><td><span class="ai">{'—' if st is None else f'{st:+d}'}</span></td>
<td>{f'<details><summary>{e(str(v.get("reason",""))[:50])}</summary><div class="sum">{e(str(v.get("reason",""))[:140])} {links}</div></details>' if v.get("reason") else '<span class="muted">—</span>'}</td></tr>'''
    return f'''<h4>보유 종목</h4><table class="picks"><thead><tr><th>종목</th><th>평가 수익률</th><th>과거 승률<small>오늘 순위</small></th><th>신호</th><th>AI</th><th>근거</th></tr></thead><tbody>{body}</tbody></table>
<p class="meta">규칙(미리 정함): 오늘 순위 상위 20% 보유 유지·추가 매수 후보 · 20~50% 보유 유지 · 50~80% 중립·매도 검토 · 하위 20% 매도 후보. 순위 대상(거래대금·가격 조건) 밖 종목은 판단하지 않음.</p>'''
def write(cfg,ledger,markets,path):
    apps=[a for a in ('US','KR','ALL') if a in cfg['apps']]
    head=''.join(f'<span class="chip"><b>{APPS[n]}</b> {v["last"]} · {v["days"]}일 · 대상 {v["stocks"]}</span>' for n,v in markets.items())
    # verdict cards
    cards=''
    for a in apps:
        p=cfg['apps'][a];title,cls,why=verdict(p);t=p.get('test') or {};s=p['select']
        live=[x for x in ledger if x['app']==a and x.get('result')]
        lx=[x['result']['excess'] for x in live];qx=[x['quant_result']['excess'] for x in live if x.get('quant_result')]
        cur=[x for x in ledger if x['app']==a];now=cur[-1] if cur else {}
        state=f'<p class="state">오늘 시장 상황 <b>{e(now.get("state","—"))}</b> → 사용 중 <b>{e(CANDS.get(now.get("active",""),now.get("active","—")))}</b></p>' if now else ''
        aiq=f'<p class="why">AI 반영 {pct(sum(lx)/len(lx) if lx else None)} vs 정량만 {pct(sum(qx)/len(qx) if qx else None)} (실시간 {len(live)}회)</p>'
        cards+=f'''<article class="card">
<header><h3>{APPS[a]} 적용</h3><span class="tag {cls}">{title}</span></header>
<p class="pick">{e(CANDS.get(p['cand'],p['cand']))} · {p['H']}일 보유 · {p['k']}종목</p>{state}
<dl><div><dt>선택 구간</dt><dd class="{tone(s['excess'])}">{pct(s['excess'])}</dd></div>
<div><dt>시험 구간</dt><dd class="{tone(t.get('excess'))}">{pct(t.get('excess'))}</dd></div>
<div><dt>실시간 {len(live)}회</dt><dd class="{tone(sum(lx)/len(lx) if lx else None)}">{pct(sum(lx)/len(lx) if lx else None)}</dd></div></dl>
<p class="why">{why} · 시험 {pct(t.get('excess_ci',[None])[0])} ~ {pct((t.get('excess_ci') or [None,None])[1])} · {p['frozen']} 고정</p>
{aiq}{spark(lx)}</article>'''
    # one-glance summary: verdict and top three per market
    glance=''
    for a in apps:
        p=cfg['apps'][a];title,cls,why=verdict(p);cur=[x for x in ledger if x['app']==a]
        top=', '.join(e(x['symbol'] if x.get('market')=='US' or not x.get('name') else str(x['name'])[:8]) for x in (cur[-1]['picks'][:3] if cur else [])) or '—'
        glance+=f'<div class="g"><span class="gm">{APPS[a]}</span><span class="tag {cls}">{title}</span><span class="gt">상위 3 · <b>{top}</b></span></div>'
    # matrix: candidate x application, best select-period (H,k) per cell, its test result
    rows=''
    for c,label in CANDS.items():
        cells=''
        for a in apps:
            rs=[r for r in cfg['apps'][a]['rows'] if r['cand']==c]
            if not rs: cells+='<td class="na">—</td>';continue
            b=max(rs,key=lambda r:r['select']['excess']);t=b.get('test') or {}
            mark=' chosen' if c==cfg['apps'][a]['cand'] else ''
            cells+=f'<td class="cell{mark}"><span class="{tone(t.get("excess"))}">{pct(t.get("excess"))}</span><small>선택 {pct(b["select"]["excess"])} · {b["H"]}일/{b["k"]}</small></td>'
        rows+=f'<tr><th>{e(label)}</th>{cells}</tr>'
    matrix=f'<table class="matrix"><thead><tr><th></th>{"".join(f"<th>{APPS[a]} 적용</th>" for a in apps)}</tr></thead><tbody>{rows}</tbody></table>'
    # today's picks, tabs without script
    tabs=picks=''
    for i,a in enumerate(apps):
        cur=[x for x in ledger if x['app']==a]
        if not cur: continue
        x=cur[-1];tabs+=f'<input type="radio" name="t" id="t{a}" {"checked" if i==0 else ""}><label for="t{a}">{APPS[a]}</label>'
        body=''
        for n,p in enumerate(x['picks'],1):
            v=p.get('ai') or {};st=v.get('stance');badge='—' if st is None else f'{st:+d}'
            cls='' if st is None else 'up' if st>0 else 'down' if st<0 else 'flat'
            links=''.join(f'<a href="{e(u)}" target="_blank" rel="noopener noreferrer">출처</a>' for u in v.get('links',[])[:3] if str(u).startswith('https://'))
            fl=''.join(f'<a href="{e(f["url"])}" target="_blank" rel="noopener noreferrer">{e(f["form"])} {e(f["date"][5:])}</a>' for f in p.get('filings',[])[-3:] if str(f.get('url','')).startswith('https://'))
            q='' if p.get('in_quant',True) else '<span class="newin" title="정량 순위로는 밖이었는데 AI 판단으로 들어옴">AI로 편입</span>'
            o=p.get('odds') or {}
            body+=f'''<tr><td class="n">{n}</td><td><span class="mk">{p["market"]}</span> <span class="sym">{e(p["symbol"])}</span>{q}<small>{e(p.get("name",""))}</small></td>
<td class="num {tone((o.get('win') or 50)-50)}">{pct(o.get('win'),1,False)}<small>{rank(o)}</small></td><td><span class="ai {cls}" title="AI 판단 -2~+2">{badge}</span></td>
<td class="when">{e(p.get("buy_on","—"))} → {e(p.get("sell_on","—"))}<small>{e(p.get("timing","모의 시가 기준"))}</small></td>
<td>{f'<details><summary>{e(str(v.get("reason",""))[:60]) or "근거 보기"}</summary><div class="sum">{e(str(v.get("reason",""))[:200])} {links}</div>{f"<div class=fl>{fl}</div>" if fl else ""}</details>' if (v.get("reason") or fl) else '<span class="muted">—</span>'}</td></tr>'''
        out=[q for q in x.get('quant',[]) if not any(p['symbol']==q['symbol'] and p['market']==q['market'] for p in x['picks'])]
        if out: body+=f'<tr class="veto"><td class="n">제외</td><td colspan="5">정량 순위엔 있었지만 AI 판단으로 빠짐: {e(", ".join(q["market"]+" "+q["symbol"] for q in out))}</td></tr>'
        picks+=f'''<section class="panel p{a}"><p class="meta">{e(x.get("state",""))} → {e(CANDS.get(x.get("active",x["cand"]),x.get("active","")))} · {x["H"]}일 보유 · 기준일 {x["key"]} 종가 → 다음 시가 가정 · 생성 {x["made_at"].replace("T"," ")}</p>
<table class="picks"><thead><tr><th>#</th><th>종목</th><th title="시험 구간에서 같은 순위대 종목이 보유 기간 동안 비용 차감 후 시장 평균을 이긴 비율. 50%면 동전 던지기">과거 승률<small>오늘 순위</small></th><th>AI</th><th>모의 매수 → 매도</th><th>근거</th></tr></thead><tbody>{body}</tbody></table>{held(x)}<details class="more"><summary>이 판단의 세부 기록</summary>{research(x)}{paired(x)}</details></section>'''
    css_tabs=''.join(f'#t{a}:checked~.panel.p{a}{{display:block}}#t{a}:checked+label{{color:var(--ink);border-color:var(--ink)}}' for a in apps)
    html=f'''<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ICARUS · 일일 판단</title>
<style>
:root{{--paper:#f5f3ee;--card:#fffdf8;--ink:#17191c;--soft:#5b616b;--line:#e3dfd5;--pos:#11734b;--neg:#b23a2e;--accent:#1f4fd1;--mono:ui-monospace,"SF Mono",Menlo,monospace}}
@media(prefers-color-scheme:dark){{:root{{--paper:#0f1114;--card:#171a1f;--ink:#eceae4;--soft:#9aa1ab;--line:#2a2e35;--pos:#43c08a;--neg:#f07a6c;--accent:#7ea2ff}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--paper);color:var(--ink);font:15px/1.55 -apple-system,"Apple SD Gothic Neo",system-ui,sans-serif;font-variant-numeric:tabular-nums}}
main{{max-width:1180px;margin:0 auto;padding:40px 24px 80px}}
.top{{display:flex;justify-content:space-between;align-items:end;gap:20px;flex-wrap:wrap;border-bottom:1px solid var(--ink);padding-bottom:18px}}
h1{{font:600 34px/1.1 "Iowan Old Style","Apple SD Gothic Neo",Georgia,serif;letter-spacing:-.5px;margin:0}}h1 em{{font-style:normal;color:var(--soft);font-weight:400}}
.chip{{display:inline-block;font-size:12.5px;color:var(--soft);border:1px solid var(--line);border-radius:99px;padding:3px 11px;margin:4px 0 0 6px;background:var(--card)}}.chip b{{color:var(--ink)}}
h2{{font:600 13px/1 -apple-system,sans-serif;letter-spacing:.12em;text-transform:uppercase;color:var(--soft);margin:44px 0 14px}}
.note{{color:var(--soft);font-size:13.5px;margin:6px 0 0}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px 20px 14px}}
.card header{{display:flex;justify-content:space-between;align-items:center}}.card h3{{margin:0;font-size:19px}}
.tag{{font-size:12px;font-weight:600;padding:3px 10px;border-radius:99px;border:1px solid currentColor}}.tag.muted{{color:var(--soft)}}
.pick{{margin:6px 0 14px;color:var(--soft);font-size:13.5px}}
dl{{display:grid;grid-template-columns:repeat(3,1fr);margin:0;border-top:1px solid var(--line);border-bottom:1px solid var(--line)}}dl div{{padding:10px 0}}
dt{{font-size:12px;color:var(--soft)}}dd{{margin:2px 0 0;font:600 22px/1.2 var(--mono)}}
.why{{font-size:12.5px;color:var(--soft);margin:10px 0 6px}}
.pos{{color:var(--pos)}}.neg{{color:var(--neg)}}.muted{{color:var(--soft)}}
.spark{{width:100%;height:56px}}.spark polyline{{fill:none;stroke-width:2;stroke:var(--soft)}}.spark polyline.pos{{stroke:var(--pos)}}.spark polyline.neg{{stroke:var(--neg)}}.spark .zero{{stroke:var(--line);stroke-dasharray:3 3}}
.empty{{font-size:12.5px;color:var(--soft);padding:16px 0 6px}}
table{{width:100%;border-collapse:collapse}}th,td{{text-align:left;padding:10px 12px;border-bottom:1px solid var(--line);vertical-align:top}}
thead th{{font-size:12px;font-weight:600;color:var(--soft);border-bottom:1px solid var(--ink)}}
.matrix{{background:var(--card);border:1px solid var(--line);border-radius:14px;overflow:hidden}}.matrix tbody th{{font-weight:500;width:240px}}
.cell span{{font:600 17px var(--mono)}}.cell small{{display:block;color:var(--soft);font-size:11.5px;margin-top:2px}}
.cell.chosen{{box-shadow:inset 3px 0 0 var(--accent);background:color-mix(in srgb,var(--accent) 7%,transparent)}}.na{{color:var(--line)}}
.tabs input{{display:none}}.tabs label{{display:inline-block;padding:8px 4px;margin-right:22px;cursor:pointer;color:var(--soft);border-bottom:2px solid transparent;font-weight:600}}
.panel{{display:none;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:6px 6px 0;margin-top:10px}}{css_tabs}
.meta{{color:var(--soft);font-size:12.5px;margin:10px 12px 4px}}
.picks .n{{color:var(--soft);width:34px}}.sym{{font:600 14px var(--mono)}}.num{{font-family:var(--mono);text-align:right}}
.mk{{font:600 10.5px var(--mono);border:1px solid var(--line);border-radius:5px;padding:1px 5px;color:var(--soft)}}
.v{{font-size:11.5px;font-weight:700;padding:2px 8px;border-radius:6px;background:var(--line)}}.v-CLEAR{{background:color-mix(in srgb,var(--pos) 18%,transparent);color:var(--pos)}}.v-RISK{{background:color-mix(in srgb,var(--neg) 18%,transparent);color:var(--neg)}}
.sum{{font-size:12px;color:var(--soft);max-width:360px;margin-top:4px}}.sum a,.fl a{{color:var(--accent);margin-right:8px;text-decoration:none;font-size:12px}}.fl a{{display:block}}
.veto td{{color:var(--soft);font-size:12.5px}}
.state{{font-size:13px;margin:-6px 0 12px;color:var(--soft)}}.state b{{color:var(--ink)}}
.ai{{display:inline-block;min-width:30px;text-align:center;font:700 12px var(--mono);padding:2px 6px;border-radius:6px;background:var(--line)}}
.ai.up{{background:color-mix(in srgb,var(--pos) 18%,transparent);color:var(--pos)}}.ai.down{{background:color-mix(in srgb,var(--neg) 18%,transparent);color:var(--neg)}}
.newin{{margin-left:6px;font:600 10px -apple-system,sans-serif;color:var(--accent);border:1px solid var(--accent);border-radius:5px;padding:0 4px}}
.warn{{font-size:13px;color:var(--soft);background:var(--card);border:1px solid var(--line);border-left:3px solid var(--neg);border-radius:8px;padding:10px 14px;margin:0 0 6px}}
td small{{display:block;color:var(--soft);font-size:11px;font-family:-apple-system,sans-serif}}.when{{font:600 13px var(--mono);white-space:nowrap}}
h4{{margin:22px 12px 4px;font-size:14px}}
details.more{{margin:14px 6px 10px}}details.more>summary,td details>summary{{cursor:pointer;color:var(--accent);font-size:13px}}
td details>summary{{font-size:12px;color:var(--soft);max-width:300px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.glance{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:10px;margin-top:22px}}
.g{{display:flex;align-items:center;gap:10px;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px;flex-wrap:wrap}}
.gm{{font-weight:700}}.gt{{color:var(--soft);font-size:13px}}.gt b{{color:var(--ink);font-family:var(--mono)}}
th small{{display:block;font-weight:400}}
footer{{margin-top:48px;color:var(--soft);font-size:12.5px;border-top:1px solid var(--line);padding-top:16px}}
@media(max-width:760px){{.picks td:nth-child(6),.picks th:nth-child(6){{display:none}}}}
</style>
<main>
<div class="top"><div><h1>ICARUS <em>일일 판단</em></h1><p class="note">3.0 · AI: Claude · 모의 연구 · {datetime.now().strftime("%Y-%m-%d %H:%M")} 생성</p></div><div>{head}</div></div>
<!--manual--><!--endmanual-->
<section class="glance">{glance}</section>
<h2>오늘의 추천</h2>
<p class="warn">모델 신호이고 투자 조언이 아닙니다. 아래 판정에서 보듯 아직 어떤 전략도 비용 차감 후 시장을 확실히 이긴다는 근거가 없습니다. '과거 승률'은 같은 순위대 종목이 시험 구간에서 실제로 시장을 이긴 비율이라 50% 근처면 동전 던지기 수준입니다. 예정일은 거래소 달력 기준입니다. 임시 휴장과 시점 경과를 확인하세요.</p>
<div class="tabs">{tabs}{picks}</div>
<h2>적용 시장별 판정</h2><div class="cards">{cards}</div>
<details class="more"><summary>연구 상세 · 학습 범위 × 적용 시장</summary>{matrix}
<p class="note">숫자는 시험 구간의 기간당 시장 대비 초과수익(비용 차감). 작은 글씨는 선택 구간 값과 그 칸에서 고른 보유 일수/종목 수. 파란 선이 각 시장에 고정된 전략. 기준선(모멘텀·무작위)은 선택 대상이 아님.</p></details>

<footer>정량 모델이 후보를 고르고, Claude가 각 후보의 공시·뉴스를 직접 검색해 -2~+2로 판단합니다. AI 판단은 실제 검색 결과를 근거로 댈 때만 반영되고, 정량 점수 표준편차의 절반 × 판단만큼 순위를 움직입니다. AI는 과거 시험이 불가능해(이미 결과를 알 수 있음) 실시간 기록으로만 AI 반영과 정량만을 비교합니다. 판단 시점: 각 시장의 마지막 정규장 종가까지 반영 → 다음 시가 매수 → 보유 일수 뒤 시가 매도. 비용: 미국 왕복 0.25%, 한국 0.35%(매도세 0.20% 포함). 통합 적용은 환율을 반영하지 않습니다. 과거 검증은 선택 구간으로만 고르고 시험 구간은 결과만 봅니다.</footer>
</main></html>'''
    from pathlib import Path
    tmp=Path(path).with_suffix('.html.tmp')
    tmp.write_text(html,encoding='utf8')
    tmp.replace(path)
    return path

