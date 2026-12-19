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

if __name__=='__main__': unittest.main()
