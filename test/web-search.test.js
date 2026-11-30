import {test} from 'node:test';
import {execFileSync} from 'node:child_process';
import {mkdtempSync, rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join, resolve} from 'node:path';

test('web search bridge parses results and exchanges MCP requests privately', {skip: process.platform === 'win32'}, () => {
  const dir = mkdtempSync(join(tmpdir(), 'science-web-search-'));
  try {
    execFileSync('python3', ['-c', String.raw`
import importlib.util,json,os,pathlib,threading,time
s=importlib.util.spec_from_file_location('bridge',os.environ['BRIDGE']);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
p=m.Results();p.feed('''<a class="result-link" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2F">Test &amp; title</a><td class="result-snippet">A <b>small</b> snippet</td>''')
assert p.items == [{'title':'Test & title','url':'https://example.org/','snippet':'A small snippet'}]
assert not m.valid_query(' ') and not m.valid_query('x'*501)
from unittest.mock import patch
key=m.BOX/'key';key.write_text('fixture');key.chmod(0o600)
os.environ['SCIENCE_SEARCH_PROVIDER']='302-metaso';os.environ['SCIENCE_SEARCH_KEY_FILE']=str(key)
class Fake:
 def __enter__(self): return self
 def __exit__(self,*args): pass
 def read(self,n): return b'{"webpages":[{"title":"Title","link":"https://example.org","snippet":"text"}]}'
with patch('urllib.request.urlopen',return_value=Fake()) as f:
 result=m.search('a query');assert result['source']=='302.AI Metaso' and result['results'][0]['snippet']=='text'
 assert f.call_args.args[0].get_header('Authorization')=='Bearer fixture'
os.environ['SCIENCE_SEARCH_PROVIDER']='302-bocha'
class FakeBocha(Fake):
 def read(self,n): return b'{"data":{"webPages":{"value":[{"name":"Paper","url":"https://example.org/paper","snippet":"source"}]}}}'
with patch('urllib.request.urlopen',return_value=FakeBocha()):
 result=m.search('paper');assert result['source']=='302.AI Bocha' and result['results'][0]['url']=='https://example.org/paper'
key.unlink();os.environ.pop('SCIENCE_SEARCH_PROVIDER');os.environ.pop('SCIENCE_SEARCH_KEY_FILE')
def host():
 for _ in range(100):
  files=list(m.BOX.glob('*.request'))
  if files:
   f=files[0];assert json.loads(f.read_text())['query']=='a query'
   m.write_json(f.with_suffix('.response'),{'results':[{'url':'https://example.org/'}]});return
  time.sleep(.02)
 raise AssertionError('No request')
t=threading.Thread(target=host);t.start()
r=m.mcp({'method':'tools/call','params':{'name':'search_web','arguments':{'query':'a query'}}});t.join()
assert not r['isError'] and 'example.org' in r['content'][0]['text']
assert list(m.BOX.iterdir()) == []
`], {env: {...process.env, SCIENCE_WEB_SEARCH_EXCHANGE: dir, BRIDGE: resolve('lib/web-search/bridge.py')}, stdio: 'pipe'});
  } finally { rmSync(dir, {recursive: true, force: true}); }
});
