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


SHOW=mac.DATA/'show-menu'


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

            self.lines=[item('…') for _ in range(2)]
            item('🖥  ICARUS 화면 열기','openWeb:')
            self.todo=item('→ 준비 마저 하기','act:',arg='setup')
            menu.addItem_(kit.NSMenuItem.separatorItem())
            self.go=item('▶  분석 실행','act:',arg='start')
            self.result=item('📊  결과 보기','act:',arg='result')
            self.auto=item('평일 22:40 자동 실행','toggleAuto:')
            st=sub('⚙︎  설정')
            self.toss=item('토스 키…','act:',st,'toss')
            self.ai_on=item('Claude AI 판단 켜기 / 로그인','act:',st,'claude')
            self.ai_off=item('AI 판단 끄기 (정량만)','act:',st,'ai-off')
            self.ai_n=item('AI 묶음 수…','act:',st,'batches')
            st.addItem_(kit.NSMenuItem.separatorItem())
            self.again=item('저장 자료로 다시 분석','act:',st,'analyze')
            self.log=item('진행 기록 보기','act:',st,'log')
            item('보유 계좌 연결…','act:',st,'account')
            item('SEC 이메일…','act:',st,'sec')
            st.addItem_(kit.NSMenuItem.separatorItem())
            item('수동 실주문 창…','act:',st,'manual')
            item('계좌 연결 해제','act:',st,'account-unlink')
            item('토스 키 삭제…','act:',st,'toss-forget')
            item('설치 기록','openSetup:',st)
            menu.addItem_(kit.NSMenuItem.separatorItem())
            item('종료 (자동 실행은 계속)','finish:')
            self.menu=menu
            self.bar.setMenu_(menu)
            if hasattr(self.bar,'setAutosaveName_'): self.bar.setAutosaveName_('ICARUS')   # keeps a ⌘-dragged position
            try:
                import appserver
                self.web=appserver.App(lambda n:self.performSelectorOnMainThread_withObject_waitUntilDone_('runAction:',n,False))
            except Exception as e:
                self.web=None
                with SETUP.open('a') as f: f.write(f'화면 서버 시작 실패 · {type(e).__name__}: {e}\n')
            SHOW.touch()                     # the person just opened the app: show the menu where they can see it
            self.poker=NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(0.4,self,'poke:',None,True)
            NSRunLoop.mainRunLoop().addTimer_forMode_(self.poker,NSRunLoopCommonModes)
            self.begin()
            self.tick_(None)
            self.timer=NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(2.0,self,'tick:',None,True)
            NSRunLoop.mainRunLoop().addTimer_forMode_(self.timer,NSRunLoopCommonModes)

        def poke_(self,sender):
            """Opening ICARUS again (Dock, Spotlight, Finder) pops the menu at the mouse,
            so it works even when the IC icon is hidden behind the notch."""
            if not SHOW.exists(): return
            try: SHOW.unlink()
            except OSError: return
            self.show()

        def show(self):
            if time.time()-getattr(self,'shown_at',0)<3: return     # one open → one window
            self.shown_at=time.time()
            if self.web:
                import appserver
                appserver.open_window(self.web.url)
            else:                                                   # no screen server: the menu at the mouse
                self.tick_(None)
                kit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
                self.menu.popUpMenuPositioningItem_atLocation_inView_(None,kit.NSEvent.mouseLocation(),None)
            self.shown_at=time.time()

        def openWeb_(self,sender):
            self.shown_at=0;self.show()

        # Opening an app that is already running does not start a second copy: macOS sends it
        # a "reopen" (and activates it). Both pop the menu at the mouse.
        def applicationShouldHandleReopen_hasVisibleWindows_(self,app,flag):
            self.show();return False

        def applicationDidBecomeActive_(self,note):
            self.show()

        def begin(self):
            if READY.exists(): self.firstRun()
            else:
                self.setting='처음 설치 중 · 분석 패키지'
                self.installer=background('-m','pip','install','--disable-pip-version-check',
                                          'numpy','scikit-learn','keyring','exchange-calendars')

        def firstRun(self):
            """Every start: quietly clean up older versions (learned data is kept), then guide what is missing."""
            self.action=background('mac.py','first')

        def tick_(self,sender):
            if self.installer:
                code=self.installer.poll()
                if code is not None:
                    self.installer=None
                    if self.setting.endswith('분석 패키지') and code:
                        self.setting='설치 실패 · 설정 → 설치 기록 확인'
                        progress.notify(self.setting)
                    elif self.setting.endswith('분석 패키지'):
                        self.setting='처음 설치 중 · 예측 모델(Chronos)'
                        self.installer=background('-m','pip','install','--disable-pip-version-check','chronos-forecasting')
                    else:
                        if code: progress.notify('Chronos 설치 실패 · 일부 전략 제외')
                        READY.touch();progress.notify('설치 완료 · 메뉴 막대의 IC를 누르세요')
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
                title,lines=('설치 중' if self.installer else '설치 실패'),[self.setting,'처음 한 번만 설치합니다 (수 분).']
            elif mac.old_running():
                title,lines='이전 버전 분석 중',['이전 버전 작업이 끝나면 정리하고 이어받습니다.','']
            else:
                title=v[0]
                lines=[f'{ICON.get("running" if locked else state,"○")}  {v[0]} · {v[1]}',
                       '    '+(v[2] if locked else v[5])]
            for it,t in zip(self.lines,lines):
                it.setTitle_(t);it.setHidden_(not t)
            missing=[n for n,ok in (('토스 키',has_toss),('Claude',has_ai),('자동 실행',sched=='this')) if not ok]
            self.todo.setTitle_('→ 준비 마저 하기 · '+', '.join(missing))
            self.todo.setHidden_(not missing or not ready)
            busy=locked or not ready or (self.action is not None and self.action.poll() is None)
            mark=ICON['running'] if locked else ('!' if not ready or state=='failed' or not has_toss else '')
            self.bar.button().setTitle_('IC'+mark)
            self.bar.button().setToolTip_('ICARUS · '+title)
            self.go.setEnabled_(not busy and has_toss)
            self.again.setEnabled_(not busy and mac.has_data(mac.DATA))
            self.result.setEnabled_(mac.DASH.exists())
            self.log.setEnabled_(mac.LOG.exists())
            self.auto.setEnabled_(ready and has_toss)
            self.auto.setState_(1 if sched=='this' else 0)
            self.ai_on.setState_(1 if ai.settings()['mode']=='claude' else 0)
            self.ai_off.setState_(1 if ai.settings()['mode']=='off' else 0)
            self.ai_n.setTitle_(f'AI 묶음 수… (지금 {ai.settings()["batches"]})')
            self.toss.setTitle_('토스 키 다시 등록…' if has_toss else '토스 키 등록…')

        def runAction_(self,name):
            if self.action is not None and self.action.poll() is None: return   # one dialog at a time
            self.action=background('mac.py',str(name))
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
            if self.web: self.web.close()
            kit.NSApplication.sharedApplication().terminate_(None)

    app=kit.NSApplication.sharedApplication()
    app.setActivationPolicy_(kit.NSApplicationActivationPolicyAccessory)
    owner=Controller.alloc().init()
    app.setDelegate_(owner)
    owner.prepare()
    app.run()


if __name__=='__main__':
    os.umask(0o077)
    mac.DATA.mkdir(exist_ok=True)
    import fcntl
    one=(mac.DATA/'menubar.lock').open('a')
    try: fcntl.flock(one,fcntl.LOCK_EX|fcntl.LOCK_NB)      # held until this process ends: only one menu bar
    except BlockingIOError:
        SHOW.touch()                                       # the running one pops its menu at the mouse
        sys.exit(0)
    run()
