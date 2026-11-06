import os
import io
import sys
import json
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory() as tmp:
    os.environ['DATA_DIR']=tmp
    os.environ['ADMIN_USERNAME']='admin'
    os.environ['ADMIN_PASSWORD']='some-long-test-password'
    os.environ['COOKIE_SECURE']='false'
    sys.path.insert(0,str(Path(__file__).parent))
    from fastapi.testclient import TestClient
    import app
    with TestClient(app.app) as t:
        assert t.get('/health').json()['status']=='ok'
        assert not t.get('/api/me').json()['authenticated']
        assert t.get('/api/dashboard').status_code == 401
        assert t.post('/api/login',json={'username':'admin','password':'wrong'}).status_code==401
        assert t.post('/api/login',json={'username':'admin','password':'some-long-test-password'}).status_code==200
        assert t.get('/api/me').json()['authenticated']
        entry=t.post('/api/entries',json={'subject':'math','kind':'problem','title':'傅里叶级数','question':'求系数','answer':'完整解答','chapter':'无穷级数','tags':['重点'], 'make_card':True,'card_type':'redo'});assert entry.status_code==200,entry.text
        eid=entry.json()['id']
        assert len(t.get('/api/entries?subject=math').json())==1
        assert len(t.get('/api/cards?due_only=true').json())==1
        card=t.get('/api/cards').json()[0]
        outcome=t.post('/api/cards/'+card['id']+'/review',json={'rating':'good','typed_attempt':'我自己尝试了'});assert outcome.status_code==200,outcome.text
        assert outcome.json()['interval_days']==1
        assert len(t.get('/api/cards?due_only=true').json())==0
        task=t.post('/api/tasks',json={'title':'今天做一套卷','due_date':app.localday()});assert task.status_code==200,task.text
        assert t.patch('/api/tasks/'+task.json()['id'],json={'done':True}).json()['done']==1
        day=t.put('/api/daily/'+app.localday(),json={'mood':'great','completion_level':4,'checked':True,'win':'做完了','obstacle':'没有','tomorrow':'复盘'});assert day.status_code==200,day.text
        cal=t.get('/api/calendar?month='+app.localday()[:7]);assert cal.status_code==200,cal.text
        assert [x for x in cal.json() if x['day']==app.localday()][0]['record']['mood']=='great'
        exam=t.post('/api/exams',json={'subject':'math','title':'李林六套1','exam_date':app.localday(),'score':122});assert exam.status_code==200,exam.text
        assert t.get('/api/analytics').json()['exams'][0]['score']==122
        csv_bytes=b'title,front,back\nmandate,meaning?,order\n'
        imported=t.post('/api/import',data={'subject':'english','kind':'vocab'},files={'file':('words.csv',csv_bytes,'text/csv')});assert imported.status_code==200,imported.text
        assert imported.json()['imported']==1
        assert len(t.get('/api/cards').json())==2
        png=b'\x89PNG\r\n\x1a\n'+b'fake-bytes-for-test'
        upload=t.post('/api/upload',files={'file':('test.png',png,'image/png')});assert upload.status_code==200,upload.text
        assert t.get('/api/uploads/'+upload.json()['id']).status_code==200
        backup=t.get('/api/export');assert backup.status_code==200
        import zipfile
        with zipfile.ZipFile(io.BytesIO(backup.content)) as z:
            assert 'study.sqlite3' in z.namelist() and any(x.startswith('uploads/') for x in z.namelist())
        assert t.delete('/api/entries/'+eid).status_code==200
        assert len(t.get('/api/cards').json())==1
        assert t.post('/api/logout').status_code==200
        assert t.get('/api/dashboard').status_code==401
print('ALL API SMOKE TESTS PASSED')
