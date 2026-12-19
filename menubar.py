"""macOS menu bar: the whole app lives here. Status on top, the three things you do daily next, settings in submenus.
Workers and dialogs run as separate processes so the menu never freezes."""
import os
import subprocess
import sys
import time
from pathlib import Path

import ai
import creds
import mac
import progress

ROOT=Path(__file__).resolve().parent
READY=ROOT/'.packages-ok'
SETUP=mac.DATA/'setup.log'
ICON={'running':'◐','done':'●','partial':'◑','failed':'✕','idle':'○'}


def background(*args):
    mac.DATA.mkdir(exist_ok=True)
    with SETUP.open('ab') as log:
        return subprocess.Popen([sys.executable,*args],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)


def readiness():
    """(toss key saved, Claude usable, schedule state). Keychain reads are cached by the caller."""
    s=ai.settings()
    return bool(creds.saved()),(s['mode']=='claude' and bool(ai.find_claude())),mac.scheduled()


def run():
    import AppKit as kit
    from Foundation import NSObject, NSTimer, NSRunLoop, NSRunLoopCommonModes

    class Controller(NSObject):
        def prepare(self):
            self.installer=None
            self.setting=''
            self.action=None
            self.ready_at=0
            self.ready=(False,False,'')
            self.bar=kit.NSStatusBar.systemStatusBar().statusItemWithLength_(kit.NSVariableStatusItemLength)
            menu=kit.NSMenu.alloc().init();menu.setAutoenablesItems_(False)

            def item(title,sel=None,parent=menu,arg=None):
                it=kit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title,sel,'')
                it.setTarget_(self);it.setEnabled_(sel is not None)
                if arg: it.setRepresentedObject_(arg)
                parent.addItem_(it);return it

            def sub(title):
                head=item(title,'noop:');sm=kit.NSMenu.alloc().init();sm.setAutoenablesItems_(False);head.setSubmenu_(sm);return sm

            self.lines=[item('…') for _ in range(3)]
            self.checks=item('…')
            menu.addItem_(kit.NSMenuItem.separatorItem())
            self.go=item('▶  지금 분석 (시세 받고 판단)','act:',arg='start')
            self.again=item('↻  저장 자료로 다시 분석','act:',arg='analyze')
            self.result=item('📊  결과 보기','act:',arg='result')
            self.log=item('📄  진행 기록','act:',arg='log')
            menu.addItem_(kit.NSMenuItem.separatorItem())
            self.auto=item('평일 22:40 자동 분석','toggleAuto:')
            ai_menu=sub('AI 판단')
            self.ai_on=item('Claude 사용 (로그인 확인)','act:',ai_menu,'claude')
            self.ai_off=item('끄기 · 정량만','act:',ai_menu,'ai-off')
            ai_menu.addItem_(kit.NSMenuItem.separatorItem())
            self.ai_n=item('한 번에 보낼 묶음 수…','act:',ai_menu,'batches')
            st=sub('설정')
            self.toss=item('토스 키 등록…','act:',st,'toss')
            item('보유 계좌 연결…','act:',st,'account')
            item('SEC 이메일…','act:',st,'sec')
            item('이전 버전 자료 가져오기…','act:',st,'migrate')
            st.addItem_(kit.NSMenuItem.separatorItem())
            item('계좌 연결 해제','act:',st,'account-unlink')
            item('토스 키 삭제…','act:',st,'toss-forget')
            adv=sub('고급')
            item('수동 실주문 창 열기…','act:',adv,'manual')
            item('설치 기록 열기','openSetup:',adv)
            menu.addItem_(kit.NSMenuItem.separatorItem())
            item('메뉴 막대 닫기 (분석·예약은 계속)','finish:')
            self.menu=menu
            self.bar.setMenu_(menu)
            self.begin()
            self.tick_(None)
            self.timer=NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(2.0,self,'tick:',None,True)
            NSRunLoop.mainRunLoop().addTimer_forMode_(self.timer,NSRunLoopCommonModes)

        def begin(self):
            if READY.exists(): self.firstRun()
            else:
                self.setting='처음 설치 중 · 분석 패키지'
                self.installer=background('-m','pip','install','--disable-pip-version-check',
                                          'numpy','scikit-learn','keyring','exchange-calendars')

        def firstRun(self):
            """After install: bring old data over once, then point at the one thing still missing."""
            if not mac.has_data(mac.DATA) and mac.previous() and not mac.running():
                self.action=background('mac.py','migrate-auto')

        def tick_(self,sender):
            if self.installer:
                code=self.installer.poll()
                if code is not None:
                    self.installer=None
                    if self.setting.endswith('분석 패키지') and code:
                        self.setting='설치 실패 · 고급 → 설치 기록 확인'
                        progress.notify(self.setting)
                    elif self.setting.endswith('분석 패키지'):
                        self.setting='처음 설치 중 · 예측 모델(Chronos)'
                        self.installer=background('-m','pip','install','--disable-pip-version-check','chronos-forecasting')
                    else:
                        if code: progress.notify('Chronos 설치 실패 · 일부 전략 제외')
                        READY.touch();progress.notify('설치 완료 · 메뉴 막대의 ICARUS를 누르세요')
                        self.firstRun()
            ready=READY.exists()
            locked=mac.running()
            if time.time()-self.ready_at>20 or sender is None:
                try: self.ready=readiness()
                except Exception: pass
                self.ready_at=time.time()
            has_toss,has_ai,sched=self.ready
            state=progress.read(mac.DATA).get('state','idle')
            v=progress.view(mac.DATA,locked)       # [phase, detail, timing, update, ai, last_ok]
            if not ready:
                title,lines=('설치 중' if self.installer else '설치 실패'),[self.setting,'처음 한 번만 설치합니다 (수 분).','']
            elif mac.old_running():
                title,lines='이전 버전 분석 중',['이전 버전 작업이 끝나면 이 버전을 쓸 수 있습니다.','','']
            else:
                title=v[0]
                lines=[f'{ICON.get("running" if locked else state,"○")}  {v[0]} · {v[1]}',
                       '    '+(v[2] if locked else v[5]),
                       '    '+v[4] if locked else '']
            for it,t in zip(self.lines,lines):
                it.setTitle_(t);it.setHidden_(not t)
            ok=lambda b:'✓' if b else '✗'
            todo='먼저: 설정 → 토스 키 등록' if not has_toss else 'AI 꺼짐 · AI 판단 → Claude 사용' if not has_ai else ''
            self.checks.setTitle_(f'    토스 키 {ok(has_toss)}   Claude {ok(has_ai)}   자동 {ok(sched=="this")}'+(f'   →  {todo}' if todo else ''))
            busy=locked or not ready or (self.action is not None and self.action.poll() is None)
            # short on purpose: on a MacBook with a notch, long menu-bar titles get hidden behind it
            mark=ICON['running'] if locked else ('!' if not ready or state=='failed' or not has_toss else '')
            self.bar.button().setTitle_('IC'+mark)
            self.bar.button().setToolTip_('ICARUS · '+title)
            self.go.setEnabled_(not busy and has_toss)
            self.again.setEnabled_(not busy and mac.has_data(mac.DATA))
            self.result.setEnabled_(mac.DASH.exists())
            self.log.setEnabled_(mac.LOG.exists())
            self.auto.setEnabled_(ready and has_toss)
            self.auto.setState_(1 if sched=='this' else 0)
            self.auto.setTitle_('평일 22:40 자동 분석'+(' · 이전 버전 예약 있음' if sched=='old' else ''))
            self.ai_on.setState_(1 if ai.settings()['mode']=='claude' else 0)
            self.ai_off.setState_(1 if ai.settings()['mode']=='off' else 0)
            self.ai_n.setTitle_(f'한 번에 보낼 묶음 수… (지금 {ai.settings()["batches"]})')
            self.toss.setTitle_('토스 키 다시 등록…' if has_toss else '토스 키 등록…  ← 처음 할 일')

        def runAction_(self,name):
            if self.action is not None and self.action.poll() is None: return   # one dialog at a time
            self.action=background('mac.py',name)
            self.ready_at=0

        def act_(self,sender):
            self.runAction_(str(sender.representedObject()))

        def toggleAuto_(self,sender):
            self.runAction_('schedule-off' if self.ready[2]=='this' else 'schedule-on')

        def openSetup_(self,sender):
            subprocess.run(['/usr/bin/open',str(SETUP)]) if SETUP.exists() else None

        def noop_(self,sender): pass

        def finish_(self,sender):
            if self.installer: return progress.notify('설치가 끝난 뒤 닫으세요.')
            kit.NSApplication.sharedApplication().terminate_(None)

    app=kit.NSApplication.sharedApplication()
    app.setActivationPolicy_(kit.NSApplicationActivationPolicyAccessory)
    owner=Controller.alloc().init()
    owner.prepare()
    app.run()


if __name__=='__main__':
    os.umask(0o077)
    mac.DATA.mkdir(exist_ok=True)
    import fcntl
    one=(mac.DATA/'menubar.lock').open('a')
    try: fcntl.flock(one,fcntl.LOCK_EX|fcntl.LOCK_NB)      # held until this process ends: only one menu bar
    except BlockingIOError:
        progress.notify('이미 실행 중 · 화면 위 메뉴 막대의 IC를 누르세요')
        sys.exit(0)
    run()
