"""Actions behind the menu-bar app. Each runs as its own process (`python mac.py ACTION`), so a dialog never blocks
the menu bar. Daily jobs never import the order server."""
import fcntl
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

import ai
import creds

VERSION='3.0'
BASE=Path(__file__).resolve().parent
DATA=BASE/'daily'
LOG=DATA/'auto.log'
PLIST=Path.home()/'Library'/'LaunchAgents'/(creds.LABEL+'.plist')
DASH=DATA/'matrix'/'dashboard.html'


# ---------- macOS dialogs ----------
def script(source,*args):
    p=subprocess.run(['/usr/bin/osascript','-',*args],input='on run argv\n'+source+'\nend run',text=True,capture_output=True)
    if p.returncode:
        if '-128' in p.stderr: return ''          # the person pressed Cancel
        raise RuntimeError('macOS dialog')
    return p.stdout.strip()


def tell(message):
    script(f'display dialog (item 1 of argv) with title "ICARUS {VERSION}" buttons {{"확인"}} default button 1',message)


def confirm(message,yes):
    return script(f'display dialog (item 1 of argv) with title "ICARUS {VERSION}" buttons {{"취소", item 2 of argv}} default button 2\n'
                  'return button returned of result',message,yes)==yes


def ask(title,hidden=True,default=''):
    return script(f'return text returned of (display dialog (item 1 of argv) with title "ICARUS {VERSION}" default answer (item 2 of argv)'+
                  (' with hidden answer' if hidden else '')+')',title,default)


def choose(title,options):
    return script(f'''set opts to items 2 thru -1 of argv
set picked to choose from list opts with title "ICARUS {VERSION}" with prompt (item 1 of argv) OK button name "선택" cancel button name "닫기"
if picked is false then return ""
return item 1 of picked''',title,*options)


def open_result():
    """The live screen when the menu bar app is running, else the saved file."""
    try:
        url=(DATA/'app.url').read_text().strip()
        import appserver;return appserver.open_window(url)
    except OSError: open_file(DASH)


def open_file(p):
    if p.exists(): subprocess.run(['/usr/bin/open',str(p)],check=True)
    else: tell('아직 결과가 없습니다. 먼저 "지금 분석"을 실행하세요.')


# ---------- state ----------
def _locked(path):
    if not path.exists(): return False
    try:
        with path.open('r') as f:
            try: fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError: return True
    except OSError: return False
    return False


def previous():
    """Older ICARUS versions installed next to this one, newest first."""
    def key(p):
        try: return tuple(int(x) for x in p.name.split('.'))
        except ValueError: return ()
    return sorted([p for p in BASE.parent.iterdir() if p.is_dir() and p.name!=BASE.name and key(p)],key=key,reverse=True) if BASE.parent.exists() else []


def old_running():
    return any(_locked(p/'daily'/'run.lock') for p in previous())


def running():
    if old_running(): return True
    DATA.mkdir(exist_ok=True)
    with (DATA/'run.lock').open('a') as f:
        try: fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: return True
    return False


def scheduled():
    """'this' when the weekday run points at this version, 'old' when at another version, '' when none."""
    if not PLIST.exists(): return ''
    try: return 'this' if str(BASE/'daily.py') in plistlib.loads(PLIST.read_bytes())['ProgramArguments'] else 'old'
    except Exception: return 'old'


def has_data(folder):
    return any((folder/n/'bars.json').is_file() for n in ('US','KR'))


# ---------- actions ----------
def start(flags):
    if running(): return tell('이미 분석 중입니다. 메뉴 막대에서 진행 상황을 확인하세요.')
    if '--auto' in flags and not creds.saved(): return tell('먼저 [설정 → 토스 키 등록]을 해주세요.')
    if ai.settings()['mode']=='claude' and not ai.find_claude():
        if not confirm('Claude Code가 없어서 AI 판단 없이 정량 판단만 합니다. 계속할까요?\n(설정 → Claude 연결에서 설치 방법 안내)','정량만 진행'): return
    DATA.mkdir(exist_ok=True)
    with LOG.open('ab') as out:
        subprocess.Popen(['/usr/bin/caffeinate','-is',sys.executable,str(BASE/'daily.py'),*flags,'--quiet'],
                         cwd=BASE,stdin=subprocess.DEVNULL,stdout=out,stderr=out,start_new_session=True)


