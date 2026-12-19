import json,os,subprocess,unittest
from unittest.mock import patch
import ai

URL='https://www.sec.gov/report'
def stream(items,urls=(URL,),error=False):
    lines=[dict(type='user',message=dict(content=[dict(type='tool_result',content=' '.join(urls))]))]
    lines.append(dict(type='result',is_error=error,result='Please log in' if error else '',structured_output=dict(items=items)))
    return '\n'.join(json.dumps(x) for x in lines)

class Done:
    def __init__(self,out): self.stdout=out

class ClaudeTests(unittest.TestCase):
    def session(self,limit=2): return ai.Research('/bin/claude',limit)
    def test_links_must_come_from_own_search(self):
        items=[dict(symbol='A',stance=2,confidence=.8,reason='실적',links=[URL]),
               dict(symbol='B',stance=-2,confidence=.9,reason='증자',links=['https://invented.example/x']),
               dict(symbol='Z',stance=2,confidence=.5,reason='후보 아님',links=[URL])]
        with patch('ai.subprocess.run',return_value=Done(stream(items))) as run:
            v=ai.judge('US',[dict(symbol='A',name='a',qty=9),dict(symbol='B')],5,'2026-12-18',self.session(),lambda *a:None)
        self.assertEqual(v['A']['stance'],2);self.assertEqual(v['B']['stance'],0);self.assertNotIn('Z',v)
        cmd=run.call_args.args[0]
        self.assertIn('--allowedTools',cmd);self.assertEqual(cmd[cmd.index('--allowedTools')+1],'WebSearch')
        self.assertNotIn('qty',cmd[2]);self.assertNotIn('9',cmd[2].split('\n')[-1])
    def test_api_key_removed_by_default(self):
        with patch.dict(os.environ,ANTHROPIC_API_KEY='k',ICARUS_USE_API_KEY=''):
            self.assertNotIn('ANTHROPIC_API_KEY',ai.child_env())
        with patch.dict(os.environ,ANTHROPIC_API_KEY='k',ICARUS_USE_API_KEY='1'):
            self.assertIn('ANTHROPIC_API_KEY',ai.child_env())
    def test_login_problem_stops_run(self):
        with patch('ai.subprocess.run',return_value=Done(stream([],error=True))):
            s=self.session();v=ai.judge('US',[dict(symbol='A')],5,'d',s,lambda *a:None)
        self.assertEqual(v,{});self.assertIn('로그인',s.failure)
    def test_limit_and_timeout(self):
        s=self.session(1)
        with patch('ai.subprocess.run',side_effect=subprocess.TimeoutExpired('c',1)):
            ai.judge('US',[dict(symbol=c) for c in 'ABCDEFGH'],5,'d',s,lambda *a:None)
        self.assertEqual(s.calls,1);self.assertIn('시간 초과',s.failure)
    def test_settings_default_is_claude(self):
        with patch('ai.PREFS',ai.Path('/nonexistent/p.json')): self.assertEqual(ai.settings()['mode'],'claude')

if __name__=='__main__': unittest.main()
