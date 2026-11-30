#!/usr/bin/env python3
"""Experimental Anthropic search adapter for a non-streaming Anthropic upstream."""
import base64
import copy
import http.server
import json
import os
import urllib.error
import urllib.request
import uuid

from bridge import search

UPSTREAM = os.environ.get('SCIENCE_MODEL_UPSTREAM', 'https://amr-link.open-design.ai').rstrip('/')
PORT = int(os.environ.get('SCIENCE_MODEL_PORT', '18763'))
INTERNAL = 'science_bridge_web_search'
SCHEMA = {'name': INTERNAL, 'description': 'Search the public web for current information and source links.', 'input_schema': {'type': 'object', 'properties': {'query': {'type': 'string'}}, 'required': ['query']}}

class InvalidRequest(ValueError): pass

def prepare(body):
    body = copy.deepcopy(body)
    streaming = bool(body.get('stream'))
    body['stream'] = False
    tools = body.get('tools', [])
    if not isinstance(tools, list): raise InvalidRequest('tools must be a list')
    native = [t for t in tools if isinstance(t, dict) and str(t.get('type', '')).startswith('web_search_') and t.get('name') == 'web_search']
    if len(native) > 1: raise InvalidRequest('multiple native search tools are unsupported')
    native = native[0] if native else None
    if any(isinstance(t, dict) and t.get('name') == INTERNAL for t in tools): raise InvalidRequest('reserved tool name')
    if native and any(k in native for k in ('allowed_domains', 'blocked_domains', 'user_location', 'cache_control')):
        raise InvalidRequest('search domain, location and cache controls are not supported')
    limit = native.get('max_uses', 3) if native else 0
    if native and (not isinstance(limit, int) or isinstance(limit, bool) or limit < 1): raise InvalidRequest('invalid search max_uses')
    limit = min(limit, 3)
    newtools = []
    removed_fetch = False
    for t in tools:
        if t is native: newtools.append(SCHEMA)
        elif isinstance(t,dict) and str(t.get('type','')).startswith('web_fetch_'): removed_fetch = True
        else: newtools.append(t)
    body['tools'] = newtools
    if native and isinstance(body.get('tool_choice'), dict) and body['tool_choice'].get('name') == 'web_search':
        body['tool_choice']['name'] = INTERNAL
    if removed_fetch:
        system = body.get('system')
        notice = 'Native web fetch is unavailable. Do not claim to have read pages you have not accessed.'
        if isinstance(system,list): system.append({'type':'text','text':notice})
        elif isinstance(system,str): body['system'] = system+'\n'+notice
        else: body['system'] = notice
    # The upstream doesn't understand native server blocks or their opaque fields.
    # Preserve the visible search evidence as text for subsequent turns.
    for message in body.get('messages', []):
        content = message.get('content')
        if not isinstance(content,list): continue
        normalized=[]
        for block in content:
            if not isinstance(block,dict): normalized.append(block); continue
            kind=block.get('type')
            if kind == 'server_tool_use' and block.get('name') == 'web_search':
                normalized.append({'type':'text','text':'Previous web search: '+json.dumps(block.get('input',{}),ensure_ascii=False)})
            elif kind == 'web_search_tool_result':
                items=block.get('content')
                if isinstance(items,list):
                    summary=[]
                    for i in items:
                        if not isinstance(i,dict): continue
                        item={'title':i.get('title',''),'url':i.get('url','')}
                        token=i.get('encrypted_content','')
                        if isinstance(token,str) and token.startswith('adapter-v1:') and len(token)<10000:
                            try: item['snippet']=json.loads(base64.urlsafe_b64decode(token[11:])).get('snippet','')
                            except (ValueError,TypeError,UnicodeError): pass
                        summary.append(item)
                else: summary=items
                normalized.append({'type':'text','text':'Previous web search results: '+json.dumps(summary,ensure_ascii=False)})
            elif kind == 'text' and 'citations' in block:
                normalized.append({k:v for k,v in block.items() if k!='citations'})
            else: normalized.append(block)
        message['content']=normalized
    return body, streaming, limit