def research():
    if running(): return tell('분석이나 연구가 이미 진행 중입니다.')
    if not has_data(DATA): return tell('먼저 분석을 한 번 실행해 시세를 받아 주세요.')
    if not confirm('여러 방법을 과거 데이터로 겨루는 연구를 시작할까요? 맥에서 10~30분 정도 걸리고, 합격한 방법이 나오면 앱에 자동으로 적용됩니다.','시작'): return
    DATA.mkdir(exist_ok=True)
    with LOG.open('ab') as out:
        subprocess.Popen(['/usr/bin/caffeinate','-is',sys.executable,str(BASE/'research.py')],
                         cwd=BASE,stdin=subprocess.DEVNULL,stdout=out,stderr=out,start_new_session=True)


def toss():
    ident=ask('토스증권 WTS → 설정 → Open API 의 Client ID')
    if not ident: return
    secret=ask('Client Secret')
    if not secret: return
    k=creds._kr()
    creds.unlink()
    k.set_password(creds.SERVICE,'client_id',ident.strip())
    k.set_password(creds.SERVICE,'client_secret',secret.strip())
    tell('토스 키를 키체인에 저장했습니다.\n토스 Open API의 허용 IP에 지금 인터넷 IP가 등록돼 있어야 시세를 받을 수 있습니다.')


def toss_forget():
    if not confirm('토스 키·계좌 연결·자동 실행을 모두 지웁니다.','모두 삭제'): return
    if scheduled()=='this': creds.schedule(False)
    creds.unlink();creds.forget()
    tell('삭제했습니다.')


def account():
    import toss
    if not creds.saved(): return tell('먼저 토스 키를 등록하세요.')
    ids=toss.accounts(creds.auth().key)
    if not ids: return tell('조회되는 계좌가 없습니다.')
    labels=[f'{i+1} · 계좌 끝자리 {v[-4:]}' for i,v in enumerate(ids)]
    label=labels[0] if len(labels)==1 else choose('보유 종목을 읽을 계좌 (읽기 전용)',labels)
    if label:
        creds._kr().set_password(creds.SERVICE,'account',ids[labels.index(label)])
        tell('연결했습니다. 다음 분석부터 보유 종목 신호가 나옵니다.')


def account_unlink():
    creds.unlink();tell('계좌 연결을 해제했습니다.')


def sec():
    cur=(DATA/'sec_contact.txt').read_text().strip() if (DATA/'sec_contact.txt').exists() else ''
    mail=ask('SEC 공시를 받을 때 밝힐 이메일 (미국 규정상 필요)',False,cur)
    if not mail: return
    if mail.isascii() and '@' in mail and ' ' not in mail:
        DATA.mkdir(exist_ok=True);(DATA/'sec_contact.txt').write_text(mail.strip());tell('저장했습니다.')
    else: tell('이메일 형식이 아닙니다. 한/영 키를 확인하세요.')


def claude():
    """Turn Claude judgment on. Login happens once in Terminal with the person's own Claude account."""
    exe=ai.find_claude()
    if not exe:
        if confirm('Claude Code가 설치되어 있지 않습니다.\n터미널을 열어 설치 명령을 실행할까요?\n\nnpm install -g @anthropic-ai/claude-code\n\n(Node.js가 필요합니다. 설치 후 터미널에서 claude 를 한 번 실행해 로그인하세요.)','터미널 열기'):
            script('tell application "Terminal"\nactivate\ndo script "npm install -g @anthropic-ai/claude-code && claude"\nend tell')
        return
    ai.update(mode='claude')
    if confirm('Claude AI 판단을 켰습니다.\n처음이거나 로그인이 풀렸다면 터미널에서 로그인해야 합니다. 터미널을 열까요?','로그인 열기'):
        script('tell application "Terminal"\nactivate\ndo script (quoted form of (item 1 of argv))\nend tell',exe)


def ai_off():
    ai.update(mode='off');tell('AI 판단을 껐습니다. 정량 판단만 합니다.')


def batches():
    v=ask('한 번 분석할 때 Claude에 보내는 최대 묶음 수 (0~30, 기본 12).\n한 묶음은 최대 6종목이고 Claude 사용량에서 차감됩니다.',False,str(ai.settings()['batches']))
    if v.isdigit() and int(v)<=30: ai.update(batches=int(v));tell(f'다음 분석부터 최대 {int(v)}묶음')
    elif v: tell('0~30 사이 정수를 입력하세요.')


def schedule(on):
    if on and not creds.saved(): return tell('먼저 토스 키를 등록하세요.')
    creds.schedule(on)
    tell('평일 22:40(맥 시각)에 자동으로 분석합니다. 그 시간에 맥이 켜져 있어야 합니다.' if on else '자동 실행을 껐습니다.')


