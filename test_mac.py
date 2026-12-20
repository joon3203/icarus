import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import mac

class MacTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup);root=Path(self.t.name)
        self.new=root/'3.0';(self.new/'daily').mkdir(parents=True)
        old=root/'2.9.2'/'daily';(old/'US').mkdir(parents=True);(old/'US'/'bars.json').write_text('{}')
        (old/'sec_contact.txt').write_text('me@example.com');(root/'2.9.1'/'daily').mkdir(parents=True)
        for p in (patch.object(mac,'BASE',self.new),patch.object(mac,'DATA',self.new/'daily'),patch.object(mac,'tell',lambda *a:None),
                  patch.object(mac,'scheduled',lambda:''),patch.object(mac,'confirm',lambda *a:True)):
            p.start();self.addCleanup(p.stop)
    def test_previous_newest_first(self):
        self.assertEqual([p.name for p in mac.previous()],['2.9.2','2.9.1'])
    def test_migrate_copies_once_and_never_overwrites(self):
        mac.migrate(auto=True)
        self.assertTrue((self.new/'daily'/'US'/'bars.json').exists());self.assertEqual((self.new/'daily'/'sec_contact.txt').read_text(),'me@example.com')
        (self.new/'daily'/'US'/'bars.json').write_text('mine');mac.migrate(auto=True)
        self.assertEqual((self.new/'daily'/'US'/'bars.json').read_text(),'mine')
    def test_every_menu_action_exists(self):
        import re
        used=set(re.findall(r"'act:',\w+,'([a-z-]+)'|arg='([a-z-]+)'",Path('menubar.py').read_text()))
        for pair in used:
            for name in pair:
                if name: self.assertIn(name,mac.ACTIONS)

class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup);root=Path(self.t.name)
        self.home=root/'home';(self.home/'Library'/'LaunchAgents').mkdir(parents=True)
        apps=root/'ICARUS';self.new=apps/'3.0';(self.new/'daily').mkdir(parents=True)
        for v,data in (('2.9',{'US/bars.json':'old','matrix/ledger.json':'[1]'}),('2.9.2',{'US/bars.json':'newer','KR/bars.json':'kr','matrix/ledger.json':'[1,2]','matrix/dashboard.html':'x','sec_contact.txt':'me@example.com'})):
            for rel,text in data.items():
                f=apps/v/'daily'/rel;f.parent.mkdir(parents=True,exist_ok=True);f.write_text(text)
            (apps/v/'.venv').mkdir()
        import plistlib
        (self.home/'Library'/'LaunchAgents'/'com.icarus.daily.plist').write_bytes(plistlib.dumps(dict(Label='com.icarus.daily',ProgramArguments=['py',str(apps/'2.9.2'/'daily.py')])))
        (self.home/'Library'/'LaunchAgents'/'com.other.plist').write_bytes(plistlib.dumps(dict(Label='com.other',ProgramArguments=['x'])))
        self.apps=apps
        for p in (patch.object(mac,'BASE',self.new),patch.object(mac,'DATA',self.new/'daily'),patch.object(mac,'tell',lambda *a:None),
                  patch.object(mac,'_ps',lambda:iter(())),patch.object(mac.subprocess,'run'),patch.object(mac.Path,'home',lambda:self.home),
                  patch.object(mac.creds,'saved',lambda:None)):
            p.start();self.addCleanup(p.stop)
    def test_keeps_learning_removes_the_rest(self):
        mac.cleanup()
        d=self.new/'daily'
        self.assertEqual((d/'US'/'bars.json').read_text(),'newer')          # newest older version wins
        self.assertEqual((d/'KR'/'bars.json').read_text(),'kr')
        self.assertEqual((d/'matrix'/'ledger.json').read_text(),'[1,2]')
        self.assertEqual((d/'sec_contact.txt').read_text(),'me@example.com')
        self.assertEqual((d/'archive'/'2.9'/'matrix'/'ledger.json').read_text(),'[1]')   # every old record archived
        self.assertFalse((d/'archive'/'2.9.2'/'matrix'/'dashboard.html').exists())
        self.assertEqual(sorted(p.name for p in self.apps.iterdir()),['3.0'])           # old versions gone
        agents=sorted(f.name for f in (self.home/'Library'/'LaunchAgents').iterdir())
        self.assertEqual(agents,['com.other.plist'])                                    # only ICARUS schedules removed
    def test_never_overwrites_this_version(self):
        (self.new/'daily'/'US').mkdir(parents=True);(self.new/'daily'/'US'/'bars.json').write_text('mine')
        mac.cleanup()
        self.assertEqual((self.new/'daily'/'US'/'bars.json').read_text(),'mine')
    def test_running_old_version_is_left_alone(self):
        import fcntl
        lock=(self.apps/'2.9.2'/'daily'/'run.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX)
        try: mac.cleanup()
        finally: lock.close()
        self.assertTrue((self.apps/'2.9.2').exists());self.assertTrue((self.apps/'2.9').exists())   # wait: nothing half-done
        self.assertFalse((self.new/'daily'/'US').exists())

if __name__=='__main__': unittest.main()
