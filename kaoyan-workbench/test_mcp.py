import asyncio,base64,hashlib,io,json,os,secrets,sqlite3,sys,tempfile,zipfile
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
from unittest.mock import patch
from fastapi.testclient import TestClient
from mcp.types import LATEST_PROTOCOL_VERSION
with tempfile.TemporaryDirectory() as folder:
    os.environ.update(DATA_DIR=folder,ADMIN_USERNAME='admin',ADMIN_PASSWORD='isolated-mcp-password-12345',COOKIE_SECURE='true',PUBLIC_BASE_URL='https://example.test')
    sys.path.insert(0,str(Path(__file__).parent));import app,integration
    checks=[]
    def check(name,value):assert value,name;checks.append(name)
    with TestClient(app.app,base_url='https://example.test') as c:
        r=c.post('/mcp',json={'jsonrpc':'2.0','id':1,'method':'tools/list'})
        check('mcp_requires_bearer_token',r.status_code==401 and 'resource_metadata' in r.headers['www-authenticate'])
        check('resource_discovery',c.get('/.well-known/oauth-protected-resource/mcp').json()['resource']=='https://example.test/mcp')
        auth=c.get('/.well-known/oauth-authorization-server').json();check('discovery_has_DCR_and_S256','registration_endpoint' in auth and 'S256' in auth['code_challenge_methods_supported'])
        reg={'redirect_uris':['https://chatgpt.com/connector_platform_oauth_redirect'],'client_name':'Test ChatGPT','token_endpoint_auth_method':'none','grant_types':['authorization_code','refresh_token'],'response_types':['code'],'scope':'study'}
        invalid=c.post('/register',json={**reg,'redirect_uris':['https://evil.invalid/callback']});check('untrusted_callback_rejected',invalid.status_code==400)
        r=c.post('/register',json=reg);assert r.status_code==201,r.text;client=r.json();clientid=client['client_id']
        verifier=secrets.token_urlsafe(48);challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        params={'client_id':clientid,'redirect_uri':reg['redirect_uris'][0],'response_type':'code','state':'state-test','scope':'study','code_challenge':challenge,'code_challenge_method':'S256','resource':'https://example.test/mcp'}
        r=c.get('/authorize',params=params,follow_redirects=False);assert r.status_code==302,r.text
        location=r.headers['location'];requestid=parse_qs(urlsplit(location).query)['request'][0]
        check('no_auto_consent',c.get('/api/integrations/request/'+requestid).status_code==401)
        assert c.post('/api/login',json={'username':'admin','password':'isolated-mcp-password-12345'}).status_code==200
        info=c.get('/api/integrations/request/'+requestid).json()
        check('csrf_rejected',c.post('/api/integrations/approve',json={'request_id':requestid,'csrf':'wrong','approve':True}).status_code==403)
        r=c.post('/api/integrations/approve',json={'request_id':requestid,'csrf':info['csrf'],'approve':True});assert r.status_code==200,r.text
        redirect=r.json()['redirect'];query=parse_qs(urlsplit(redirect).query);check('oauth_state_preserved',query['state']==['state-test']);code=query['code'][0]
        tokenparams={'grant_type':'authorization_code','client_id':clientid,'code':code,'redirect_uri':reg['redirect_uris'][0],'code_verifier':verifier,'resource':'https://example.test/mcp'}
        check('wrong_PKCE_rejected',c.post('/token',data={**tokenparams,'code_verifier':'invalid'}).status_code==400)
        r=c.post('/token',data=tokenparams);assert r.status_code==200,r.text;tokens=r.json()
        check('code_one_time',c.post('/token',data=tokenparams).status_code==400)
        headers={'Authorization':'Bearer '+tokens['access_token'],'Accept':'application/json, text/event-stream'}
        def rpc(method,params={},number=1):
            r=c.post('/mcp',headers=headers,json={'jsonrpc':'2.0','id':number,'method':method,'params':params});assert r.status_code==200,r.text;return r.json()
        init=rpc('initialize',{'protocolVersion':LATEST_PROTOCOL_VERSION,'capabilities':{},'clientInfo':{'name':'test-client','version':'1'}})
        check('mcp_initialize','result' in init)
        tools=rpc('tools/list')['result']['tools'];names={t['name'] for t in tools};check('only_scoped_study_tools',names=={'save_knowledge','search_knowledge','get_knowledge','import_vocabulary_cards','get_study_plan','create_tasks'})
        save=next(t for t in tools if t['name']=='save_knowledge');check('text_only_tool_no_file_parameters','photos' not in save['inputSchema']['properties'] and 'openai/fileParams' not in save.get('_meta',{}))
        latex=r'\[\int_0^1 x^2\,dx=\frac{1}{3}\]'
        payload={'request_id':'mcp-test-once-123','entry':{'subject':'math','kind':'problem','title':'从GPT录入的积分题','question':r'求 $\int_0^1 x^2\,dx$','answer':latex,'analysis':r'矩阵 $$A=\begin{pmatrix}1&2\\3&4\end{pmatrix}$$','personal_block':'积分换元卡点','make_card':True,'card_type':'redo','error_type':'K'}}
        def structured(result):
            value=result.get('structuredContent')
            if value is None:value=json.loads(result['content'][0]['text'])
            return value.get('result',value)
        result=rpc('tools/call',{'name':'save_knowledge','arguments':payload})['result'];assert not result.get('isError'),result
        saved=structured(result);check('text_entry_and_review_card_saved',saved['saved'] and len(saved['card_ids'])==1)
        duplicate=structured(rpc('tools/call',{'name':'save_knowledge','arguments':payload})['result']);check('retry_idempotent',duplicate['reused'] and duplicate['entry_id']==saved['entry_id'])
        changed=rpc('tools/call',{'name':'save_knowledge','arguments':{**payload,'entry':{**payload['entry'],'title':'不同的题'}}})['result'];check('conflicting_retry_rejected',changed.get('isError'))
        record=structured(rpc('tools/call',{'name':'get_knowledge','arguments':{'entry_id':saved['entry_id']}})['result']);check('latex_preserved_byte_for_byte',record['answer']==latex and record['analysis']==payload['entry']['analysis'])
        check('personal_block_saved',record['personal_block']=='积分换元卡点')
        old_fields=app.EntryIn(**payload['entry']).model_dump()
        for field in ('article_title','phrases','extra_meanings','rare_meanings','review_notes'):old_fields.pop(field,None)
        old_hash=hashlib.sha256(json.dumps(old_fields,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        with app.db() as con:check('pre_metadata_request_hash_stays_compatible',con.execute('SELECT payload_hash FROM import_receipts WHERE request_id=?',(payload['request_id'],)).fetchone()[0]==old_hash)

        with app.db() as con:
            check('same_database_visible_to_website',con.execute('SELECT answer FROM entries WHERE id=?',(saved['entry_id'],)).fetchone()[0]==latex)
            check('no_image_uploads_created',con.execute('SELECT COUNT(*) FROM uploads').fetchone()[0]==0)
        for subject,kind in [('english','vocab'),('politics','concept'),('thermo','qa')]:
            result=rpc('tools/call',{'name':'save_knowledge','arguments':{'request_id':'mcp-subject-'+subject,'entry':{'subject':subject,'kind':kind,'title':subject+' test','answer':r'$pV=nRT$'}}})['result'];check(subject+'_classified',structured(result)['subject']==subject)
        invalid=rpc('tools/call',{'name':'save_knowledge','arguments':{'request_id':'mcp-invalid-123','entry':{'subject':'math','title':'invalid','make_card':True}}})['result'];check('invalid_card_rolls_back',invalid.get('isError'))
        with app.db() as con:check('no_partial_invalid_entry',con.execute('SELECT COUNT(*) FROM entries').fetchone()[0]==4)
        vocabulary=[{'source_key':'notion-page:block-'+str(i)+':'+word,'entry':{'subject':'english','kind':'vocab','title':word,'question':'请回忆 '+word+' 的含义','answer':meaning,'content':'### Notion原文\n'+word+' '+meaning+'\n### GPT补充\n例句。','source':'https://www.notion.so/example-page','card_type':'recall'}} for i,(word,meaning) in enumerate([('persist','坚持'),('entropy','熵'),('derive','推导')])]
        args={'request_id':'notion-batch-0001','items':vocabulary}
        batch=structured(rpc('tools/call',{'name':'import_vocabulary_cards','arguments':args})['result'])
        check('notion_words_generate_linked_cards',batch['created_count']==3 and all(len(x['card_ids'])==1 for x in batch['created']))
        replay=structured(rpc('tools/call',{'name':'import_vocabulary_cards','arguments':args})['result']);check('batch_retry_idempotent',replay['reused'])
        repeat=structured(rpc('tools/call',{'name':'import_vocabulary_cards','arguments':{**args,'request_id':'notion-batch-0002'}})['result']);check('stable_Notion_source_dedup_across_batches',repeat['created_count']==0 and repeat['skipped_count']==3)
        invalid_vocab=[{'source_key':'new-word-1','entry':{**vocabulary[0]['entry'],'title':'new'}},{'source_key':'new-word-2','entry':{'subject':'english','kind':'vocab','title':'empty','source':'Notion'}}]
        bad=rpc('tools/call',{'name':'import_vocabulary_cards','arguments':{'request_id':'notion-batch-invalid','items':invalid_vocab}})['result'];check('empty_cards_rejected',bad.get('isError'))
        with app.db() as con:check('invalid_batch_no_partial_writes',con.execute('SELECT COUNT(*) FROM entries').fetchone()[0]==7)
        plan={'request_id':'plan-tomorrow-0001','original_text':'明天复习数学积分，再背英语单词','tasks':[{'title':'复习数学积分','day':'tomorrow','subject':'math','notes':'保留原计划的积分章节要求'},{'title':'背英语单词','day':'明天','subject':'english'}]}
        with patch.object(app,'localday',return_value='2026-12-31'):
            current=structured(rpc('tools/call',{'name':'get_study_plan','arguments':{'day':'tomorrow'}})['result'])
            check('server_clock_cross_year',current['today']=='2026-12-31' and current['day']=='2027-01-01')
            result=structured(rpc('tools/call',{'name':'create_tasks','arguments':plan})['result'])
            check('plan_split_and_correct_date',result['created_count']==2 and {t['due_date'] for t in result['tasks']}=={'2027-01-01'})
            check('new_plan_tasks_are_not_done',all(t['done']==0 for t in result['tasks']))
        with patch.object(app,'localday',return_value='2027-01-01'):
            retry=structured(rpc('tools/call',{'name':'create_tasks','arguments':plan})['result'])
            check('retry_after_midnight_does_not_shift_date',retry['reused'] and retry['created_count']==0 and {t['due_date'] for t in retry['tasks']}=={'2027-01-01'})
        first=result['tasks'][0]['id'];assert c.patch('/api/tasks/'+first,json={'done':True}).status_code==200
        with patch.object(app,'localday',return_value='2026-12-31'):
            duplicate=structured(rpc('tools/call',{'name':'create_tasks','arguments':{**plan,'request_id':'plan-tomorrow-0002'}})['result'])
            check('dedup_across_requests_keeps_done_state',duplicate['created_count']==0 and duplicate['skipped_count']==2 and duplicate['tasks'][0]['done']==1)
            conflict=rpc('tools/call',{'name':'create_tasks','arguments':{**plan,'original_text':'不同计划'}})['result'];check('plan_request_id_conflict_rejected',conflict.get('isError'))
            invalid=rpc('tools/call',{'name':'create_tasks','arguments':{'request_id':'plan-invalid-0001','tasks':[{'title':'不可部分写入','day':'today'},{'title':'含糊日期','day':'周一'}]}})['result'];check('ambiguous_date_rejected',invalid.get('isError'))
        with app.db() as con:
            check('invalid_plan_rolls_back_whole_batch',con.execute('SELECT COUNT(*) FROM tasks').fetchone()[0]==2)
            check('original_plan_text_preserved',con.execute('SELECT original_text FROM task_plan_batches WHERE request_id=?',(plan['request_id'],)).fetchone()[0]==plan['original_text'])
        day='2027-01-02';c.post('/api/tasks',json={'title':'旧任务','due_date':day,'done':True});c.put('/api/daily/'+day,json={'reflection':'心情不错','auto_metrics':True,'mood_mode':'auto'})
        added=structured(rpc('tools/call',{'name':'create_tasks','arguments':{'request_id':'plan-today-0001','tasks':[{'title':'新任务','day':day,'subject':'politics'}]}})['result'])
        dayrecord=c.get('/api/daily/'+day).json();check('created_tasks_update_calendar_completion',dayrecord['summary']['completion_percent']==50 and not dayrecord['record']['checked'])
        check('tasks_visible_in_website_API',len(c.get('/api/tasks?start=2027-01-01&end=2027-01-01').json())==2)
        c.delete('/api/tasks/'+first)
        deleted=rpc('tools/call',{'name':'create_tasks','arguments':plan})['result'];check('retry_does_not_resurrect_deleted_task',deleted.get('isError'))
        refresh={'grant_type':'refresh_token','client_id':clientid,'refresh_token':tokens['refresh_token']}
        r=c.post('/token',data=refresh);assert r.status_code==200,r.text;new=r.json();check('refresh_rotates_tokens',new['refresh_token']!=tokens['refresh_token'])
        check('old_refresh_unusable',c.post('/token',data=refresh).status_code==400)
        check('old_access_revoked_on_refresh',c.post('/mcp',headers=headers,json={'jsonrpc':'2.0','id':1,'method':'tools/list'}).status_code==401)
        headers['Authorization']='Bearer '+new['access_token'];check('new_access_works','result' in rpc('tools/list'))
        with app.db() as con:
            raw=''.join(x[0] for x in con.execute('SELECT value FROM oauth_records'))
        check('no_plaintext_access_tokens_in_database',new['access_token'] not in raw and new['refresh_token'] not in raw)
        assert c.post('/api/integrations/disconnect',json={}).status_code==200
        check('disconnect_immediate',c.post('/mcp',headers=headers,json={'jsonrpc':'2.0','id':1,'method':'tools/list'}).status_code==401)
        check('saved_data_survives_disconnect',len(c.get('/api/entries').json())==7)
        backup=c.get('/api/export')
        with zipfile.ZipFile(io.BytesIO(backup.content)) as z:
            dest=Path(folder)/'restored.sqlite3';dest.write_bytes(z.read('study.sqlite3'));check('backup_contains_database','study.sqlite3' in z.namelist())
        con=sqlite3.connect(dest);check('backup_preserves_dedup_receipt',con.execute('SELECT COUNT(*) FROM import_receipts').fetchone()[0]==4);con.close()
    print(json.dumps({'result':'PASS','count':len(checks),'checks':checks},ensure_ascii=False))
