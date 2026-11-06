"""Private OAuth + MCP bridge. No shell, arbitrary SQL, delete or password tools."""
from __future__ import annotations
import base64, hashlib, hmac, json, os, secrets, time
import datetime as dt
from typing import Literal
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import Depends, HTTPException, Request
from fastapi.responses import FileResponse
from mcp.server.auth.provider import AccessToken, AuthorizationCode, RefreshToken, TokenError, AuthorizeError, RegistrationError, construct_redirect_uri
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, create_model

class PlannedTask(BaseModel):
    title: str = Field(min_length=1,max_length=300)
    day: str = Field(default='today',description='today/tomorrow/今天/明天/后天或YYYY-MM-DD')
    subject: Literal['','math','english','politics','thermo'] = ''
    notes: str = Field(default='',max_length=10000)


def resolve_plan_day(value, today):
    value=value.strip().lower()
    offsets={'today':0,'今天':0,'今日':0,'今晚':0,'tomorrow':1,'明天':1,'明日':1,'day_after_tomorrow':2,'后天':2,'后日':2}
    if value in offsets:return (dt.date.fromisoformat(today)+dt.timedelta(days=offsets[value])).isoformat()
    try:return dt.date.fromisoformat(value).isoformat()
    except (TypeError,ValueError):raise ValueError('日期请用今天、明天、后天或YYYY-MM-DD；周几等含糊日期需先确认')

class Approval(BaseModel):
    request_id: str
    csrf: str
    approve: bool

