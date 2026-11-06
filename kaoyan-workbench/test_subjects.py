import io,json,os,sqlite3,sys,tempfile,zipfile
from pathlib import Path
from fastapi.testclient import TestClient
with tempfile.TemporaryDirectory() as folder:
 os.environ.update(DATA_DIR=folder,ADMIN_USERNAME='admin',ADMIN_PASSWORD='isolated-subject-review-test-12345',COOKIE_SECURE='false')
 os.environ.pop('PUBLIC_BASE_URL',None);sys.path.insert(0,str(Path(__file__).parent));import app
 checks=[]
 def check(name,value):assert value,name;checks.append(name)
 with TestClient(app.app) as c:
  check('private_preferences',c.get('/api/review/preferences').status_code==401)
  check('private_notes',c.patch('/api/cards/fake/notes',json={'notes':'x'}).status_code==401)
  assert c.post('/api/login',json={'username':'admin','password':'isolated-subject-review-test-12345'}).status_code==200
  prefs=c.get('/api/review/preferences').json();check('english_default_subject',prefs['last_subject']=='english' and prefs['english_kinds']==['vocab'])
  prefs.update(english_shortcut='k',english_mode='screen',english_kinds=['vocab','phrase'],english_sections=['source','notes'],math_group='problems')
  check('save_preferences',c.put('/api/review/preferences',json=prefs).status_code==200)
  check('preferences_persist',c.get('/api/review/preferences').json()==prefs)
  check('invalid_shortcut_rejected',c.put('/api/review/preferences',json={**prefs,'english_shortcut':'Ctrl+R'}).status_code==422)
  english={'subject':'english','kind':'vocab','title':'derive','question':'derive','answer':'推导','analysis':'表示从前提得到结论','article_title':'热力学阅读文章','source':'Notion 原始笔记','phrases':'derive from','extra_meanings':'获得','rare_meanings':'溯源','review_notes':'旧备注','make_card':True}
  r=c.post('/api/entries',json=english);assert r.status_code==200,r.text;word=r.json()
  c.post('/api/entries',json={'subject':'english','kind':'phrase','title':'derive from','answer':'源于','make_card':True})
  c.post('/api/entries',json={'subject':'math','kind':'formula','title':'积分公式','question':r'$\int x\,dx$','answer':r'$x^2/2+C$','make_card':True})
  c.post('/api/entries',json={'subject':'math','kind':'problem','title':'积分题','answer':'完整解答','analysis':'先换元再求积','make_card':True,'card_type':'recall'})
  c.post('/api/entries',json={'subject':'thermo','kind':'qa','title':'热力学题','answer':'专业课解答','make_card':True,'card_type':'redo'})
  words=c.get('/api/cards?subject=english&kinds=vocab').json();check('english_word_filter',len(words)==1 and words[0]['entry_title']=='derive')
  check('supplementary_fields_searchable',len(c.get('/api/entries?q=溯源').json())==1)
  card=words[0];check('english_metadata_in_review',card['article_title']==english['article_title'] and card['phrases']=='derive from' and card['entry_analysis']==english['analysis'] and card['rare_meanings']=='溯源')
  check('english_multi_kind_filter',len(c.get('/api/cards?subject=english&kinds=vocab,phrase').json())==2)
  problems=c.get('/api/cards?subject=math&review_group=problems').json();knowledge=c.get('/api/cards?subject=math&review_group=knowledge').json()
  check('math_problem_classified_even_legacy_recall',len(problems)==1 and problems[0]['entry_kind']=='problem')
  check('math_knowledge_independent',len(knowledge)==1 and knowledge[0]['entry_kind']=='formula')
  check('subject_isolation',all(x['subject']=='math' for x in problems+knowledge))
  check('invalid_group_rejected',c.get('/api/cards?subject=english&review_group=problems').status_code==422)
  old_due=card['due_date']
  assert c.patch('/api/cards/'+card['id']+'/notes',json={'notes':'新增熟词僻义与词组提示'}).status_code==200
  fetched=c.get('/api/cards?subject=english&kinds=vocab').json()[0]
  check('notes_persist_linked_entry',next(x for x in c.get('/api/entries?subject=english').json() if x['id']==word['id'])['review_notes']=='新增熟词僻义与词组提示')
  check('notes_do_not_count_as_review',not c.get('/api/cards/'+card['id']+'/history').json() and fetched['due_date']==old_due)
  old_payload={k:v for k,v in english.items() if k not in ['article_title','phrases','extra_meanings','rare_meanings','review_notes']};old_payload['make_card']=False
  r=c.put('/api/entries/'+word['id'],json=old_payload);check('old_clients_do_not_erase_new_metadata',r.json()['article_title']==english['article_title'] and r.json()['review_notes']=='新增熟词僻义与词组提示')
  reviewed=c.post('/api/cards/'+card['id']+'/review',json={'rating':'easy','mode':'english_screening'}).json()
  check('screen_known_saved_and_scheduled',reviewed['mastery_status']=='mastered' and reviewed['interval_days']>0)
  check('known_word_leaves_due_queue',not c.get('/api/cards?subject=english&kinds=vocab&due_only=true').json())
  history=c.get('/api/cards/'+card['id']+'/history').json()[0];check('screen_history_has_no_self_test_input',history['review_mode']=='english_screening' and history['typed_attempt']=='')
  pid=problems[0]['id'];r=c.post('/api/cards/'+pid+'/review',json={'rating':'needs_review','mode':'math_problem','typed_attempt':'先考虑换元'});assert r.status_code==200,r.text
  check('math_needs_review_state',r.json()['mastery_status']=='weak' and r.json()['interval_days']==0)
  check('math_needs_review_in_weak_points',any(x['id']==pid for x in c.get('/api/dashboard').json()['weak']))
  r=c.post('/api/cards/'+pid+'/review',json={'rating':'mastered','mode':'math_problem'}).json()
  check('math_mastered_state_persisted',r['mastery_status']=='mastered' and r['interval_days']>0)
  check('mastered_not_in_weak_points',not any(x['id']==pid for x in c.get('/api/dashboard').json()['weak']))
  check('explicit_mastery_counts_in_stats',c.get('/api/dashboard').json()['mastered']==2)
  math_history=c.get('/api/cards/'+pid+'/history').json();check('math_history_has_status_and_attempt',math_history[0]['result_status']=='mastered' and any(x['typed_attempt']=='先考虑换元' for x in math_history))
  standalone=c.post('/api/cards',json={'subject':'english','front':'plain','back':'释义'}).json();c.patch('/api/cards/'+standalone['id']+'/notes',json={'notes':'独立卡片备注'})
  check('standalone_card_notes',next(x for x in c.get('/api/cards?subject=english&kinds=vocab').json() if x['id']==standalone['id'])['review_notes']=='独立卡片备注')
  app.initialize();check('migration_idempotent',next(x for x in c.get('/api/cards?subject=english&kinds=vocab').json() if x['id']==card['id'])['mastery_status']=='mastered')
  with zipfile.ZipFile(io.BytesIO(c.get('/api/export').content)) as z:
   dest=Path(folder)/'restore.sqlite3';dest.write_bytes(z.read('study.sqlite3'))
  con=sqlite3.connect(dest);check('backup_preserves_metadata_and_preferences',con.execute('SELECT article_title FROM entries WHERE id=?',(word['id'],)).fetchone()[0]==english['article_title'] and con.execute('SELECT COUNT(*) FROM review_preferences').fetchone()[0]==1);con.close()
 print(json.dumps({'result':'PASS','count':len(checks),'checks':checks},ensure_ascii=False))
