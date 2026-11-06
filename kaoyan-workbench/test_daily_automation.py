import io,json,os,sqlite3,subprocess,sys,tempfile,zipfile
from pathlib import Path
from fastapi.testclient import TestClient

with tempfile.TemporaryDirectory() as folder:
    os.environ.update(DATA_DIR=folder,ADMIN_USERNAME='admin',ADMIN_PASSWORD='isolated-automation-test-12345',COOKIE_SECURE='false')
    con=sqlite3.connect(Path(folder)/'study.sqlite3')
    con.execute("CREATE TABLE daily(day TEXT PRIMARY KEY,mood TEXT NOT NULL DEFAULT '',completion_level INTEGER NOT NULL DEFAULT 0,checked INTEGER NOT NULL DEFAULT 0,win TEXT NOT NULL DEFAULT '',obstacle TEXT NOT NULL DEFAULT '',tomorrow TEXT NOT NULL DEFAULT '',updated_at TEXT NOT NULL)")
    legacy=('2001-02-03','sad',4,1,'旧复盘原文','旧卡点','旧计划','2001-02-03T00:00:00+00:00')
    con.execute('INSERT INTO daily VALUES(?,?,?,?,?,?,?,?)',legacy);con.commit();con.close()
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import app
    checks=[]
    def check(name,value):
        assert value,name;checks.append(name)
    with TestClient(app.app) as t:
        check('preview_requires_login',t.post('/api/daily/2001-02-04/preview',json={'reflection':'很开心'}).status_code==401)
        assert t.post('/api/login',json={'username':'admin','password':'isolated-automation-test-12345'}).status_code==200
        old=t.get('/api/daily/2001-02-03').json()['record']
        check('additive_migration_keeps_all_legacy_fields',tuple(old[k] for k in ('day','mood','completion_level','checked','win','obstacle','tomorrow','updated_at'))==legacy)
        check('legacy_manual_values_preserved',old['mood_mode']=='manual' and old['auto_metrics']==0)
        app.initialize();check('migration_idempotent',t.get('/api/daily/2001-02-03').json()['record']==old)
        day='2001-02-04'
        def preview(text,**kw):
            r=t.post('/api/daily/'+day+'/preview',json={'reflection':text,**kw});assert r.status_code==200,r.text;return r.json()
        check('short_positive',preview('很开心')['mood']=='great')
        check('length_does_not_determine_mood',preview('很开心。'+'今天整理热力学笔记。'*100)['mood']=='great')
        check('long_neutral_notes_do_not_invent_mood',preview('今天记录了积分的换元方法。'*100)['mood']=='')
        check('negative_emotion',preview('今天很难过，想哭。')['mood']=='sad')
        check('negative_with_completed_study',preview('今天所有题都做完了，但心情很低落。')['mood']=='bad')
        check('negated_positive',preview('我今天不开心')['mood']=='bad')
        check('negated_negative',preview('今天并不难过')['mood']=='')
        check('double_negative',preview('没有不开心')['mood']=='')
        check('mixed_emotions',preview('虽然很累，但是挺开心')['mood']=='neutral')
        check('future_plan_excluded',preview('今天做了数学。明天希望很开心。')['mood']=='')
        check('tomorrow_field_excluded',preview('今天做了数学',tomorrow='明天很难过也要继续')['mood']=='')
        check('preview_never_saves',t.get('/api/daily/'+day).json()['record'] is None)
        check('empty_mood_unknown',preview('')['mood']=='')
        check('no_tasks_has_no_percentage',preview('开心')['completion_percent'] is None)
        saved=t.put('/api/daily/'+day,json={'reflection':'今天很难过，但仍完成了计划'}).json()
        check('reflection_auto_saved',saved['mood_mode']=='auto' and saved['auto_metrics']==1 and saved['reflection']=='今天很难过，但仍完成了计划')
        tasks=[]
        for i in range(4):
            tasks.append(t.post('/api/tasks',json={'title':'task '+str(i),'due_date':day}).json()['id'])
        for task in tasks[:3]:assert t.patch('/api/tasks/'+task,json={'done':True}).status_code==200
        result=t.get('/api/daily/'+day).json()
        check('task_volume_from_actual_counts',result['summary']['task_count']==4 and result['summary']['workload']=='适中')
        check('completion_75_percent',result['summary']['completion_percent']==75 and result['record']['completion_level']==3 and result['record']['checked']==0)
        check('mood_independent_of_completion',result['record']['mood']=='sad')
        t.patch('/api/tasks/'+tasks[3],json={'done':True})
        result=t.get('/api/daily/'+day).json()
        check('all_tasks_auto_check_persisted',result['record']['checked']==1 and result['record']['completion_level']==4)
        t.patch('/api/tasks/'+tasks[3],json={'done':False})
        check('uncheck_task_auto_unchecks_day',t.get('/api/daily/'+day).json()['record']['checked']==0)
        t.patch('/api/tasks/'+tasks[3],json={'due_date':'2001-02-05'})
        check('moving_task_syncs_both_days',t.get('/api/daily/'+day).json()['record']['checked']==1)
        t.delete('/api/tasks/'+tasks[0])
        check('delete_updates_counts',t.get('/api/daily/'+day).json()['summary']['task_count']==2)
        automatic_without_note=t.get('/api/calendar?month=2001-02').json()[4]
        check('no_reflection_tasks_still_count',automatic_without_note['summary']['task_count']==1)
        manual=t.put('/api/daily/'+day,json={'reflection':'很开心','mood_mode':'manual','mood':'bad','auto_metrics':False,'completion_level':2,'checked':False}).json()
        check('optional_correction_persists',manual['mood']=='bad' and manual['mood_mode']=='manual' and manual['auto_metrics']==0 and manual['completion_level']==2)
        check('manual_level_reaches_calendar',next(x for x in t.get('/api/calendar?month=2001-02').json() if x['day']==day)['summary']['completion_level']==2)
        t.patch('/api/tasks/'+tasks[1],json={'done':False})
        check('manual_setting_not_overwritten_by_tasks',t.get('/api/daily/'+day).json()['record']['completion_level']==2)
        back=t.put('/api/daily/'+day,json={'reflection':'现在心情不错','mood_mode':'auto','auto_metrics':True}).json()
        check('switch_back_to_automatic',back['mood']=='good' and back['summary']['completion_percent']==50)
        check('too_long_reflection_rejected',t.put('/api/daily/'+day,json={'reflection':'字'*20001}).status_code==422)
        check('invalid_mode_rejected',t.put('/api/daily/'+day,json={'mood_mode':'unknown'}).status_code==422)
        e=t.post('/api/entries',json={'subject':'english','title':'timezone fixture'}).json()
        with app.db() as c:
            c.execute('UPDATE entries SET created_at=? WHERE id=?',('2002-03-03T16:30:00+00:00',e['id']))
        check('late_night_counts_use_local_date',t.get('/api/daily/2002-03-04').json()['entries_created']==1 and t.get('/api/daily/2002-03-03').json()['entries_created']==0)
        # SQLite persistence after a new connection, plus export contains migrated fields.
        with app.db() as c:
            record=dict(c.execute('SELECT * FROM daily WHERE day=?',(day,)).fetchone())
        check('new_connection_persistence',record['reflection']=='现在心情不错' and record['mood']=='good')
        backup=t.get('/api/export')
        with zipfile.ZipFile(io.BytesIO(backup.content)) as z:
            path=Path(folder)/'restored.sqlite3';path.write_bytes(z.read('study.sqlite3'))
        c=sqlite3.connect(path)
        check('backup_contains_reflection_and_modes',c.execute('SELECT reflection,mood_mode,auto_metrics FROM daily WHERE day=?',(day,)).fetchone()==('现在心情不错','auto',1));c.close()
    print(json.dumps({'result':'PASS','count':len(checks),'checks':checks},ensure_ascii=False))
