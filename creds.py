"""Convenience: keep the Toss client id/secret in the macOS Keychain (never in a file), and schedule a daily run.
On a Linux server there is no Keychain: ICARUS_TOSS_ID / ICARUS_TOSS_SECRET / ICARUS_TOSS_ACCOUNT come from the environment
(server/icarus.env, readable only by its owner) and take precedence when set."""
import getpass,os,subprocess,sys
from pathlib import Path
SERVICE='ICARUS-toss';LABEL='com.icarus.daily'
def _kr():
    try:
        import keyring;return keyring
    except ImportError: return None
def saved():
    i,s=os.environ.get('ICARUS_TOSS_ID','').strip(),os.environ.get('ICARUS_TOSS_SECRET','').strip()
    if i and s: return (i,s)
    k=_kr()
    if not k: return None
    try: i,s=k.get_password(SERVICE,'client_id'),k.get_password(SERVICE,'client_secret')
    except Exception: return None     # e.g. a server keyring backend that is not set up
    return (i,s) if i and s else None
def save():
    k=_kr()
    if not k: sys.exit('keyring 설치 필요: .venv/bin/python -m pip install keyring')
    print('토스 WTS 설정 → Open API의 값을 붙여넣으세요. 맥 키체인에만 저장되고 파일에는 남지 않습니다.')
    i=getpass.getpass('Client ID: ').strip();s=getpass.getpass('Client secret: ').strip()
    if not i or not s: sys.exit('비어 있어 저장하지 않음')
    k.set_password(SERVICE,'client_id',i);k.set_password(SERVICE,'client_secret',s);print('저장 완료 · 삭제는 시작 메뉴 5번')
def forget():
    k=_kr()
    for a in ('client_id','client_secret'):
        try: k.delete_password(SERVICE,a)
        except Exception: pass
    print('키체인에서 삭제함')
def account():
    """The linked accountSeq (kept in the Keychain), or None when holdings are not linked."""
    env=os.environ.get('ICARUS_TOSS_ACCOUNT','').strip()
    if env: return env
    k=_kr()
    try: return k.get_password(SERVICE,'account') if k else None
    except Exception: return None
def link():
    """Pick which Toss account's holdings the daily run may read (read-only)."""
    from broker import accounts
    k=_kr()
    if not k: sys.exit('keyring 설치 필요')
    ids=accounts(auth().key)
    if not ids: sys.exit('조회되는 계좌 없음')
    pick=ids[0] if len(ids)==1 else input(f'보유 종목을 읽을 계좌 번호(accountSeq) {ids}: ').strip()
    if pick not in ids: sys.exit('목록에 없는 값')
    k.set_password(SERVICE,'account',pick)
    print('연결 완료 · 매일 판단 때 이 계좌의 보유 종목을 읽기만 합니다(주문 기능 없음) · 해제는 시작 메뉴 9번')
def unlink():
    k=_kr()
    try: k.delete_password(SERVICE,'account')
    except Exception: pass
    print('보유 종목 연결 해제')
def auth():
    """An Auth from the Keychain, or the interactive login when nothing is saved."""
    from broker import Auth,login
    got=saved()
    if not got and not sys.stdin.isatty():
        sys.exit('로그인 정보 없음 · 서버는 server/icarus.env 에 ICARUS_TOSS_ID·ICARUS_TOSS_SECRET, 맥은 시작 메뉴 4번')
    if not got: return login()
    a=Auth('',*got);a.issue();return a
def plist(hour,minute):
    import os
    here=Path(__file__).resolve().parent;py=here/'.venv'/'bin'/'python';path=os.environ.get('PATH','/usr/bin:/bin')
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>{LABEL}</string>
<key>ProgramArguments</key><array><string>/usr/bin/caffeinate</string><string>-is</string><string>{py}</string><string>{here/'daily.py'}</string><string>--auto</string><string>--quiet</string></array>
<key>EnvironmentVariables</key><dict><key>PATH</key><string>{path}</string></dict>
<key>WorkingDirectory</key><string>{here}</string>
<key>StartCalendarInterval</key><array>{''.join(f'<dict><key>Weekday</key><integer>{d}</integer><key>Hour</key><integer>{hour}</integer><key>Minute</key><integer>{minute}</integer></dict>' for d in range(1,6))}</array>
<key>StandardOutPath</key><string>{here/'daily'/'auto.log'}</string><key>StandardErrorPath</key><string>{here/'daily'/'auto.log'}</string>
</dict></plist>'''
def schedule(on=True,hour=22,minute=40):
    """Weekdays at 22:40 Korean time: after the Korean close, before the US open. The Mac must be awake then."""
    f=Path.home()/'Library'/'LaunchAgents'/f'{LABEL}.plist'
    subprocess.run(['launchctl','unload',str(f)],capture_output=True)
    if not on:
        f.unlink(missing_ok=True);return print('자동 실행 해제')
    if not saved(): sys.exit('먼저 로그인 정보를 키체인에 저장하세요 (시작 메뉴 4번)')
    (Path(__file__).parent/'daily').mkdir(exist_ok=True);f.parent.mkdir(parents=True,exist_ok=True);f.write_text(plist(hour,minute))
    subprocess.run(['launchctl','load',str(f)],check=True)
    print(f'평일 {hour}:{minute:02d} 자동 실행 등록 · 그 시간에 맥이 켜져 있어야 함 · 기록 daily/auto.log')
if __name__=='__main__':
    a=sys.argv[1:2]
    {'save':save,'forget':forget,'link':link,'unlink':unlink,'on':lambda:schedule(True),'off':lambda:schedule(False)}.get(a[0] if a else '',lambda:print('save|forget|on|off'))()
