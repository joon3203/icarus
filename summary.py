"""Pool live paper sessions. Different frozen conditions are never mixed; unfinished trades are shown."""
from pathlib import Path
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo
from core import stats,CONFIG,CONFIG_ID,COSTS
from monitor import gate
import json,random,sys

def load(folder):
    runs=defaultdict(lambda:dict(sig={},end={},days=set(),errors=0))
    for path in sorted(Path(folder).glob('paper-*.jsonl')):
        cid=None
        for line in path.read_text(encoding='utf8').splitlines():
            try: p=json.loads(line)
            except ValueError: continue
            if p['event']=='config': cid=p['id']
            elif p['event']=='error': runs[cid]['errors']+=1
            elif p['event']=='signal':
                for d in p['delays']: runs[cid]['sig'][path.name,p['id'],d]=p
            elif p['event']=='end': runs[cid]['end'][path.name,p['id'],p['delay']]=p
    return runs
def day(t): return datetime.fromtimestamp(t,ZoneInfo('America/New_York')).date().isoformat()
def interval(rows,f,n=2000):
    """95% range from resampling whole trading days, since trades within a day move together."""
    by=defaultdict(list)
    for r in rows: by[day(r['t'])].append(r)
    if len(by)<5: return None
    rng,keys,v=random.Random(18),list(by),[]
    for _ in range(n): v.append(f([r for _ in keys for r in by[rng.choice(keys)]]))
    v.sort()
    return [round(v[int(n*.025)],3),round(v[int(n*.975)],3)]
def report(run):
    out=[]
    for g in sorted({p['group'] for p in run['sig'].values()}):
        for d in CONFIG['delays']:
            keys=[k for k,p in run['sig'].items() if p['group']==g and k[2]==d]
            rows=[run['end'][k] for k in keys if k in run['end']]
            # a signal with no end line is unresolved; whether it had filled is unknown, so it counts as open
            s=stats(rows,open_=len(keys)-len(rows))
            done=[r for r in rows if r['status']=='완료']
            out.append(dict(s,group=g,delay=d,signals=len(keys),days=len({day(r['t']) for r in done}),
                costs={str(c):stats(rows,cost=c)['mean'] for c in COSTS},
                win_ci=interval(done,lambda x:100*sum(r['net']>0 for r in x)/len(x)),
                mean_ci=interval(done,lambda x:sum(r['net'] for r in x)/len(x)),
                sessions={k:stats([r for r in rows if r.get('session')==k])['n'] for k in {r.get('session') for r in rows}}))
    return out
if __name__=='__main__':
    runs=load(sys.argv[1] if len(sys.argv)>1 else Path(__file__).with_name('logs'))
    if not runs: print('토스 모의 기록 없음 · 합성 시세는 제외')
    for cid,run in runs.items():
        print('\n조건',cid,'(현재)' if cid==CONFIG_ID else '(이전 조건, 합산 안 함)','엔진 오류',run['errors'])
        for r in report(run):
            if r['group']=='online' and r['delay']==CONFIG['primary']: print('>>',gate(r,r['days']))
            print(f"{r['group']:7}지연 {r['delay']}초 신호 {r['signals']} 완료 {r['n']} 미체결 {r['unfilled']} 미청산 {r['open']} 승률 {r['pct']}% 최악 {r['worst']}% 평균 {r['mean']}% 손익 ${r['usd']}",
                '비용별 평균',r['costs'],'95% 구간 승률',r['win_ci'] or '5거래일 필요','평균',r['mean_ci'] or '-',r['sessions'])
