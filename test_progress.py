import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import daily
import progress


class ProgressTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        p=patch('progress.notify')
        self.notification=p.start()
        self.addCleanup(p.stop)

    def test_finish(self):
        with progress.Job(self.root,['--analyze']):
            progress.stage('미국 시세','500 / 5,000종목')
            self.assertEqual(progress.view(self.root,True)[0],'미국 시세')
            self.assertIn('500 /',progress.view(self.root,True)[1])
        self.assertEqual(progress.view(self.root,False)[0],'완료')
        self.assertEqual(self.notification.call_count,2)

    def test_crash(self):
        with progress.Job(self.root,[]):
            progress.stage('종목 평가')
            self.assertEqual(progress.view(self.root,False)[0],'중단')
            now=progress.read(self.root)['updated']+305
            self.assertIn('5분',progress.view(self.root,True,now)[3])

    def test_private_failure(self):
        with progress.Job(self.root,[]): pass
        when=progress.read(self.root)['last_ok']
        with self.assertRaises(SystemExit),progress.Job(self.root,[]):
            progress.stage('인증')
            raise SystemExit('secret-key')
        self.assertEqual(progress.view(self.root,False)[0],'실패')
        self.assertNotIn('secret-key',(self.root/'status.json').read_text())
        self.assertEqual(progress.read(self.root)['last_ok'],when)

    def test_partial(self):
        with progress.Job(self.root,[]):
            progress.warn('AI 미연결')
            progress.warn('AI 미연결')
        self.assertEqual(progress.view(self.root,False)[:2],['일부 완료','AI 미연결'])

    def test_empty(self):
        with patch.object(daily,'DIR',self.root),self.assertRaises(SystemExit):
            daily.guarded(['--analyze','--quiet'])
        self.assertEqual(progress.read(self.root)['state'],'failed')

    def test_interrupted_write(self):
        (self.root/'status.json').write_text('{')
        self.assertEqual(progress.view(self.root,False)[0],'대기')
        self.assertEqual(progress.view(self.root,True)[0],'준비')

    def test_clock(self):
        self.assertEqual(progress.elapsed(3662),'01:01:02')

    def test_previous_job(self):
        import mac,fcntl
        old=self.root/'2.9.1'/'daily'
        old.mkdir(parents=True)
        with patch.object(mac,'BASE',self.root/'2.9.2'):
            with (old/'run.lock').open('w') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                self.assertTrue(mac.old_running())
            self.assertFalse(mac.old_running())