def install(app, h):
    base=os.getenv('PUBLIC_BASE_URL','').rstrip('/')
    if not base:return None
    parsed=urlsplit(base)
    if parsed.scheme!='https' or not parsed.netloc or parsed.path or parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise RuntimeError('PUBLIC_BASE_URL必须为网站HTTPS源地址')
    resource=base+'/mcp'
    cipher=AESGCM(hashlib.sha256((h.SECRET_KEY+':oauth-store-v1').encode()).digest())
    def entry_hash_payload(entry):
        # Empty optional metadata must not invalidate receipts created before these fields existed.
        values=entry.model_dump()
        for key in ('article_title','phrases','extra_meanings','rare_meanings','review_notes'):
            if not values.get(key):values.pop(key,None)
        return values
    def digest(value):return hashlib.sha256(value.encode()).hexdigest()
    def auth_version():return digest(h.PASSWORD_FILE.read_text())
    def seal(value):
        nonce=secrets.token_bytes(12)
        return base64.b64encode(nonce+cipher.encrypt(nonce,json.dumps(value,ensure_ascii=False).encode(),b'kaoyan-oauth-v1')).decode()
    def unseal(value):
        try:
            raw=base64.b64decode(value);return json.loads(cipher.decrypt(raw[:12],raw[12:],b'kaoyan-oauth-v1'))
        except Exception:return None
    with h.db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS oauth_records(kind TEXT NOT NULL,key TEXT NOT NULL,value TEXT NOT NULL,expires REAL NOT NULL,family TEXT NOT NULL DEFAULT '',client_id TEXT NOT NULL DEFAULT '',PRIMARY KEY(kind,key));
        CREATE INDEX IF NOT EXISTS idx_oauth_family ON oauth_records(family);
        CREATE TABLE IF NOT EXISTS import_receipts(request_id TEXT PRIMARY KEY,payload_hash TEXT NOT NULL,entry_id TEXT NOT NULL REFERENCES entries(id) ON DELETE CASCADE,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS vocabulary_sources(source_key TEXT PRIMARY KEY,payload_hash TEXT NOT NULL,entry_id TEXT NOT NULL REFERENCES entries(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS vocabulary_batches(request_id TEXT PRIMARY KEY,payload_hash TEXT NOT NULL,result TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS task_plan_batches(request_id TEXT PRIMARY KEY,payload_hash TEXT NOT NULL,result TEXT NOT NULL,original_text TEXT NOT NULL,created_at TEXT NOT NULL);
        ''')
    def put(kind,key,value,expires,family='',client_id='',con=None):
        args=(kind,key,seal(value),expires,family,client_id)
        if con is not None:con.execute('INSERT OR REPLACE INTO oauth_records VALUES(?,?,?,?,?,?)',args)
        else:
            with h.db() as c:c.execute('INSERT OR REPLACE INTO oauth_records VALUES(?,?,?,?,?,?)',args)
    def get(kind,key):
        with h.db() as c:row=c.execute('SELECT value FROM oauth_records WHERE kind=? AND key=? AND expires>?',(kind,key,time.time())).fetchone()
        return unseal(row['value']) if row else None
    def issue(con,client_id,scopes,family):
        access,refresh=secrets.token_urlsafe(32),secrets.token_urlsafe(48)
        common={'client_id':client_id,'scopes':scopes,'resource':resource,'subject':h.ADMIN_USERNAME,'_version':auth_version()}
        a={**common,'expires_at':int(time.time()+3600)};r={**common,'expires_at':int(time.time()+30*86400)}
        put('access',digest(access),a,a['expires_at'],family,client_id,con)
        put('refresh',digest(refresh),r,r['expires_at'],family,client_id,con)
        return OAuthToken(access_token=access,token_type='Bearer',expires_in=3600,refresh_token=refresh,scope=' '.join(scopes))
    class Provider:
        async def get_client(self,client_id):
            value=get('client',client_id)
            return OAuthClientInformationFull.model_validate(value) if value else None
        async def register_client(self,client_info):
            for uri in client_info.redirect_uris:
                u=urlsplit(str(uri))
                if u.scheme!='https' or u.hostname not in {'chatgpt.com','chat.openai.com','platform.openai.com'} or u.username or u.password or u.port not in (None,443):
                    raise RegistrationError('invalid_redirect_uri','仅允许OpenAI的HTTPS回调地址')
            with h.db() as c:
                c.execute('DELETE FROM oauth_records WHERE expires<?',(time.time(),))
                if c.execute("SELECT COUNT(*) FROM oauth_records WHERE kind='client'").fetchone()[0]>=200:raise RegistrationError('invalid_client_metadata','注册数量已达上限，请在网站撤销旧连接')
                put('client',client_info.client_id,client_info.model_dump(mode='json'),time.time()+365*86400,client_id=client_info.client_id,con=c)
        async def authorize(self,client,params):
            if params.resource and params.resource!=resource:raise AuthorizeError('invalid_request','resource不匹配')
            request_id=secrets.token_urlsafe(32)
            put('pending',digest(request_id),{'client_id':client.client_id,'params':params.model_dump(mode='json')},time.time()+600,client_id=client.client_id)
            return base+'/connect?request='+request_id
        async def load_authorization_code(self,client,authorization_code):
            value=get('code',digest(authorization_code))
            if not value or value['client_id']!=client.client_id or value.get('_version')!=auth_version():return None
            return AuthorizationCode(code=authorization_code,**value)
        async def exchange_authorization_code(self,client,authorization_code):
            with h.db() as c:
                c.execute('BEGIN IMMEDIATE')
                if not c.execute("DELETE FROM oauth_records WHERE kind='code' AND key=?",(digest(authorization_code.code),)).rowcount:raise TokenError('invalid_grant','授权码已使用')
                return issue(c,client.client_id,authorization_code.scopes,secrets.token_hex(16))
        async def load_refresh_token(self,client,refresh_token):
            value=get('refresh',digest(refresh_token))
            if not value or value['client_id']!=client.client_id or value.get('_version')!=auth_version():return None
            return RefreshToken(token=refresh_token,**value)
        async def exchange_refresh_token(self,client,refresh_token,scopes):
            with h.db() as c:
                c.execute('BEGIN IMMEDIATE')
                row=c.execute("SELECT family FROM oauth_records WHERE kind='refresh' AND key=? AND expires>?",(digest(refresh_token.token),time.time())).fetchone()
                if not row:raise TokenError('invalid_grant','刷新令牌已使用或失效')
                c.execute('DELETE FROM oauth_records WHERE family=?',(row['family'],))
                return issue(c,client.client_id,scopes,row['family'])
        async def load_access_token(self,token):
            value=get('access',digest(token))
            if not value or value.get('_version')!=auth_version() or value.get('resource')!=resource:return None
            return AccessToken(token=token,**value)
        async def revoke_token(self,token):
            with h.db() as c:
                row=c.execute("SELECT family FROM oauth_records WHERE kind IN ('access','refresh') AND key=?",(digest(token.token),)).fetchone()
                if row:c.execute('DELETE FROM oauth_records WHERE family=?',(row['family'],))
    global EntrySchema, VocabularyItem
    EntrySchema=h.EntryIn
    VocabularyItem=create_model("VocabularyItem",source_key=(str,Field(min_length=1,max_length=1024)),entry=(EntrySchema,...))
    provider=Provider()
    mcp=FastMCP('考研知识工作台',instructions='用户在ChatGPT完成拍照识题和解析后，仅将整理好的文本保存到考研平台，不传图片。按四科分类保存原题、完整解析、卡点、词汇等；不能辨认或不确定的内容如实标注。数学和物理公式必须用LaTeX：行内$...$、独立公式$$...$$或\\(...\\)、\\[...\\]，保留反斜线和矩阵换行，不将公式简化成普通文字。用户要求保存时调用save_knowledge，每道题用唯一request_id，重试复用。用户已授权：在启用本插件的对话里，明确说出的今天/明天等个人计划应稍作整理后用create_tasks保存到网站，不必逐条重复要求保存；不要保存假设、讨论、引用或GPT自己的建议。日期含糊时询问，先用get_study_plan获取服务器日期和已有待办。工具不能删除资料、执行SQL或操作服务器。',
        auth_server_provider=provider,auth=AuthSettings(issuer_url=base,resource_server_url=resource,validate_token_resource=True,required_scopes=['study'],client_registration_options=ClientRegistrationOptions(enabled=True,valid_scopes=['study'],default_scopes=['study']),revocation_options=RevocationOptions(enabled=True)),
        stateless_http=True,json_response=True,max_request_body_size=2*1024*1024,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,allowed_hosts=[parsed.netloc,'127.0.0.1:*','localhost:*'],allowed_origins=[base,'https://chatgpt.com','https://chat.openai.com']))
    meta={'securitySchemes':[{'type':'oauth2','scopes':['study']}]}
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True,destructiveHint=False,openWorldHint=False),meta=meta,structured_output=True)
    def search_knowledge(query: str='',subject: str='',limit: int=10) -> dict[str, Any]:
        """检索已授权的四科知识，录题前可检查是否已有同题。subject为math/english/politics/thermo或空。"""
        rows=h.entries(subject=subject,q=query,limit=min(max(limit,1),30))
        return {'entries':rows,'website':base}
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True,destructiveHint=False,openWorldHint=False),meta=meta,structured_output=True)
    def get_knowledge(entry_id: str) -> dict[str, Any]:
        """根据保存结果中的entry_id重新读取条目，核对题目、解析、卡点和附件是否确实存储。"""
        with h.db() as c:row=c.execute('SELECT * FROM entries WHERE id=?',(entry_id,)).fetchone()
        if not row:raise ValueError('条目不存在')
        return h.entry_row(row)
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False,destructiveHint=False,idempotentHint=True,openWorldHint=False),meta={**meta,'openai/toolInvocation/invoking':'正在保存知识与公式','openai/toolInvocation/invoked':'已保存到考研工作台'},structured_output=True)
    def save_knowledge(request_id: str,entry: EntrySchema) -> dict[str, Any]:
        """用户要求保存GPT已整理的题目、解析、英语词汇等文本时使用，不传图片。entry.subject为math/english/politics/thermo，kind常用problem/vocab/phrase/sentence/concept/qa/formula。原题放question，答案answer，完整解析analysis，个人卡点personal_block；正文content支持Markdown。数学物理公式以LaTeX写在$...$或$$...$$中，保留反斜线与矩阵换行；JSON字符串由工具调用正常转义，数据库存原文。数学错误类型R/K/C。仅用户需要复习且有答案时设make_card=true，数学用card_type=redo。request_id须为本次知识唯一标识（8—128字符），重试复用；同ID不同内容拒绝。attachment_ids必须为空。只新增，不修改或删除已有资料。"""
        if not 8<=len(request_id)<=128:raise ValueError('request_id必须为8—128字符的唯一录入标识')
        if entry.attachment_ids:raise ValueError('该连接仅录入文本与LaTeX公式，不接收附件')
        h.check_entry(entry)
        fingerprint=digest(json.dumps(entry_hash_payload(entry),sort_keys=True,ensure_ascii=False))
        with h.db() as c:
            c.execute('BEGIN IMMEDIATE')
            found=c.execute('SELECT * FROM import_receipts WHERE request_id=?',(request_id,)).fetchone()
            if found and found['payload_hash']!=fingerprint:raise ValueError('该request_id已用于不同内容，请为新知识使用新ID')
            if found:ident=found['entry_id']
            else:
                payload=entry.model_copy(update={'source':entry.source or 'ChatGPT文字录题'})
                ident=h.insert_entry(c,payload)
                c.execute('INSERT INTO import_receipts VALUES(?,?,?,?)',(request_id,fingerprint,ident,h.utcnow()))
            row=h.entry_row(c.execute('SELECT * FROM entries WHERE id=?',(ident,)).fetchone())
            return {'saved':True,'reused':bool(found),'entry_id':ident,'title':row['title'],'subject':row['subject'],'card_ids':[r[0] for r in c.execute('SELECT id FROM cards WHERE entry_id=?',(ident,))],'website':base}
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False,destructiveHint=False,idempotentHint=True,openWorldHint=False),meta={**meta,'openai/toolInvocation/invoking':'正在导入单词与复习卡','openai/toolInvocation/invoked':'单词与复习卡已保存'},structured_output=True)
    def import_vocabulary_cards(request_id: str,items: list[VocabularyItem]) -> dict[str, Any]:
        """从已获用户授权的Notion笔记等来源读取原始单词后，先按用户复习要求生成卡片，再批量保存英语知识和关联卡片，每批1—100条。items的每项包含source_key和entry。source_key必须稳定，例如Notion页ID:块ID:小写单词，或原笔记URL:小写单词；禁止每次随机生成来源键。entry.subject必须english，kind为vocab/phrase/sentence；title单词，question卡片正面，answer释义/拼写/答案，hints提示，content记录原文及例句，source填写原Notion页链接等。明确区分Notion原文和GPT补充，缺乏确定释义时先向用户核实，不建空卡。此工具强制创建复习卡，card_type可recall/spelling，make_card无须手动设定。已存在来源会跳过，不覆盖、不重复建卡。request_id在同次批次重试时复用。同批有错误则整批回滚。不能删除或改动Notion。"""
        if not 8<=len(request_id)<=128 or not 1<=len(items)<=100:raise ValueError('request_id须8—128字符，每批1—100条')
        if len({item.source_key for item in items})!=len(items):raise ValueError('同一批次包含重复来源键，请先合并')
        for item in items:
            h.check_entry(item.entry)
            if item.entry.subject!='english' or item.entry.kind not in {'vocab','phrase','sentence'}:raise ValueError('批量单词工具仅接受英语单词、短语或句式')
            if item.entry.attachment_ids:raise ValueError('仅导入文本，不接收附件')
            if not item.entry.source.strip():raise ValueError('请保留原笔记来源链接或来源标记')
            if not (item.entry.answer.strip() or item.entry.content.strip()):raise ValueError('必须先生成有释义或答案的复习卡，不能导入空卡')
        fingerprint=digest(json.dumps([{'source_key':item.source_key,'entry':entry_hash_payload(item.entry)} for item in items],sort_keys=True,ensure_ascii=False))
        with h.db() as c:
            c.execute('BEGIN IMMEDIATE')
            previous=c.execute('SELECT * FROM vocabulary_batches WHERE request_id=?',(request_id,)).fetchone()
            if previous:
                if previous['payload_hash']!=fingerprint:raise ValueError('同一批次ID不能用于不同内容')
                return {**json.loads(previous['result']),'reused':True}
            created=[];skipped=[]
            for item in items:
                entry_hash=digest(json.dumps(entry_hash_payload(item.entry),sort_keys=True,ensure_ascii=False))
                existing=c.execute('SELECT * FROM vocabulary_sources WHERE source_key=?',(item.source_key,)).fetchone()
                if existing:
                    skipped.append({'source_key':item.source_key,'entry_id':existing['entry_id'],'source_changed':existing['payload_hash']!=entry_hash});continue
                ident=h.insert_entry(c,item.entry.model_copy(update={'make_card':True}))
                c.execute('INSERT INTO vocabulary_sources VALUES(?,?,?)',(item.source_key,entry_hash,ident))
                created.append({'source_key':item.source_key,'entry_id':ident,'title':item.entry.title,'card_ids':[r[0] for r in c.execute('SELECT id FROM cards WHERE entry_id=?',(ident,))]})
            result={'saved':True,'created_count':len(created),'skipped_count':len(skipped),'created':created,'skipped':skipped,'reused':False,'website':base}
            c.execute('INSERT INTO vocabulary_batches VALUES(?,?,?,?)',(request_id,fingerprint,json.dumps(result,ensure_ascii=False),h.utcnow()))
            return result
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True,destructiveHint=False,openWorldHint=False),meta=meta,structured_output=True)
    def get_study_plan(day: str='today') -> dict[str, Any]:
        """查看网站中某天的真实学习待办，并获取北京时间的今天与明天。day可today/tomorrow/今天/明天/后天或YYYY-MM-DD。创建计划前可用来检查已有哪些任务，不能把建议当作已经保存的计划。"""
        today=h.localday();target=resolve_plan_day(day,today)
        tasks=h.get_tasks(start=target,end=target)
        return {'today':today,'tomorrow':(dt.date.fromisoformat(today)+dt.timedelta(days=1)).isoformat(),'timezone':os.getenv('TIMEZONE','Asia/Shanghai'),'day':target,'tasks':tasks,'task_count':len(tasks),'completed_tasks':sum(t['done'] for t in tasks)}
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False,destructiveHint=False,idempotentHint=True,openWorldHint=False),meta={**meta,'openai/toolInvocation/invoking':'正在整理并保存学习计划','openai/toolInvocation/invoked':'计划已写入对应日期的待办'},structured_output=True)
    def create_tasks(request_id: str,tasks: list[PlannedTask],original_text: str='') -> dict[str, Any]:
        """用户已授权在启用本插件的对话中，把其明确提出的今日/明日等学习计划稍作整理后直接保存，不必要求每条再说一次“保存”。仅对确定的个人计划调用：不要把讨论、举例、引用或GPT自己的建议写成任务。拆成可执行标题，保留章节、数量等要求，可放入notes；不得擅自加任务或标记完成。subject为math/english/politics/thermo，不确定时空字符串。tasks每项包含title、day（today/tomorrow/今天/明天/后天/YYYY-MM-DD）、subject、notes。今天/明天由服务器按北京时间解析，避免采用手机或GPT环境的UTC日期；日期含糊时先询问。可把用户原话放original_text以留存。每批1—100项。每次用户消息生成唯一request_id，网络重试复用同ID；不同请求中同日期、学科、标题的已有任务也会跳过，保留完成状态。全部任务通过校验才保存。根据返回的日期和新增/跳过数汇报，不能在未调用成功时声称已保存。工具不能修改或删除既有任务。"""
        if not 8<=len(request_id)<=128 or not 1<=len(tasks)<=100:raise ValueError('请求ID须8—128字符，每批1—100项任务')
        if len(original_text)>20000:raise ValueError('计划原文不能超过20000字符')
        fingerprint=digest(json.dumps({'tasks':[task.model_dump() for task in tasks],'original_text':original_text},sort_keys=True,ensure_ascii=False))
        today=h.localday()
        with h.db() as c:
            c.execute('BEGIN IMMEDIATE')
            previous=c.execute('SELECT * FROM task_plan_batches WHERE request_id=?',(request_id,)).fetchone()
            if previous:
                if previous['payload_hash']!=fingerprint:raise ValueError('该请求ID已用于不同计划，请为新计划使用新的ID')
                old=json.loads(previous['result']);current=[]
                for item in old['tasks']:
                    row=c.execute('SELECT * FROM tasks WHERE id=?',(item['id'],)).fetchone()
                    if not row:raise ValueError('这批计划中有任务已被删除，不会自动重建；如需重新安排，请用新请求ID')
                    current.append({**dict(row),'status':'exists'})
                return {**old,'created_count':0,'skipped_count':len(current),'tasks':current,'reused':True,'server_today':today}
            prepared=[{'title':' '.join(task.title.split()),'day':resolve_plan_day(task.day,today),'subject':task.subject,'notes':task.notes} for task in tasks]
            if any(not task['title'] for task in prepared):raise ValueError('任务标题不能为空')
            days=sorted({task['day'] for task in prepared})
            known={}
            for row in c.execute('SELECT * FROM tasks WHERE due_date IN ('+','.join('?' for _ in days)+') ORDER BY created_at,id',days):
                key=(row['due_date'],row['subject'],' '.join(row['title'].split()).casefold())
                known.setdefault(key,dict(row))
            result_tasks=[];created=0;skipped=0;affected=set()
            for task in prepared:
                key=(task['day'],task['subject'],task['title'].casefold())
                if key in known:
                    result_tasks.append({**known[key],'status':'exists'});skipped+=1;continue
                ident=secrets.token_hex(16);now=h.utcnow()
                c.execute('INSERT INTO tasks(id,title,subject,due_date,notes,done,completed_at,created_at) VALUES(?,?,?,?,?,0,NULL,?)',(ident,task['title'],task['subject'],task['day'],task['notes'],now))
                row=dict(c.execute('SELECT * FROM tasks WHERE id=?',(ident,)).fetchone());known[key]=row
                result_tasks.append({**row,'status':'created'});created+=1;affected.add(task['day'])
            for day in affected:h.sync_auto_daily(c,day)
            result={'saved':True,'request_id':request_id,'server_today':today,'timezone':os.getenv('TIMEZONE','Asia/Shanghai'),'created_count':created,'skipped_count':skipped,'tasks':result_tasks,'reused':False,'website':base}
            c.execute('INSERT INTO task_plan_batches VALUES(?,?,?,?,?)',(request_id,fingerprint,json.dumps(result,ensure_ascii=False),original_text,h.utcnow()))
            return result
    @app.get('/connect')
    def consent_page():return FileResponse(h.ROOT/'static/connect.html',headers={'Cache-Control':'no-store'})
    @app.get('/connect.js')
    def consent_js():return FileResponse(h.ROOT/'static/connect.js',media_type='application/javascript',headers={'Cache-Control':'no-store'})
    def csrf_for(request,request_id):return hmac.new(h.SECRET_KEY.encode(),(request_id+':'+request.cookies.get('study_session','')).encode(),hashlib.sha256).hexdigest()
    @app.get('/api/integrations/request/{request_id}',dependencies=[Depends(h.require_auth)])
    async def pending_info(request_id: str,request: Request):
        value=get('pending',digest(request_id))
        if not value:raise HTTPException(410,'授权请求已过期，请从ChatGPT重新连接')
        client=await provider.get_client(value['client_id'])
        return {'client_name':client.client_name or 'ChatGPT连接','redirect_host':urlsplit(value['params']['redirect_uri']).netloc,'csrf':csrf_for(request,request_id)}
    @app.post('/api/integrations/approve',dependencies=[Depends(h.require_auth)])
    def approve(data: Approval,request: Request):
        if not hmac.compare_digest(data.csrf.encode(),csrf_for(request,data.request_id).encode()):raise HTTPException(403,'授权校验失败，请刷新后重试')
        with h.db() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute("SELECT value FROM oauth_records WHERE kind='pending' AND key=? AND expires>?",(digest(data.request_id),time.time())).fetchone()
            if not row:raise HTTPException(410,'授权请求已过期或已处理')
            value=unseal(row['value']);params=value['params'];c.execute("DELETE FROM oauth_records WHERE kind='pending' AND key=?",(digest(data.request_id),))
            if not data.approve:return {'redirect':construct_redirect_uri(params['redirect_uri'],error='access_denied',state=params.get('state'))}
            code=secrets.token_urlsafe(32)
            payload={'client_id':value['client_id'],'scopes':params.get('scopes') or ['study'],'expires_at':time.time()+180,'code_challenge':params['code_challenge'],'redirect_uri':params['redirect_uri'],'redirect_uri_provided_explicitly':params['redirect_uri_provided_explicitly'],'resource':resource,'subject':h.ADMIN_USERNAME,'_version':auth_version()}
            put('code',digest(code),payload,payload['expires_at'],client_id=value['client_id'],con=c)
            return {'redirect':construct_redirect_uri(params['redirect_uri'],code=code,state=params.get('state'))}
    @app.get('/api/integrations/status',dependencies=[Depends(h.require_auth)])
    def status():
        with h.db() as c:rows=c.execute("SELECT family,value FROM oauth_records WHERE kind='refresh' AND expires>?",(time.time(),)).fetchall()
        count=len({row['family'] for row in rows if (unseal(row['value']) or {}).get('_version')==auth_version() and (unseal(row['value']) or {}).get('resource')==resource})
        return {'enabled':True,'mcp_url':resource,'connections':count,'authentication':'OAuth / DCR'}
    @app.post('/api/integrations/disconnect',dependencies=[Depends(h.require_auth)])
    def disconnect():
        with h.db() as c:c.execute("DELETE FROM oauth_records WHERE kind!='client'")
        return {'ok':True}
    transport=mcp.streamable_http_app()
    previous=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(application):
        async with previous(application):
            async with mcp.session_manager.run():yield
    app.router.lifespan_context=lifespan
    app.mount('/',transport)
    return {'mcp':mcp,'provider':provider,'base':base}