def execute(body, forward, do_search=search):
    outgoing, streaming, limit=prepare(body)
    pieces=[]; usage={'input_tokens':0,'output_tokens':0}; used=0
    for _ in range(5):
        response=forward(outgoing)
        for key in usage: usage[key]+=int((response.get('usage') or {}).get(key,0) or 0)
        blocks=response.get('content',[])
        searches=[b for b in blocks if b.get('type')=='tool_use' and b.get('name')==INTERNAL]
        if not searches:
            response['content']=pieces+blocks;response['usage']={**(response.get('usage') or {}),**usage}
            if used: response['usage']['server_tool_use']={'web_search_requests':used}
            return response, streaming
        client_calls=[b for b in blocks if b.get('type')=='tool_use' and b.get('name')!=INTERNAL]
        if client_calls:
            # A client tool must be returned for the caller to execute; do not run
            # the simultaneous search against an incomplete tool-result set.
            raise InvalidRequest('parallel native search and client tools are unsupported')
        outgoing['messages'].append({'role':'assistant','content':blocks})
        if isinstance(outgoing.get('tool_choice'),dict) and outgoing['tool_choice'].get('name') == INTERNAL:
            outgoing['tool_choice'] = {'type':'auto'}
        results=[]
        for b in blocks:
            if b not in searches:
                if b.get('type')!='thinking': pieces.append(b)
                continue
            query=(b.get('input') or {}).get('query'); sid='srvtoolu_'+uuid.uuid4().hex
            pieces.append({'type':'server_tool_use','id':sid,'name':'web_search','input':{'query':query}})
            error=None
            if used>=limit: error='max_uses_exceeded'
            elif not isinstance(query,str) or not query.strip() or len(query)>500: error='invalid_tool_input'
            else:
                used+=1
                try: found=do_search(query)
                except Exception: error='unavailable'
            if error:
                native_result={'type':'web_search_tool_result_error','error_code':error}
                tool_text='Search failed: '+error
            else:
                native_result=[]
                for item in found.get('results',[]):
                    # Adapter-local opaque payload; no claim of Anthropic encryption.
                    payload='adapter-v1:'+base64.urlsafe_b64encode(json.dumps({'snippet':item.get('snippet','')},ensure_ascii=False).encode()).decode()
                    native_result.append({'type':'web_search_result','title':item.get('title',''),'url':item.get('url',''),'encrypted_content':payload,'page_age':None})
                tool_text=json.dumps(found,ensure_ascii=False)
            pieces.append({'type':'web_search_tool_result','tool_use_id':sid,'content':native_result})
            results.append({'type':'tool_result','tool_use_id':b['id'],'content':tool_text})
        outgoing['messages'].append({'role':'user','content':results})
        if used >= limit:
            outgoing['tools'] = [t for t in outgoing['tools'] if t.get('name') != INTERNAL]
    raise InvalidRequest('too many search rounds')

def events(response):
    usage=response.get('usage') or {}
    start={**response,'content':[],'stop_reason':None,'stop_sequence':None,'usage':{'input_tokens':usage.get('input_tokens',0),'output_tokens':0}}
    yield 'message_start',{'type':'message_start','message':start}
    for i,b in enumerate(response.get('content',[])):
        typ=b.get('type')
        if typ in ('text','thinking','tool_use','server_tool_use'):
            start_block=dict(b)
            if typ=='text': start_block['text']=''
            if typ=='thinking': start_block['thinking']='';start_block.pop('signature',None)
            if typ in ('tool_use','server_tool_use'): start_block['input']={}
            yield 'content_block_start',{'type':'content_block_start','index':i,'content_block':start_block}
            if typ=='text': delta={'type':'text_delta','text':b.get('text','')}
            elif typ=='thinking': delta={'type':'thinking_delta','thinking':b.get('thinking','')}
            else: delta={'type':'input_json_delta','partial_json':json.dumps(b.get('input',{}),ensure_ascii=False)}
            yield 'content_block_delta',{'type':'content_block_delta','index':i,'delta':delta}
            if typ=='thinking' and b.get('signature'):
                yield 'content_block_delta',{'type':'content_block_delta','index':i,'delta':{'type':'signature_delta','signature':b['signature']}}
        else:
            yield 'content_block_start',{'type':'content_block_start','index':i,'content_block':b}
        yield 'content_block_stop',{'type':'content_block_stop','index':i}
    yield 'message_delta',{'type':'message_delta','delta':{'stop_reason':response.get('stop_reason'),'stop_sequence':response.get('stop_sequence')},'usage':{'output_tokens':usage.get('output_tokens',0)}}
    yield 'message_stop',{'type':'message_stop'}

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_POST(self):
        if self.path!='/v1/messages': self.send_error(404);return
        try:
            n=int(self.headers.get('Content-Length','0'))
            if n<=0 or n>16_000_000: raise InvalidRequest('invalid request size')
            data=json.loads(self.rfile.read(n))
            headers={'Content-Type':'application/json','anthropic-version':self.headers.get('anthropic-version','2023-06-01')}
            for h in ('x-api-key','authorization','anthropic-beta'):
                if self.headers.get(h): headers[h]=self.headers[h]
            def forward(body):
                req=urllib.request.Request(UPSTREAM+self.path,data=json.dumps(body,ensure_ascii=False).encode(),headers=headers)
                with urllib.request.urlopen(req,timeout=180) as r: return json.load(r)
            response,streaming=execute(data,forward)
            self.send_response(200)
            if streaming:
                self.send_header('Content-Type','text/event-stream');self.send_header('Cache-Control','no-cache');self.end_headers()
                for name,event in events(response):
                    self.wfile.write(('event: '+name+'\ndata: '+json.dumps(event,ensure_ascii=False)+'\n\n').encode());self.wfile.flush()
            else:
                raw=json.dumps(response,ensure_ascii=False).encode();self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
        except urllib.error.HTTPError as e:
            raw=e.read(10000);self.send_response(e.code);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
        except InvalidRequest as e:
            raw=json.dumps({'type':'error','error':{'type':'invalid_request_error','message':str(e)}}).encode();self.send_response(400);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
        except (BrokenPipeError,ConnectionResetError): pass
        except Exception:
            try: self.send_error(502,'Upstream adapter error')
            except (BrokenPipeError,ConnectionResetError): pass

if __name__=='__main__': http.server.ThreadingHTTPServer(('127.0.0.1',PORT),Handler).serve_forever()
