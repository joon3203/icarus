"""Local job telemetry. Never record account, ticker, free-form log text or keys."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

_active = None


def notify(message):
    if sys.platform != 'darwin':
        return
    try:
        subprocess.Popen(['/usr/bin/osascript', '-e',
                          'display notification ' + json.dumps(message,ensure_ascii=False) + ' with title "ICARUS"'],
                         stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    except OSError:
        pass


def read(folder):
    try:
        data=json.loads((folder/'status.json').read_text())
        if isinstance(data,dict): return data
    except (ValueError,OSError):
        pass
    return {}


class Job:
    def __init__(self,folder,argv):
        self.folder=folder
        self.data=dict(state='running',started=time.time(),phase='준비',detail='분석 준비 중',
                       mode='방법 연구' if '--research' in argv else '저장 자료' if '--analyze' in argv else '시세 갱신',
                       ai='확인 전',warnings=[],last_ok=read(folder).get('last_ok'))

    def write(self,**changes):
        self.data.update(changes,updated=time.time())
        tmp=self.folder/'status.json.tmp'
        try:
            tmp.write_text(json.dumps(self.data,ensure_ascii=False))
            tmp.replace(self.folder/'status.json')
        except OSError:
            pass

    def __enter__(self):
        global _active
        _active=self
        self.write()
        notify('분석 시작 · '+self.data['mode'])
        return self

    def __exit__(self,kind,error,tb):
        global _active
        _active=None
        if kind:
            reason=self.data.get('reason') or self.data['phase']+' 단계 오류 · 진행 기록 확인'
            self.write(state='failed',phase='실패',detail=reason)
            notify('분석 실패 · '+reason)
        else:
            warn=self.data['warnings']
            phase='일부 완료' if warn else '완료'
            self.write(state='partial' if warn else 'done',phase=phase,
                       detail=' · '.join(warn) if warn else '새 대시보드 저장됨',last_ok=time.time())
            notify('분석 '+phase+' · '+(warn[0] if warn else self.data['ai']))


def stage(phase,detail='',**fields):
    if _active:
        _active.write(phase=phase,detail=detail,**fields)


def warn(message):
    if _active and message not in _active.data['warnings']:
        _active.data['warnings'].append(message)
        _active.write()


def fail(message):
    if _active: _active.write(reason=message)


def elapsed(seconds):
    minutes,seconds=divmod(max(0,int(seconds)),60)
    return f'{minutes//60:02d}:{minutes%60:02d}:{seconds:02d}'


def view(folder,locked,now=None):
    d=read(folder)
    now=time.time() if now is None else now
    state=d.get('state','idle')
    phase=d.get('phase','대기')
    detail=d.get('detail','분석을 시작하면 여기에 진행 상황이 표시됩니다.')
    if locked and state!='running':
        phase,detail,d='준비','백그라운드 분석 시작 중',{'last_ok':d.get('last_ok')}
    elif not locked and state=='running':
        phase,detail='중단','완료 전에 프로세스가 종료됨 · 진행 기록 확인'
    started=d.get('started')
    last=d.get('updated',now)
    at=lambda t:time.strftime('%m/%d %H:%M:%S',time.localtime(t))
    timing='시작 전'
    if started:
        timing=f"{d.get('mode','')} · {at(started)} 시작 · {elapsed((now if locked else last)-started)}"
    update='최근 진행 '+at(last) if started else '아직 실행 기록 없음'
    if locked and started and now-last>=300:
        update+=' · 5분 이상 진행 갱신 없음'
    stamp=d.get('last_ok')
    last_ok='마지막 결과 '+at(stamp) if stamp else '이번 버전의 완료 기록 없음'
    return [phase,detail,timing,update,'AI · '+d.get('ai','대기'),last_ok]