def migrate(auto=False):
    """Copy price history and records from the newest older version (or a chosen folder). Never overwrites."""
    if running(): return tell('현재 분석이 끝난 뒤 가져오세요.')
    names=('US','KR','matrix','sec_contact.txt','preferences.json')
    if any((DATA/n).exists() for n in ('US','KR','matrix')):
        return None if auto else tell('이미 자료가 있어서 덮어쓰지 않습니다.')
    src=next((p/'daily' for p in previous() if has_data(p/'daily')),None)
    if auto:
        if not src or not confirm(f'이전 버전({src.parent.name})의 시세와 기록을 가져올까요?\n처음부터 다시 받으면 몇 시간 걸립니다.','가져오기'): return
    else:
        if not src or not confirm(f'이전 버전({src.parent.name})의 자료를 가져올까요?','가져오기'):
            choice=script('return POSIX path of (choose folder with prompt "기존 ICARUS의 daily 폴더를 선택하세요")')
            if not choice: return
            src=Path(choice)
    if src.resolve()==DATA.resolve() or not has_data(src): return tell('그 폴더에서 시세 파일을 찾지 못했습니다.')
    DATA.mkdir(exist_ok=True)
    for name in names:
        path=src/name
        if path.is_symlink() or (DATA/name).exists(): continue
        if path.is_dir(): shutil.copytree(path,DATA/name,ignore=lambda root,files:[s for s in files if (Path(root)/s).is_symlink()])
        elif path.is_file(): shutil.copy2(path,DATA/name)
    if scheduled()=='old' and confirm('이전 버전의 자동 실행 예약이 남아 있습니다. 이 버전으로 바꿀까요?','바꾸기'):
        if creds.saved(): creds.schedule(True)
    tell('가져왔습니다. "저장 자료로 다시 분석"을 누르면 결과가 갱신됩니다.')


def manual_window():
    import manual,threading,webbrowser
    if not confirm('실제 계좌로 주문할 수 있는 창을 엽니다. 주문은 화면에서 한 번 더 확인해야 전송됩니다.','열기'): return
    page=DASH.read_text() if DASH.exists() else '<p>일일 판단 후 결과가 표시됩니다.</p>'
    srv,url=manual.server(manual.connect(),page)
    with srv:
        thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
        try:
            webbrowser.open(url)
            script('''with timeout of 3600 seconds
display dialog "수동 주문 창이 열려 있습니다. 다 쓰면 아래 버튼으로 닫으세요. 최대 1시간 뒤 자동으로 닫힙니다." with title "ICARUS" buttons {"주문 창 닫기"}
end timeout''')
        finally:
            srv.shutdown();thread.join()


# ---------- automatic cleanup of older versions (learned data is kept) ----------
DATA_NAMES=('US','KR','matrix','sec_contact.txt','preferences.json')


def _ps():
    out=subprocess.run(['/bin/ps','-axo','pid=,ppid=,command='],capture_output=True,text=True).stdout
    for line in out.splitlines():
        parts=line.split(None,2)
        if len(parts)==3 and parts[0].isdigit() and parts[1].isdigit(): yield int(parts[0]),int(parts[1]),parts[2]


def _cwd(pid):
    exe='/usr/sbin/lsof' if os.path.exists('/usr/sbin/lsof') else shutil.which('lsof')
    if not exe: return ''
    r=subprocess.run([exe,'-a','-p',str(pid),'-d','cwd','-Fn'],capture_output=True,text=True).stdout
    return next((l[1:] for l in r.splitlines() if l.startswith('n')),'')


def old_processes():
    """Menu bars and daily runs that belong to other ICARUS versions. Never this version, never this process tree."""
    mine={os.getpid(),os.getppid()}
    table={pid:(ppid,cmd) for pid,ppid,cmd in _ps()}
    found=[]
    for pid,(ppid,cmd) in table.items():
        if pid in mine: continue
        if 'daily.py' in cmd and '/ICARUS' in cmd and str(BASE) not in cmd: found.append(pid)
        elif cmd.endswith('menubar.py') or cmd.endswith('app.py'):
            where=_cwd(pid)
            if where and where!=str(BASE) and ('/ICARUS' in where):
                # an old launcher shell waits on this menu bar and would report its exit as a failure: stop it first
                parent=table.get(ppid,(0,''))[1]
                if parent.rstrip().endswith('Contents/MacOS/ICARUS'): found.insert(0,-ppid)
                found.append(pid)
    return found


def old_agents():
    """LaunchAgent files whose daily run points anywhere but this version."""
    out=[]
    for f in (Path.home()/'Library'/'LaunchAgents').glob('*.plist'):
        try: d=plistlib.loads(f.read_bytes())
        except Exception: continue
        args=' '.join(map(str,d.get('ProgramArguments',[])))
        if ('icarus' in str(d.get('Label','')).lower() or 'ICARUS' in args) and 'daily.py' in args and str(BASE/'daily.py') not in args:
            out.append(f)
    return out


