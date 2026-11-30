import {test} from 'node:test';
import {execFileSync} from 'node:child_process';
import {mkdtempSync, rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join, resolve} from 'node:path';

test('native web search is executed, streamed and replayed as evidence', {skip:process.platform==='win32'}, () => {
 const dir=mkdtempSync(join(tmpdir(),'science-native-'));
 try {execFileSync('python3',['-c',String.raw`
import sys,json
sys.path.insert(0,sys.argv[1]);import native_bridge as b
body={'stream':True,'messages':[{'role':'user','content':'search'}], 'tools':[{'type':'web_search_20250305','name':'web_search','max_uses':1},{'name':'other','input_schema':{'type':'object'}}]}
calls=[]
def forward(req):
 calls.append(json.loads(json.dumps(req)))
 if len(calls)==1:return {'id':'x','role':'assistant','content':[{'type':'tool_use','id':'tool1','name':b.INTERNAL,'input':{'query':'NASA'}}], 'stop_reason':'tool_use','usage':{'input_tokens':4,'output_tokens':2}}
 return {'id':'x','role':'assistant','content':[{'type':'text','text':'NASA https://nasa.gov'}],'stop_reason':'end_turn','usage':{'input_tokens':8,'output_tokens':3}}
def search(q):return {'results':[{'url':'https://nasa.gov','title':'NASA','snippet':'Moon'}]}
r,stream=b.execute(body,forward,search)
assert stream and r['content'][0]['type']=='server_tool_use'
assert r['content'][1]['type']=='web_search_tool_result' and r['content'][1]['content'][0]['url']=='https://nasa.gov'
assert calls[1]['messages'][-1]['content'][0]['tool_use_id']=='tool1'
assert r['usage']['input_tokens']==12 and r['usage']['output_tokens']==5
es=list(b.events(r));assert any(e[1].get('content_block',{}).get('type')=='web_search_tool_result' for e in es)
p,_,_=b.prepare({'messages':[{'role':'assistant','content':r['content']}],'tools':[]});assert all(i['type']=='text' for i in p['messages'][0]['content']) and 'Moon' in p['messages'][0]['content'][1]['text']
try:b.prepare({'messages':[],'tools':[{'type':'web_search_20250305','name':'web_search','allowed_domains':['example.com']}]});raise AssertionError('domain restriction silently ignored')
except b.InvalidRequest:pass
` ,resolve('lib/web-search')],{env:{...process.env,SCIENCE_WEB_SEARCH_EXCHANGE:dir},stdio:'pipe'});} finally {rmSync(dir,{recursive:true,force:true});}
});