def cleanup():
    """Stop and remove everything older versions left behind, keep their learned data. Runs on every start; quiet."""
    import signal,time
    olds=previous()
    if any(_locked(p/'daily'/'run.lock') for p in olds): return print('이전 버전 분석 중 · 정리는 다음 실행 때',flush=True)
    killed=0
    for pid in old_processes():
        try:
            if pid<0: os.kill(-pid,signal.SIGKILL)          # old launcher shell: no chance to show a dialog
            else: os.kill(pid,signal.SIGTERM);killed+=1
        except OSError: pass
    had_schedule=False
    for f in old_agents():
        subprocess.run(['launchctl','unload',str(f)],capture_output=True)
        f.unlink(missing_ok=True);had_schedule=True
    DATA.mkdir(exist_ok=True)
    copied=[]
    for name in DATA_NAMES:                    # newest older version that has it; never overwrite what 3.x already has
        if (DATA/name).exists(): continue
        src=next((p/'daily'/name for p in olds if (p/'daily'/name).exists() and not (p/'daily'/name).is_symlink()),None)
        if not src: continue
        if src.is_dir(): shutil.copytree(src,DATA/name,ignore=lambda root,files:[f for f in files if (Path(root)/f).is_symlink()])
        else: shutil.copy2(src,DATA/name)
        copied.append(name)
    removed=[]
    for p in olds:
        if (p/'daily'/'matrix').is_dir():      # keep every old live record too (a few KB): daily/archive/<version>/
            dest=DATA/'archive'/p.name/'matrix';dest.parent.mkdir(parents=True,exist_ok=True)
            if not dest.exists(): shutil.copytree(p/'daily'/'matrix',dest,ignore=shutil.ignore_patterns('*.html'))
        time.sleep(.2)
        shutil.rmtree(p,ignore_errors=True)
        if not p.exists(): removed.append(p.name)
    if had_schedule and creds.saved() and scheduled()!='this':
        try: creds.schedule(True)
        except (Exception,SystemExit): pass
    msg=[]
    if removed: msg.append('이전 버전 정리 '+', '.join(removed))
    if copied: msg.append('학습 자료 이어받음')
    if killed: msg.append(f'옛 백그라운드 {killed}개 종료')
    if msg:
        print('정리:',' · '.join(msg),'· 복사',copied,flush=True)
        import progress;progress.notify(' · '.join(msg))


def setup():
    """First-run guide: only asks for what is missing, then offers the first analysis."""
    if not creds.saved():
        if not confirm('처음 설정을 시작합니다.\n① 토스 Open API 키 → ② 자동 실행 → ③ 첫 분석','시작'): return
        toss()
        if not creds.saved(): return
    if ai.settings()['mode']=='claude' and not ai.find_claude():
        if confirm('Claude Code가 없어서 AI 판단 없이 정량 판단만 합니다.\nClaude를 지금 연결할까요? (나중에 설정에서 해도 됩니다)','연결'): claude()
    if scheduled()!='this' and confirm('평일 22:40에 자동으로 분석할까요? (그 시간에 맥이 켜져 있어야 합니다)','켜기'):
        creds.schedule(True)
    if not DASH.exists() and confirm('지금 첫 분석을 시작할까요? 시세를 처음 받으면 오래 걸립니다.','시작'):
        start(['--auto'])


ACTIONS={'start':lambda:start(['--auto']),'analyze':lambda:start(['--analyze']),'toss':toss,'toss-forget':toss_forget,
         'account':account,'account-unlink':account_unlink,'sec':sec,'claude':claude,'ai-off':ai_off,'batches':batches,
         'schedule-on':lambda:schedule(True),'schedule-off':lambda:schedule(False),'migrate':migrate,
         'migrate-auto':lambda:migrate(True),'cleanup':cleanup,'setup':setup,'first':lambda:(cleanup(),None if creds.saved() else setup()),'manual':manual_window,'research':research,'result':open_result,'log':lambda:open_file(LOG)}


if __name__=='__main__':
    os.umask(0o077)
    DATA.mkdir(exist_ok=True)
    name=sys.argv[1] if sys.argv[1:] else ''
    if name not in ACTIONS: sys.exit('사용법: mac.py '+'|'.join(ACTIONS))
    try: ACTIONS[name]()
    except (Exception,SystemExit) as error:
        if isinstance(error,SystemExit) and not error.code: raise
        tell('실패 · '+(str(error.code) if isinstance(error,SystemExit) else type(error).__name__)+'\n키체인 접근 허용, 토스 키, 허용 IP를 확인하세요.')
