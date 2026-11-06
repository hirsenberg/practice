'use strict';
const $ = (s, root=document) => root.querySelector(s);
const $$ = (s, root=document) => [...root.querySelectorAll(s)];
const SUBJECTS = {
  math:{name:'数学一',short:'数学',icon:'∑',color:'#8368a2'},
  english:{name:'英语一',short:'英语',icon:'Aa',color:'#6b8dbd'},
  politics:{name:'思想政治理论',short:'政治',icon:'✦',color:'#c49565'},
  thermo:{name:'813 工程热力学',short:'813',icon:'♨',color:'#59977e'}
};
const KINDS={note:'知识笔记',vocab:'单词',phrase:'短语',sentence:'句式',article:'真题精读',problem:'错题 / 原题',concept:'概念辨析',essay:'大题 / 作文',qa:'问答 / 名词解释',formula:'公式 / 二级结论'};
const MOODS={great:['😄','很好'],good:['🙂','不错'],neutral:['😐','一般'],bad:['😞','低落'],sad:['😭','难过']};
const RATINGS={again:['忘记了','尽快重学'],hard:['很吃力','较短间隔'],good:['想起来了','正常复习'],easy:['非常熟练','延长间隔']};
const state={page:'dashboard',subject:'',month:new Date().toISOString().slice(0,7),today:'',examDay:'2026-12-19',entries:[],cards:[],reviewQueue:[],reviewIndex:0,reviewAll:false,reviewSubject:'english',reviewVisible:false,reviewHints:false,reviewAttempt:'',attachments:[],editEntryId:null,selectedMood:'',selectedLevel:0,selectedChecked:false,analyticsSubject:'math'};
const esc=v=>String(v??'').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const cut=(s,n=80)=>String(s??'').length>n?String(s).slice(0,n)+'…':String(s??'');
const niceDate=s=>s?`${s.slice(5,7)}月${s.slice(8,10)}日`:'';
const subj=s=>SUBJECTS[s]?.name || '未分类';
const subjectBadge=s=>`<span class="badge">${esc(subj(s))}</span>`;
const subjectIcon=s=>`<span class="subject-icon subject-${s||'math'}">${esc(SUBJECTS[s]?.icon||'◈')}</span>`;
const typeBadge=k=>`<span class="badge blue">${esc(KINDS[k]||k)}</span>`;
const dayOffset=(date,offset)=>{const d=new Date(date+'T12:00:00');d.setDate(d.getDate()+offset);return d.toISOString().slice(0,10)};
const daysToExam=()=>Math.max(0,Math.round((new Date(state.examDay+'T12:00:00')-new Date(state.today+'T12:00:00'))/86400000));
const iconMap={dashboard:'▦',knowledge:'▤',review:'◉',mistakes:'⌁',tasks:'☑',calendar:'▦',exams:'▥',analytics:'◫',settings:'⚙'};
let toastTimer;
function toast(message,error=false){const root=$('#toast-root');root.innerHTML=`<div class="toast ${error?'error':''}">${esc(message)}</div>`;clearTimeout(toastTimer);toastTimer=setTimeout(()=>root.innerHTML='',3800)}
// Private read cache is kept only in this tab's memory and cleared on every write/logout.
const readCache=new Map(),pendingReads=new Map();
let dataEpoch=0,activeNavigation=0,sessionReady=false,warmTimer;
const READ_TTL=20000;
function invalidateReads(){dataEpoch++;readCache.clear();pendingReads.clear()}
async function api(path,opts={}){
 const method=(opts.method||'GET').toUpperCase();
 const cacheable=method==='GET'&&path!=='/me';
 const write=method!=='GET'&&!path.endsWith('/preview');
 if(write)invalidateReads();
 const epoch=dataEpoch;
 if(cacheable){
  const cached=readCache.get(path);
  if(cached&&Date.now()-cached.at<READ_TTL)return structuredClone(cached.value);
  const pending=pendingReads.get(path);
  if(pending?.epoch===epoch)return structuredClone(await pending.promise);
 }
 const request=(async()=>{
  const conf={credentials:'same-origin',...opts};
  if(opts.body&&!(opts.body instanceof FormData))conf.headers={'Content-Type':'application/json',...(opts.headers||{})};
  let res;
  try{res=await fetch('/api'+path,conf)}catch(e){throw new Error('无法连接服务器，请检查网络或服务状态')}
  if(res.status===401&&path!=='/login'){invalidateReads();showLogin();throw new Error('登录已失效，请重新登录')}
  const value=await res.json().catch(()=>null);
  if(!res.ok)throw new Error(typeof value?.detail==='string'?value.detail:`请求失败 (${res.status})`);
  if(write)invalidateReads();
  if(cacheable&&epoch===dataEpoch)readCache.set(path,{at:Date.now(),value});
  return value;
 })();
 if(cacheable)pendingReads.set(path,{epoch,promise:request});
 try{return structuredClone(await request)}finally{if(pendingReads.get(path)?.promise===request)pendingReads.delete(path)}
}
function warmNavigation(){
 clearTimeout(warmTimer);const epoch=dataEpoch;
 warmTimer=setTimeout(async()=>{
  const paths=['/review/session','/tasks','/entries','/exams','/analytics'];
  async function worker(){while(paths.length&&sessionReady&&epoch===dataEpoch&&!document.hidden){const path=paths.shift();try{await api(path)}catch(e){}}}
  await Promise.all([worker(),worker()]);
 },200);
}

function md(text){
 if(!text)return '<p class="muted small">暂无内容</p>';
 if(!window.marked||!window.DOMPurify)return `<div style="white-space:pre-wrap">${esc(text)}</div>`;
 // Protect LaTeX before Markdown consumes backslashes, underscores or matrix newlines.
 const formulas=[],prefix='KYMATH'+crypto.randomUUID().replaceAll('-','');
 const protectedText=String(text).replace(/```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]*`|\$\$([\s\S]*?)\$\$|\\\[([\s\S]*?)\\\]|\\\(([\s\S]*?)\\\)|(?<!\\)\$([^$\n]+?)\$/g,(whole,dd,bracket,paren,single)=>{
  if(whole.startsWith('`')||whole.startsWith('~~~'))return whole;
  const latex=dd??bracket??paren??single,display=dd!==undefined||bracket!==undefined;
  let html=`<code class="math-source">${esc(whole)}</code>`;
  if(window.katex&&latex.length<=20000){try{html=window.katex.renderToString(latex,{displayMode:display,throwOnError:false,trust:false,maxExpand:1000,maxSize:20,strict:'ignore'})}catch(e){}}
  const token=prefix+formulas.length+'END';formulas.push({token,html});return token;
 });
 let html=window.DOMPurify.sanitize(window.marked.parse(protectedText,{breaks:true}),{USE_PROFILES:{html:true}});
 for(const formula of formulas)html=html.replaceAll(formula.token,formula.html);
 return html;
}
// md() already renders formulas; a second pass would misinterpret code and escaped dollars.
function mathify(element){}

function showLogin(){
 sessionReady=false;reviewPreferencesLoaded=false;reviewDrafts.clear();activeNavigation++;invalidateReads();clearTimeout(warmTimer);
  $('#app').innerHTML=`<div class="login-page"><div class="login-card"><div class="login-logo">✦</div><div class="eyebrow">PERSONAL STUDY SPACE</div><h1 class="heading">你的考研知识工作台</h1><p class="subtitle">四科知识、错题回测、间隔记忆及每日复盘。所有记录持久保存在你自己的服务器上。</p><form id="login-form" class="stack mt24"><div class="field"><label>用户名</label><input class="input" name="username" autocomplete="username" value="admin" required></div><div class="field"><label>密码</label><input type="password" class="input" name="password" autocomplete="current-password" placeholder="服务器部署时设置的密码" required></div><button class="btn primary full" type="submit">登录工作台 →</button></form><p class="help mt16">仅限个人使用。首次使用或忘记密码时，请通过服务器终端设置密码。</p></div></div>`;
  $('#modal-root').innerHTML='';
}
const nav=[['dashboard','今日工作台'],['knowledge','四科知识库'],['review','记忆与回测'],['mistakes','错题与解析'],['tasks','今日任务'],['calendar','完成日历'],['exams','模拟考试'],['analytics','学习分析'],['settings','资料与设置']];
const PAGE_TITLES={dashboard:['今日工作台','学习任务、知识复习与当日掌握情况'],knowledge:['四科知识库','笔记、原题、答案、词汇和句式统一检索'],review:['记忆与回测','按科目分别复习，保存掌握状态和复查日期'],mistakes:['错题与解析','完整保留原题、个人卡点、推导过程和独立重做'],tasks:['今日任务','用最少的操作管理当日训练任务'],calendar:['学习日历','日期格深浅、完成对勾与真实心情记录'],exams:['模拟考试','记录成绩、时间、独立完成情况和失分'],analytics:['学习分析','复习效果、反复遗忘点和成绩趋势'],settings:['资料与设置','导入现有笔记、导出数据库和备份附件']};
function shell(){
 sessionReady=true;
  $('#app').innerHTML=`<div class="mobile-backdrop" id="mobile-backdrop" data-action="close-nav"></div><div class="shell"><aside class="sidebar" id="sidebar"><div class="brand"><div class="logo">✦</div><div><div class="brand-name">2027 考研</div><div class="brand-sub">个人知识与复习工作台</div></div></div><div class="nav-caption">WORKSPACE</div>${nav.map(([id,name],i)=>`${i===4?'<div class="nav-divider"></div><div class="nav-caption">PROGRESS</div>':''}<button class="nav-item" data-action="nav" data-page="${id}"><span class="nav-icon">${iconMap[id]}</span><span>${name}</span></button>`).join('')}<div class="sidebar-bottom"><div class="mini-exam"><div class="muted small">距 ${esc(state.examDay)} 初试（可配置）</div><strong id="days-sidebar">—</strong><div class="tiny muted">天 · 按实际掌握情况继续推进</div></div><div class="sidebar-note">SCUT · 080700 动力工程及工程热物理</div></div></aside><main class="main"><header class="topbar"><div class="row"><button class="btn ghost topmobile" data-action="open-nav" aria-label="展开菜单">☰</button><div><div class="page-header" id="page-title"></div><div class="page-sub" id="page-sub"></div></div></div><div class="top-action"><button class="btn hide-mobile" data-action="new-entry">＋ 添加知识</button><button class="btn primary" data-action="go-review">◉ 开始复习</button></div></header><div class="content" id="content"></div></main></div>`;
}
async function init(){
  try{let me=await api('/me');state.today=me.today;state.examDay=me.exam_day;state.month=state.today.slice(0,7);if(!me.authenticated){showLogin();return}shell();await navigate('dashboard')}
  catch(e){showLogin();toast(e.message,true)}
}
async function navigate(page,subject=''){
 const navId=++activeNavigation;
 if(subject)state.subject=subject;
 state.page=page;
 $('#sidebar')?.classList.remove('open');$('#mobile-backdrop')?.classList.remove('open');
 const [title,subtitle]=PAGE_TITLES[page]||PAGE_TITLES.dashboard;
 $('#page-title').textContent=title;$('#page-sub').textContent=subtitle;
 $('#days-sidebar').textContent=daysToExam();
 $$('.nav-item').forEach(e=>e.classList.toggle('active',e.dataset.page===page));
 const content=$('#content');content.classList.add('is-loading');content.setAttribute('aria-busy','true');
 if(!content.children.length)content.innerHTML='<div class="loading-skeleton" role="status" aria-label="正在加载"><div></div><div></div><div></div></div>';
 try{
  await ({dashboard:dashboardPage,knowledge:knowledgePage,review:reviewPage,mistakes:mistakesPage,tasks:tasksPage,calendar:calendarPage,exams:examsPage,analytics:analyticsPage,settings:settingsPage}[page]||dashboardPage)(navId);
  if(navId!==activeNavigation)return;
  content.classList.remove('route-enter');void content.offsetWidth;content.classList.add('route-enter');
  window.scrollTo({top:0,behavior:'instant'});warmNavigation();
 }catch(e){
  if(navId!==activeNavigation||!sessionReady)return;
  content.innerHTML=`<div class="empty"><strong>加载失败</strong><p>${esc(e.message)}</p><button class="btn" data-action="reload">重试</button></div>`;toast(e.message,true);
 }finally{if(navId===activeNavigation){content.classList.remove('is-loading');content.setAttribute('aria-busy','false')}}
}

function pageHero(eyebrow,title,subtitle,actions=''){return `<div class="row between wrap mb8"><div><div class="eyebrow">${eyebrow}</div><h1 class="heading">${title}</h1><p class="subtitle">${subtitle}</p></div>${actions}</div>`}
function empty(title,desc,action=''){return `<div class="empty"><div class="empty-icon">✧</div><strong>${title}</strong><p>${desc}</p>${action}</div>`}
function monthHeader(compact=false){return `<div class="row between mb8"><div class="section-title">${state.month.slice(0,4)}年 ${Number(state.month.slice(5))}月${compact?' · 学习足迹':''}</div><div class="row"><button class="icon-btn" data-action="month-prev" title="上个月">‹</button><button class="icon-btn" data-action="month-next" title="下个月">›</button></div></div>`}
function calendarGrid(days,compact=false){
 const first=new Date(state.month+'-01T12:00:00');const lead=(first.getDay()+6)%7;
 const cells=Array(lead).fill('<div class="cal-cell blank"></div>');
 for(const data of days){
   const d=data.day, r=data.record, total=data.tasks?.n||0, done=data.tasks?.done||0;
   const summary=data.summary;
   const level=summary.completion_level;
   const mood=MOODS[summary.mood]?.[0]||'';
   const check=summary.checked?'<span class="cal-check">✓</span>':'';
   cells.push(`<button class="cal-cell level-${level}${d===state.today?' today':''}" data-action="edit-day" data-day="${d}" title="${d}；任务量${summary.workload} ${total}项；完成${done}/${total}；复习${data.reviews}次；${esc(summary.mood_basis)}"><div class="row between"><span class="cal-number">${Number(d.slice(8))}</span><span class="cal-small">${data.reviews?'◉'+data.reviews:''}</span></div><div class="cal-status"><span class="cal-emoji">${mood}</span>${check}</div></button>`)
 }
 return `<div class="calendar ${compact?'compact':''}">${['一','二','三','四','五','六','日'].map(w=>`<div class="cal-weekday">${w}</div>`).join('')}${cells.join('')}</div>`
}
function legend(){return `<div class="row between wrap mt16"><span class="tiny muted">格子越深，代表当天的完成程度越高</span><div class="cal-legend">少 ${[0,1,2,3,4].map(n=>`<span class="heat-box level-${n}"></span>`).join('')} 多</div></div>`}
function taskItem(t){return `<div class="task-item ${t.done?'done':''}"><input type="checkbox" data-task-toggle="${esc(t.id)}" ${t.done?'checked':''} aria-label="完成任务"><div class="grow"><div class="task-title">${esc(t.title)}</div><div class="task-meta">${t.subject?esc(subj(t.subject))+' · ':''}${esc(t.due_date)}${t.notes?' · '+esc(cut(t.notes,45)):''}</div></div><button class="icon-btn" data-action="delete-task" data-id="${esc(t.id)}" title="删除任务">×</button></div>`}
function subjectOverview(d){return Object.entries(SUBJECTS).map(([id,s])=>{let n=(d.by_subject||[]).find(x=>x.subject===id)?.total||0, due=(d.due_by_subject||[]).find(x=>x.subject===id)?.total||0;return `<div class="subject-row">${subjectIcon(id)}<div class="grow"><h4>${s.name}</h4><small>${n} 条知识记录 · ${due} 张到期卡片</small></div><button class="btn small-btn" data-action="nav-subject" data-subject="${id}">进入 →</button></div>`}).join('')}
async function dashboardPage(navId=activeNavigation){
 const [d,cal]=await Promise.all([api('/dashboard'),api('/calendar?month='+state.month)]);if(navId!==activeNavigation)return;
 const taskDone=d.today_tasks.completed;
 const record=d.today_record;
 const todaySummary=d.today_summary;
 $('#content').innerHTML=`${pageHero('OVERVIEW',`今天，把知识真正变成自己的。`,`${esc(state.today)} · 距离初试还有 ${daysToExam()} 天`, `<button class="btn" data-action="edit-day" data-day="${state.today}">✎ 今日复盘</button>`)}
 <div class="grid grid4 mt24">
 ${[[d.due,'今日待回测','含到期未复习内容','◉'],[d.knowledge_count,'知识库条目','四科累计已保存','▤'],[d.overdue,'已逾期卡片','优先复习困难内容','↺'],[d.reviews_today,'今日回忆次数','每次检查都会记录','✓']].map(([n,label,hint,i])=>`<div class="card"><div class="stat"><div><div class="stat-name">${label}</div><div class="stat-value">${n}</div></div><div class="stat-icon">${i}</div></div><div class="stat-note">${hint}</div></div>`).join('')}</div>
 <div class="grid grid-main mt24">
  <div class="stack"><div class="card"><div class="section-head"><h3 class="section-title">今日回忆与任务</h3><button class="btn small-btn" data-action="go-review">开始复习 →</button></div><div class="row between"><div><div class="bold">${d.due} 张待复习卡片</div><div class="small muted mt6">优先检查到期知识，再进行新的录入。</div></div><span class="stat-icon">◉</span></div><div class="divider"></div><div class="section-head"><h4 class="section-title">今日完成 ${taskDone}/${d.today_tasks.total} · 待独立重做 ${d.redo_due}</h4><button class="btn small-btn" data-action="nav" data-page="tasks">查看全部</button></div>${d.tasks.length?d.tasks.slice(0,5).map(taskItem).join(''):empty('没有未完成任务','添加今天需要完成的整卷、背诵或综合训练。')}<form id="add-task-form" class="inline-form mt16"><div class="grow"><input class="input short" name="title" placeholder="添加一项任务，例如：813独立完成一套真题" required></div><input type="hidden" name="due_date" value="${state.today}"><button class="btn primary" type="submit">＋ 添加</button></form></div>
  <div class="card"><div class="section-head"><h3 class="section-title">四科知识入口</h3><button class="btn small-btn" data-action="nav" data-page="knowledge">浏览全部</button></div>${subjectOverview(d)}</div></div>
  <div class="stack"><div class="card">${monthHeader(true)}${calendarGrid(cal,true)}${legend()}<p class="help mt12">今日任务量：${todaySummary.workload} · ${todaySummary.task_count}项；${todaySummary.completion_percent===null?'尚未安排任务':'已完成 '+todaySummary.completion_percent+'%'}</p><div class="row between mt16"><span class="small muted">心情参考：${todaySummary.mood?MOODS[todaySummary.mood]?.[0]+' '+MOODS[todaySummary.mood]?.[1]:'写复盘后自动参考'}</span><button class="btn small-btn" data-action="nav" data-page="calendar">完整日历 →</button></div></div>
  <div class="card"><div class="section-head"><h3 class="section-title">反复出现的薄弱点</h3><button class="btn small-btn" data-action="nav" data-page="analytics">查看分析</button></div>${d.weak.length?d.weak.slice(0,5).map(x=>`<div class="subject-row">${subjectIcon(x.subject)}<div class="grow"><h4>${esc(cut(x.title||x.front,28))}</h4><small>${x.lapses} 次遗忘 · 下次 ${niceDate(x.due_date)}</small></div><span class="badge ${x.lapses>2?'red':'warn'}">需回测</span></div>`).join(''):empty('暂无反复遗忘记录','每次回忆后选择真实掌握程度，这里会自动识别薄弱知识。')}</div></div>
 </div>`;
}
function knowledgeTabs(){return `<div class="pill-group">${[['','全部学科'],...Object.entries(SUBJECTS).map(([id,s])=>[id,s.short])].map(([id,name])=>`<button class="pill ${state.subject===id?'active':''}" data-action="filter-subject" data-subject="${id}">${name}</button>`).join('')}</div>`}
async function knowledgePage(navId=activeNavigation){
 const entries=await api('/entries'+(state.subject?'?subject='+state.subject:''));if(navId!==activeNavigation)return;state.entries=entries;
 renderKnowledge(false);
}
function renderKnowledge(mistakes){
 const show=mistakes?state.entries.filter(e=>e.kind==='problem'):state.entries;
 $('#content').innerHTML=`${pageHero(mistakes?'ERROR BOOK':'KNOWLEDGE LIBRARY',mistakes?'每一道错题，都有完整档案。':'属于你自己的四科知识库。',mistakes?'上传原题、写下卡点，保存完整解析并安排独立重做。':'词汇、句式、阅读、公式、辨析和问答都能互相关联。',`<button class="btn primary" data-action="new-entry" ${mistakes?'data-kind="problem"':''}>＋ ${mistakes?'收录错题':'添加知识'}</button>`)}<div class="toolbar">${knowledgeTabs()}<div class="spacer"></div><input class="input short" id="entry-search" style="width:200px" placeholder="搜索标题、标签、正文…"><select id="kind-filter" class="input short" style="width:155px"><option value="">全部类型</option>${Object.entries(KINDS).map(([key,name])=>`<option value="${key}">${name}</option>`).join('')}</select><button class="btn" data-action="search-entries">筛选</button></div><div class="row between mb8"><span class="small muted" id="entry-count">${show.length} 条记录</span><span class="tiny muted">所有笔记可编辑，图片与公式均可保留</span></div><div id="entry-list" class="entry-list">${show.length?show.map(entryItem).join(''):empty('这里还没有知识条目','从一条真正需要复习的知识或错题开始。',`<button class="btn primary" data-action="new-entry" ${mistakes?'data-kind="problem"':''}>＋ 新建第一条记录</button>`)}</div><div id="entry-more" class="row mt16" style="justify-content:center" ${state.entries.length<200?'hidden':''}><button class="btn" data-action="load-more-entries">加载更多</button></div>`;
}
function entryItem(e){return `<div class="entry-card"><div class="row" style="align-items:flex-start;min-width:0;flex:1">${subjectIcon(e.subject)}<div style="min-width:0"><div class="entry-title">${esc(e.title)}</div><div class="entry-description">${esc(cut(e.personal_block||e.content||e.question||e.analysis||e.answer,120))}</div><div class="entry-meta">${typeBadge(e.kind)}${e.chapter?`<span>${esc(e.chapter)}</span>`:''}${e.source?`<span>· ${esc(cut(e.source,35))}</span>`:''}${(e.tags||[]).slice(0,3).map(t=>`<span class="tag">${esc(t)}</span>`).join('')}</div></div></div><div class="entry-actions"><button class="btn small-btn" data-action="open-entry" data-id="${e.id}">查看</button><button class="btn small-btn" data-action="edit-entry" data-id="${e.id}">编辑</button></div></div>`}
async function mistakesPage(navId=activeNavigation){const entries=await api('/entries?kind=problem'+(state.subject?'&subject='+state.subject:''));if(navId!==activeNavigation)return;state.entries=entries;renderKnowledge(true)}
let entrySearchVersion=0;
async function renderFilteredEntries(append=false){
 const version=++entrySearchVersion,navId=activeNavigation;
 const query=($('#entry-search')?.value||'').trim(),kind=state.page==='mistakes'?'problem':$('#kind-filter')?.value||'';
 const params=new URLSearchParams();if(query)params.set('q',query);if(kind)params.set('kind',kind);if(state.subject)params.set('subject',state.subject);if(append)params.set('offset',state.entries.length);
 const list=$('#entry-list');list?.classList.add('is-loading');
 try{
  const rows=await api('/entries'+(params.size?'?'+params.toString():''));
  if(version!==entrySearchVersion||navId!==activeNavigation)return;
  state.entries=append?[...new Map([...state.entries,...rows].map(x=>[x.id,x])).values()]:rows;
  $('#entry-count').textContent=`已加载 ${state.entries.length} 条记录`;
  list.innerHTML=state.entries.length?state.entries.map(entryItem).join(''):empty('没有匹配的记录','可以尝试更换搜索词或者筛选条件。');
  $('#entry-more').hidden=rows.length<200;
 }catch(e){if(navId===activeNavigation)toast(e.message,true)}finally{if(version===entrySearchVersion&&navId===activeNavigation)list?.classList.remove('is-loading')}
}

const options=(mapping,selected)=>Object.entries(mapping).map(([key,label])=>`<option value="${key}" ${selected===key?'selected':''}>${esc(label.name||label)}</option>`).join('');
function field(name,label,value='',placeholder='',rows=0,extra=''){return `<div class="field ${extra}"><label for="f-${name}">${label}</label>${rows?`<textarea id="f-${name}" name="${name}" rows="${rows}" class="input" placeholder="${esc(placeholder)}">${esc(value)}</textarea>`:`<input id="f-${name}" name="${name}" class="input" value="${esc(value)}" placeholder="${esc(placeholder)}">`}</div>`}
function modal(title,body,foot='',wide=false){$('#modal-root').innerHTML=`<div class="modal-overlay" data-modal-backdrop="true"><div class="modal ${wide?'wide':''}" role="dialog" aria-modal="true" aria-label="${esc(title)}"><div class="modal-head"><h3>${esc(title)}</h3><button class="icon-btn" data-action="close-modal" aria-label="关闭">×</button></div><div class="modal-body">${body}</div>${foot?`<div class="modal-foot">${foot}</div>`:''}</div></div>`;mathify($('#modal-root'));}
function closeModal(){$('#modal-root').innerHTML='';state.editEntryId=null;}
function attachmentTiles(ids,editable){return ids.map(id=>`<div class="attachment"><a href="/api/uploads/${esc(id)}" target="_blank" rel="noopener"><img src="/api/uploads/${esc(id)}" alt="上传附件（如果是PDF，请点击打开）" loading="lazy" onerror="this.style.display='none'"><span>查看附件 ${esc(id.slice(0,7))}</span></a>${editable?`<button class="remove" type="button" data-action="remove-attachment" data-id="${esc(id)}">移除此附件引用</button>`:''}</div>`).join('')}
function openEditEntry(id='',kind=''){
 const e=state.entries.find(x=>x.id===id)||null;
 state.editEntryId=e?.id||null;state.attachments=[...(e?.attachment_ids||[])];
 const selectedSubj=e?.subject||(state.page==='review'?state.reviewSubject:state.subject)||'math';const selectedKind=e?.kind||kind||(selectedSubj==='english'?'vocab':'note');
 const body=`<form id="entry-form" class="stack"><div class="info">输入一次，后续可以继续编辑、生成记忆卡并被到期复习系统调用。数学、专业课公式可用 <span class="inline-code">$...$</span> 或 <span class="inline-code">$$...$$</span>。</div>
 <div class="form-grid"><div class="field"><label>学科</label><select class="input" name="subject">${options(SUBJECTS,selectedSubj)}</select></div><div class="field"><label>知识类型</label><select class="input" name="kind">${options(KINDS,selectedKind)}</select></div>
 ${field('title','标题 *',e?.title||'','例：傅里叶级数的系数计算',0,'span2')}
 ${field('chapter','章节 / 知识点',e?.chapter||'','例：高数 · 无穷级数')}
 ${field('source','来源',e?.source||'','例：2025合工大超越 · 第16题')}
 ${field('tags','标签（逗号分隔）',(e?.tags||[]).join(', '),'例：易混,证明,错题',0,'span2')}
 ${field('content','知识正文 / 文章 / 原始笔记',e?.content||'','支持 Markdown 和 LaTeX，可保存完整精读与知识解析',5,'span2')}
 ${field('question','提问 / 正面 / 原题文字',e?.question||'','记忆卡将优先使用这里的内容作为正面',3,'span2')}
 ${field('answer','答案 / 背面 / 标准表述',e?.answer||'','独立回忆后才显示的答案',5,'span2')}
 ${field('hints','分层提示 / 大题关键词',e?.hints||'','政治大题可填写框架和关键词；复习时先显示提示再看答案',3,'span2')}
 ${field('analysis','完整解题过程 / 选项辨析',e?.analysis||'','数学请完整写出推导，政治记录为什么错误选项不对',5,'span2')}
 ${field('personal_block','我的卡点 / 易错原因',e?.personal_block||'','例：理解过程但会忘记在区间端点重新判断',3,'span2')}
 <details class="span2" id="english-entry-fields" ${selectedSubj==='english'?'open':'hidden'}><summary class="weight-600">英语补充信息</summary><div class="stack mt12">${field('article_title','出自文章',e?.article_title||'','文章标题或出处')}${field('phrases','相关词组 / 搭配',e?.phrases||'','支持Markdown，一行一条',3)}${field('extra_meanings','额外释义',e?.extra_meanings||'','补充的释义与用法',3)}${field('rare_meanings','熟词僻义',e?.rare_meanings||'','熟悉词汇的不常见含义',3)}${field('review_notes','复习备注',e?.review_notes||'','自己的补充记录',3)}</div></details>
 <div class="field"><label>错误类型（数学可选）</label><select class="input" name="error_type"><option value="">不标记</option>${[['R','R · 识别错误'],['K','K · 知识欠缺'],['C','C · 计算失误']].map(([v,label])=>`<option value="${v}" ${e?.error_type===v?'selected':''}>${label}</option>`).join('')}</select></div><div class="field"><label>卡片复习形式</label><select class="input" name="card_type">${options({recall:'一般回忆',spelling:'拼写检查',outline:'提纲 / 关键词背诵',redo:'数学独立重做',formula:'公式推导'},selectedKind==='problem'?'redo':selectedKind==='formula'?'formula':selectedKind==='essay'?'outline':'recall')}</select></div>
 <div class="field span2"><label>原题截图、PDF或其他附件</label><input type="file" class="input" id="entry-file" accept="image/png,image/jpeg,image/webp,image/gif,application/pdf"><div class="help">支持图片、PDF，每个文件最多 12MB；上传后会持久保存在服务器。</div><div class="attachments" id="attachment-list">${attachmentTiles(state.attachments,true)}</div></div>
 <div class="span2"><label class="checklabel"><input type="checkbox" name="make_card" ${id?'':'checked'}> 同时加入记忆卡 / 错题回测（需要填写答案或解析）</label><p class="help">只想保存资料时可取消勾选。编辑已有条目会同步更新关联卡；同一条目的相同类型卡片不会重复创建。</p></div>
 </div><div class="row between wrap"><button type="button" class="btn" data-action="preview-entry">预览文字和公式</button><div class="row"><button type="button" class="btn" data-action="close-modal">取消</button><button type="submit" class="btn primary">${id?'保存修改':'保存知识'} →</button></div></div><div id="entry-preview" class="markdown-preview hidden"></div></form>`;
 modal(id?'编辑知识条目':'新增知识条目',body,'',true);
}
function openEntryDetail(id){const e=state.entries.find(x=>x.id===id);if(!e)return;const section=(label,v)=>v?`<div class="mt16"><div class="weight-600 small mb8">${label}</div><div class="md-render">${md(v)}</div></div>`:'';
 const body=`<div class="row wrap">${subjectBadge(e.subject)}${typeBadge(e.kind)}${e.error_type?`<span class="badge warn">${e.error_type} 型错误</span>`:''}</div><h2 style="font-size:21px;margin:16px 0 8px">${esc(e.title)}</h2><div class="small muted">${esc([e.chapter,e.source].filter(Boolean).join(' · '))}</div>${(e.tags||[]).map(x=>`<span class="tag">${esc(x)}</span>`).join('')}${section('知识正文 / 真题原文',e.content)}${section('提问 / 原题',e.question)}${section('标准答案',e.answer)}${section('关键词 / 分层提示',e.hints)}${section('完整解析 / 辨析',e.analysis)}${section('个人卡点',e.personal_block)}${section('出自文章',e.article_title)}${section('相关词组',e.phrases)}${section('额外释义',e.extra_meanings)}${section('熟词僻义',e.rare_meanings)}${section('复习备注',e.review_notes)}${e.attachment_ids?.length?`<div class="mt16"><div class="weight-600 small mb8">附件</div><div class="attachments">${attachmentTiles(e.attachment_ids,false)}</div></div>`:''}`;
 modal('知识档案',body,`<button class="btn danger" data-action="delete-entry" data-id="${id}">删除</button><div class="spacer"></div><button class="btn" data-action="new-card-from-entry" data-id="${id}">＋ 生成回忆卡</button><button class="btn primary" data-action="edit-entry" data-id="${id}">编辑内容</button>`,true)
}
const REVIEW_DEFAULTS={last_subject:'english',english_kinds:['vocab'],english_mode:'review',english_sections:['source','phrases','extra_meanings','rare_meanings','content','notes'],english_shortcut:'Enter',math_group:'knowledge'};
const ENGLISH_GROUPS=[['vocab','单词',['vocab']],['phrase','词组',['phrase']],['sentence','句式',['sentence']],['article','文章 / 笔记',['article','note']],['other','其他',['concept','essay','qa','formula']]];
const ENGLISH_SECTIONS={source:'文章来源',phrases:'相关词组',extra_meanings:'额外释义',rare_meanings:'熟词僻义',content:'原笔记补充',notes:'备注'};
let reviewPreferences={...REVIEW_DEFAULTS},reviewPreferencesLoaded=false,reviewPrefsWrite=Promise.resolve();
const reviewDrafts=new Map();
const reviewIncludeFuture={english:false,math:false,politics:false,thermo:false};
function persistReviewPreferences(){
 const snapshot=structuredClone(reviewPreferences);
 reviewPrefsWrite=reviewPrefsWrite.catch(()=>{}).then(()=>api('/review/preferences',{method:'PUT',body:JSON.stringify(snapshot)}));
 reviewPrefsWrite.catch(e=>toast('复习设置未保存：'+e.message,true));return reviewPrefsWrite;
}
function reviewQuery(){
 const params=new URLSearchParams({subject:state.reviewSubject,due_only:String(!state.reviewAll),limit:'2000'});
 if(state.reviewSubject==='english')params.set('kinds',reviewPreferences.english_kinds.join(','));
 if(state.reviewSubject==='math')params.set('review_group',reviewPreferences.math_group);
 return '/cards?'+params;
}
async function reviewPage(navId=activeNavigation){
 let queue;
 const requested=state.reviewRequestedSubject;state.reviewRequestedSubject='';
 if(!reviewPreferencesLoaded){
  const snapshot=await api('/review/session'+(SUBJECTS[requested]?'?subject='+requested:''));if(navId!==activeNavigation)return;
  reviewPreferences={...REVIEW_DEFAULTS,...snapshot.preferences};reviewPreferencesLoaded=true;state.reviewSubject=snapshot.subject;queue=snapshot.cards;
 }else{
  if(SUBJECTS[requested])state.reviewSubject=requested;
  if(!SUBJECTS[state.reviewSubject])state.reviewSubject='english';
  state.reviewAll=reviewIncludeFuture[state.reviewSubject];
  queue=state.reviewSubject==='english'&&!reviewPreferences.english_kinds.length?[]:await api(reviewQuery());
 }
 if(navId!==activeNavigation)return;
 if(SUBJECTS[requested]){reviewPreferences.last_subject=requested;persistReviewPreferences()}
 state.reviewQueue=queue;state.reviewIndex=0;state.reviewVisible=false;state.reviewHints=false;state.reviewAttempt='';renderReview();
}

function reviewHeader(){
 const subject=state.reviewSubject;
 let controls='';
 if(subject==='english')controls=`<div class="toolbar"><div class="pill-group"><button class="pill ${reviewPreferences.english_mode==='review'?'active':''}" data-action="english-mode" data-mode="review">单词复习</button><button class="pill ${reviewPreferences.english_mode==='screen'?'active':''}" data-action="english-mode" data-mode="screen">快速筛查</button></div><span class="small muted">${esc(reviewPreferences.english_shortcut)}：熟记并下一词</span></div><div class="row wrap mb8">${ENGLISH_GROUPS.map(([id,label,kinds])=>`<label class="checklabel"><input type="checkbox" data-english-kind="${id}" ${kinds.some(k=>reviewPreferences.english_kinds.includes(k))?'checked':''}>${label}</label>`).join('')}</div><details class="review-options mb8"><summary>显示部分与自定义快捷键</summary><div class="row wrap mt12">${Object.entries(ENGLISH_SECTIONS).map(([key,label])=>`<label class="checklabel"><input type="checkbox" data-english-section="${key}" ${reviewPreferences.english_sections.includes(key)?'checked':''}>${label}</label>`).join('')}</div><form id="review-shortcut-form" class="row wrap mt12"><label for="english-shortcut">熟记并下一词：</label><input id="english-shortcut" class="input short" name="shortcut" value="${esc(reviewPreferences.english_shortcut)}" maxlength="12" style="width:145px" aria-label="英语熟记快捷键"><button class="btn small-btn" type="submit">保存快捷键</button><span class="tiny muted">可用 Enter、Space、ArrowRight、ArrowDown 或单个字母 / 数字；输入备注时不触发。</span></form></details>`;
 if(subject==='math')controls=`<div class="toolbar"><div class="pill-group"><button class="pill ${reviewPreferences.math_group==='knowledge'?'active':''}" data-action="math-group" data-group="knowledge">复习知识点</button><button class="pill ${reviewPreferences.math_group==='problems'?'active':''}" data-action="math-group" data-group="problems">复习题目</button></div><span class="small muted">${reviewPreferences.math_group==='problems'?'先独立想思路，再展开解析对照':'先回想知识点，再展开内容核对'}</span></div>`;
 return `${pageHero('SUBJECT REVIEW',subj(subject)+' · 记忆与回测',subject==='english'?'以单词为主，答案、解析与补充信息集中查看。':subject==='math'?'知识点与题目分开复习，按真实掌握情况安排复查。':'按本科目进行知识检查。')}<div class="toolbar"><div class="pill-group" aria-label="复习科目">${Object.entries(SUBJECTS).map(([id,s])=>`<button class="pill ${subject===id?'active':''}" data-action="review-subject" data-subject="${id}">${s.short}</button>`).join('')}</div><div class="spacer"></div><label class="checklabel"><input type="checkbox" id="review-include-future" ${state.reviewAll?'checked':''}> 包含未到期卡片</label></div>${controls}`;
}
function reviewNotesValue(card){return reviewDrafts.has(card.id)?reviewDrafts.get(card.id):card.entry_id?(card.entry_review_notes||''):(card.review_notes||'')}
function englishAnswer(card){
 const answer=card.back||card.entry_answer||'',analysis=card.entry_analysis||'';
 let html=`<section class="review-answer"><h3 class="section-title">答案与解析</h3><div class="md-render mt12">${md(answer)}</div>${analysis&&analysis!==answer&&!answer.includes(analysis)?`<div class="md-render mt16">${md(analysis)}</div>`:''}${card.hints&&card.hints!==analysis?`<div class="md-render mt12">${md(card.hints)}</div>`:''}</section>`;
 const selected=reviewPreferences.english_sections;
 const details=[['source','出自文章 / 原始来源',[card.article_title,card.entry_source].filter(Boolean).join('\n\n')],['phrases','相关词组',card.phrases],['extra_meanings','额外释义',card.extra_meanings],['rare_meanings','熟词僻义',card.rare_meanings],['content','原笔记及补充资料',card.entry_content]];
 html+=details.filter(([key,,value])=>selected.includes(key)&&value&&value.trim()&&!(key==='content'&&answer.includes(value.trim()))).map(([key,label,value])=>`<section class="review-extra" data-review-section="${key}"><h3 class="section-title">${label}</h3><div class="md-render mt8">${md(value)}</div></section>`).join('');
 if(selected.includes('notes'))html+=`<form id="review-notes-form" data-card-id="${card.id}" class="review-extra stack"><div class="field"><label for="review-notes">备注 · 补充信息</label><textarea id="review-notes" name="notes" class="input" rows="3" maxlength="20000" placeholder="补充文章线索、词组、释义或自己的记忆提示…">${esc(reviewNotesValue(card))}</textarea></div><div class="row between wrap"><span class="tiny muted" id="review-notes-status">备注会随该知识条目保存；切到下一词时也会保存。</span><button type="submit" class="btn small-btn">保存备注</button></div></form>`;
 return html;
}
function renderReview(){
 const card=state.reviewQueue[state.reviewIndex],header=reviewHeader(),subject=state.reviewSubject;
 const englishVisible=state.reviewVisible||(subject==='english'&&reviewPreferences.english_mode==='review');
 if(!card){$('#content').innerHTML=header+empty(subject==='english'&&!reviewPreferences.english_kinds.length?'请勾选要复习的英语部分':'这一轮已完成',subject==='english'&&reviewPreferences.english_mode==='screen'?'未熟词仍保留在到期复习中，可切回单词复习。':'暂时没有本分类的待检查内容；可开启“包含未到期卡片”自选复习。',`<button class="btn primary" data-action="new-entry" ${subject==='english'?'data-kind="vocab"':subject==='math'&&reviewPreferences.math_group==='problems'?'data-kind="problem"':''}>＋ 录入${subject==='english'?'词汇':'知识'}</button>`);return}
 const progress=state.reviewIndex+1,total=state.reviewQueue.length;
 let body='',actions='';
 if(subject==='english'){
  body=`<div class="card review-card english-review"><div class="eyebrow">${reviewPreferences.english_mode==='screen'?'快速筛查':'英语词汇'}</div><div class="review-front md-render">${md(card.entry_title||card.front)}</div>${englishVisible?englishAnswer(card):'<p class="small muted">认识的词可直接按快捷键标记熟记；不确定时展开答案。</p><button class="btn primary full" data-action="reveal-card">展开答案与解析</button>'}</div>`;
  actions=`<div class="review-actions two-actions mt16">${englishVisible?`<button class="rating-btn r-again" data-action="rate-card" data-id="${card.id}" data-rating="again">需要复习<small>保留在到期复习中</small></button>`:'<button class="rating-btn" data-action="skip-card">暂时跳过<small>不改变掌握状态</small></button>'}<button class="rating-btn r-easy" data-action="rate-card" data-id="${card.id}" data-rating="easy">熟记并下一词<small>${esc(reviewPreferences.english_shortcut)} · 保存熟记状态</small></button></div>`;
 }else if(subject==='math'){
  const problem=reviewPreferences.math_group==='problems';
  body=`<div class="card review-card math-review"><div class="eyebrow">${problem?'复习题目 · 先独立想思路':'复习知识点'}</div><div class="review-front md-render">${md(card.front)}</div>${problem?attachmentTiles(JSON.parse(card.attachment_ids||'[]')):''}${problem?`<div class="field"><label for="review-attempt">我的思路（可选）</label><textarea class="input review-attempt" id="review-attempt" placeholder="先自己想解法；也可以只在纸上完成，不必输入。">${esc(state.reviewAttempt)}</textarea></div>`:'<p class="small muted">先回想定义、条件和结论，再展开核对。</p>'}${state.reviewVisible?`<section class="review-answer"><h3 class="section-title">${problem?'解析思路 · 对照检验':'知识内容 · 对照核查'}</h3><div class="md-render mt12">${md(card.back)}</div></section>`:`<button class="btn primary full" data-action="reveal-card">${problem?'展开解析思路':'展开知识内容'}</button>`}</div>`;
  actions=state.reviewVisible?`<div class="review-actions two-actions mt16"><button class="rating-btn r-again" data-action="rate-card" data-id="${card.id}" data-rating="needs_review">需要复习<small>进入待复查</small></button><button class="rating-btn r-easy" data-action="rate-card" data-id="${card.id}" data-rating="mastered">已掌握<small>安排后续复查</small></button></div>`:'<div class="row mt16"><button class="btn" data-action="skip-card">暂时跳过</button></div>';
 }else{
  body=`<div class="card review-card"><div class="review-front md-render">${md(card.front)}</div><textarea class="input review-attempt" id="review-attempt" placeholder="可选：记录独立回想的内容">${esc(state.reviewAttempt)}</textarea>${!state.reviewVisible?`${card.hints?`<button class="btn" data-action="reveal-hint">关键词提示</button>${state.reviewHints?`<div class="review-answer md-render">${md(card.hints)}</div>`:''}`:''}<button class="btn primary full" data-action="reveal-card">展开答案</button>`:`<div class="review-answer md-render">${md(card.back)}</div>`}</div>`;
  actions=state.reviewVisible?`<div class="review-actions mt16">${Object.entries(RATINGS).map(([rating,[label,hint]])=>`<button class="rating-btn r-${rating}" data-action="rate-card" data-id="${card.id}" data-rating="${rating}">${label}<small>${hint}</small></button>`).join('')}</div>`:'<button class="btn mt16" data-action="skip-card">暂时跳过</button>';
 }
 $('#content').innerHTML=header+`<div class="review-shell"><div class="row between small muted mb8"><span>${subjectBadge(card.subject)} ${card.mastery_status==='mastered'?'<span class="badge good">已掌握</span>':''}</span><span>第 ${progress} / ${total} ${subject==='english'?'词':'项'}</span></div><div class="progress mb8"><div class="progress-fill" style="width:${100*(progress-1)/total}%"></div></div>${body}${actions}</div>`;
}
async function saveCurrentReviewNotes(quiet=false){
 const card=state.reviewQueue[state.reviewIndex];if(!card||state.reviewSubject!=='english')return;
 const value=$('#review-notes')?.value??reviewNotesValue(card),original=card.entry_id?(card.entry_review_notes||''):(card.review_notes||'');
 if(value===original)return;
 const result=await api('/cards/'+card.id+'/notes',{method:'PATCH',body:JSON.stringify({notes:value})});
 for(const item of state.reviewQueue){if(item.id===card.id||(card.entry_id&&item.entry_id===card.entry_id)){if(card.entry_id)item.entry_review_notes=result.notes;else item.review_notes=result.notes;if(reviewDrafts.get(item.id)===result.notes)reviewDrafts.delete(item.id)}}
 if(!quiet)toast('备注已保存到服务器');
}
async function submitReview(rating,ident){
 if(state.reviewBusy)return;
 const card=state.reviewQueue[state.reviewIndex];if(!card||card.id!==ident)return;
 const navId=activeNavigation,subject=state.reviewSubject;
 state.reviewBusy=true;state.reviewAttempt=$('#review-attempt')?.value||state.reviewAttempt||'';
 const buttons=$$('[data-action="rate-card"], [data-action="skip-card"]');buttons.forEach(button=>button.disabled=true);
 try{
  await saveCurrentReviewNotes(true);
  const mode=subject==='english'&&reviewPreferences.english_mode==='screen'?'english_screening':subject==='math'?(reviewPreferences.math_group==='problems'?'math_problem':'math_knowledge'):'recall';
  const result=await api('/cards/'+ident+'/review',{method:'POST',body:JSON.stringify({rating,mode,typed_attempt:subject==='english'?'':state.reviewAttempt})});
  if(navId!==activeNavigation)return;
  Object.assign(card,{due_date:result.due_date,mastery_status:result.mastery_status});
  if(rating==='again'&&subject!=='math'&&!(subject==='english'&&reviewPreferences.english_mode==='screen'))state.reviewQueue.push(card);
  state.reviewIndex++;state.reviewVisible=false;state.reviewHints=false;state.reviewAttempt='';
  toast(rating==='again'||rating==='needs_review'?'已记录为需要复习':`已保存掌握状态 · 下次 ${result.due_date}`);renderReview();
 }catch(e){toast(e.message,true);if(navId===activeNavigation)buttons.forEach(button=>button.disabled=false)}finally{state.reviewBusy=false}
}
function handleReviewShortcut(e){
 if(e.defaultPrevented||e.isComposing||e.repeat||e.ctrlKey||e.altKey||e.metaKey||state.page!=='review'||state.reviewSubject!=='english'||$('#modal-root .modal'))return;
 if(e.target instanceof Element){
  if(e.target.closest('input,textarea,select,[contenteditable="true"]'))return;
  const focused=e.target.closest('button,a,summary');
  if(focused&&!focused.matches('.nav-item[data-page=review],[data-action=go-review]'))return;
 }
 const shortcut=reviewPreferences.english_shortcut,key=e.key===' '?'Space':e.key;
 if(key.toLowerCase()!==shortcut.toLowerCase())return;
 const card=state.reviewQueue[state.reviewIndex];if(!card)return;
 e.preventDefault();submitReview('easy',card.id);
}
async function tasksPage(navId=activeNavigation){
 const tasks=await api('/tasks');if(navId!==activeNavigation)return;const today=tasks.filter(x=>x.due_date===state.today),other=tasks.filter(x=>x.due_date!==state.today),done=today.filter(x=>x.done).length;
 $('#content').innerHTML=`${pageHero('TASKS','今日任务，简单记录。','整卷、长篇训练、背诵章节等适合作为任务；零散知识交给记忆系统。')}
 <div class="grid grid-main mt24"><div class="stack"><div class="card"><div class="section-head"><div><h3 class="section-title">${niceDate(state.today)} · 今日任务</h3><div class="small muted mt6">${done} / ${today.length} 项完成</div></div><span class="badge ${today.length&&done===today.length?'good':''}">完成率 ${today.length?Math.round(100*done/today.length):'—'}%</span></div><div class="progress mb8"><div class="progress-fill" style="width:${today.length?done/today.length*100:0}%"></div></div>${today.length?today.map(taskItem).join(''):empty('今天还没有安排任务','为今天添加训练任务，完成后直接打勾即可。')}<div class="divider"></div><form id="add-task-form" class="stack"><div class="field"><label>任务名称</label><input class="input" name="title" placeholder="例如：政治背诵手册第47—82页复背" required></div><div class="form-grid"><div class="field"><label>学科</label><select class="input" name="subject"><option value="">不限学科</option>${options(SUBJECTS,'')}</select></div><div class="field"><label>日期</label><input class="input" type="date" name="due_date" value="${state.today}" required></div></div><button class="btn primary" type="submit">＋ 添加任务</button></form></div></div><div class="stack"><div class="card"><div class="section-head"><h3 class="section-title">其他日期的任务</h3></div>${other.length?other.slice(0,40).map(taskItem).join(''):empty('暂无其他任务','可以提前安排之后的模拟卷或复查任务。')}</div><div class="card-soft"><div class="section-title">今日复盘</div><p class="small muted">晚间写几句话复盘，心情自动参考文字；任务量、完成比例和日历对勾会自动更新。</p><button class="btn primary" data-action="edit-day" data-day="${state.today}">打开今日复盘 →</button></div></div></div>`;
}
async function calendarPage(navId=activeNavigation){
 const days=await api('/calendar?month='+state.month);if(navId!==activeNavigation)return;
 const count=days.filter(d=>d.summary.checked).length;
 $('#content').innerHTML=`${pageHero('ACTIVITY CALENDAR','每一天，都留下一点痕迹。','写几句话做复盘，心情自动参考文字，完成情况自动跟随当天任务。',`<button class="btn primary" data-action="edit-day" data-day="${state.today}">＋ 记录今天</button>`)}<div class="grid grid-main mt24"><div class="card">${monthHeader()}${calendarGrid(days)}${legend()}<div class="info mt16">颜色按实际任务完成比例变化，任务全部完成会自动打勾。心情参考已保存的复盘文字，字数不决定心情；没有明确表达时先留空。原有手动记录仍保留。</div></div><div class="stack"><div class="card"><h3 class="section-title">本月记录</h3><div class="grid grid2 mt16"><div><div class="stat-value">${count}</div><div class="stat-name">标记完成的天数</div></div><div><div class="stat-value">${days.reduce((a,x)=>a+x.reviews,0)}</div><div class="stat-name">本月卡片回忆次数</div></div></div><div class="divider"></div><div class="small muted">点击任意日期，写下晚间复盘：</div><div class="row mt12">✅ <span>任务全部完成时自动打勾</span></div><div class="row mt12">🎨 <span>完成比例随任务勾选自动更新</span></div><div class="row mt12">😄 <span>心情参考文字，不用手动选择</span></div><div class="row mt12">✎ <span>一句话复盘，成果和卡点可选填写</span></div></div><div class="card-soft"><div class="section-title">不以打卡数量评判自己</div><p class="subtitle mt12">完成不好的日子也值得记录。日历的目的是帮助你观察复习节奏，而不是制造新的打卡压力。</p></div></div></div>`;
}
function dailySummaryHtml(s){
 const mood=s.mood?`${MOODS[s.mood]?.[0]||''} ${MOODS[s.mood]?.[1]||''}`:'暂不判断';
 const completion=s.task_count?`${s.completed_tasks}/${s.task_count} 项 · ${s.completion_percent}%`:'尚未安排任务';
 return `<div class="grid grid2"><div><div class="small muted">当天任务量</div><div class="weight-600 mt6">${esc(s.workload)} · ${s.task_count} 项</div></div><div><div class="small muted">实际完成</div><div class="weight-600 mt6">${completion}${s.checked?' ✓':''}</div></div><div><div class="small muted">${s.mood_mode==='manual'?'心情（你修正）':'心情参考 · 自动'}</div><div class="weight-600 mt6">${esc(mood)}</div></div><div><div class="small muted">复盘记录</div><div class="weight-600 mt6">${s.reflection_chars||0} 字</div></div></div><p class="help mt12">${esc(s.mood_basis)}。字数只统计记录量。</p>`;
}
function dailyPayload(form){
 const data=new FormData(form);
 return {reflection:data.get('reflection')||'',win:data.get('win')||'',obstacle:data.get('obstacle')||'',tomorrow:data.get('tomorrow')||'',mood_mode:data.get('mood_mode')||'auto',mood:form.querySelector('[name=mood]')?.value||'',auto_metrics:form.querySelector('[name=auto_metrics]').checked,completion_level:Number(form.querySelector('[name=completion_level]')?.value||0),checked:form.querySelector('#day-checked').checked};
}
let dailyPreviewTimer, dailyPreviewVersion=0;
function scheduleDailyPreview(form){
 clearTimeout(dailyPreviewTimer);const version=++dailyPreviewVersion;
 dailyPreviewTimer=setTimeout(()=>updateDailyPreview(form,version),450);
}
async function updateDailyPreview(form,version=++dailyPreviewVersion){
 if(!form?.isConnected)return;
 const automatic=form.querySelector('[name=auto_metrics]').checked;
 form.querySelector('[name=completion_level]').disabled=automatic;
 form.querySelector('#day-checked').disabled=automatic;
 form.querySelector('[name=mood]').disabled=form.querySelector('[name=mood_mode]').value==='auto';
 const target=form.querySelector('#daily-auto-summary');
 try{
  const summary=await api('/daily/'+form.dataset.day+'/preview',{method:'POST',body:JSON.stringify(dailyPayload(form))});
  if(form.isConnected&&version===dailyPreviewVersion)target.innerHTML=dailySummaryHtml(summary);
 }catch(e){if(form.isConnected&&version===dailyPreviewVersion)target.textContent='预览暂未更新：'+e.message+'；仍可尝试保存。'}
}
async function openDay(day){
 const d=await api('/daily/'+day);
 modal(`${day} · 晚间复盘`,dayEditor(day,d),'',false);
 updateDailyPreview($('#day-form'));
}
function dayEditor(day,d){
 const r=d.record||{},legacy=!!r.day&&!r.mood_basis;
 const mode=legacy?'auto':r.mood_mode||'auto',automatic=legacy||r.auto_metrics==null?true:!!r.auto_metrics;
 return `<form id="day-form" data-day="${day}" class="stack">
 <div class="subtitle">写下今天的状态，保存后自动整理心情和完成情况。不用逐项打分。</div>
 ${field('reflection','今晚复盘',r.reflection||'','例如：今天安排了数学和英语，做完了大半。虽然有点累，但解开了一道卡了很久的题，挺开心。',5)}
 <div id="daily-auto-summary" class="card-soft" aria-live="polite">${dailySummaryHtml(d.summary)}</div>
 <p class="help">任务量按“今日任务”的条数估算：1–2项少量，3–5项适中，6项起较多。完成比例来自任务勾选；任务的耗时和难度暂不估计。</p>
 <details ${(r.win||r.obstacle||r.tomorrow)?'open':''}><summary class="weight-600">补充成果、卡点和明日重点（可选）</summary><div class="stack mt16">
 ${field('win','今天完成了什么',r.win||'','可以不分开写，在上面的复盘里说清楚即可',2)}
 ${field('obstacle','卡点',r.obstacle||'','例如：专业课简答仍容易漏前提条件',2)}
 ${field('tomorrow','明天最重要的事',r.tomorrow||'','只写最重要的一两件',2)}
 </div></details>
 <details><summary class="weight-600">修正自动结果（可选）</summary><div class="stack mt16">
 <div class="field"><label>心情记录方式</label><select name="mood_mode" class="input"><option value="auto" ${mode==='auto'?'selected':''}>根据复盘文字自动参考</option><option value="manual" ${mode==='manual'?'selected':''}>由我修正</option></select></div>
 <div class="field"><label>修正心情</label><select name="mood" class="input" ${mode==='auto'?'disabled':''}><option value="">不记录心情</option>${Object.entries(MOODS).map(([key,[emoji,name]])=>`<option value="${key}" ${r.mood===key?'selected':''}>${emoji} ${name}</option>`).join('')}</select></div>
 <label class="checklabel"><input name="auto_metrics" type="checkbox" ${automatic?'checked':''}> 按当天任务自动更新完成程度和对勾</label>
 <div class="field"><label>手动完成程度（取消自动更新后可用）</label><select name="completion_level" class="input" ${automatic?'disabled':''}>${['未开始','少量','一半','大部分','全部'].map((v,i)=>`<option value="${i}" ${Number(r.completion_level||0)===i?'selected':''}>${v}</option>`).join('')}</select></div>
 <label class="checklabel"><input type="checkbox" id="day-checked" ${r.checked?'checked':''} ${automatic?'disabled':''}> 今日目标已完成</label>
 <p class="help">自动心情只是文字参考；积极与低落表达同时出现时会暂记为感受交织，不明确时留空。</p>
 </div></details>
 <div class="small muted">当天已复习 ${d.reviews} 次，新录入 ${d.entries_created} 条知识。复盘保存后刷新也会保留。</div>
 <div class="row" style="justify-content:flex-end"><button class="btn" type="button" data-action="close-modal">取消</button><button class="btn primary" type="submit">保存并自动整理 ✓</button></div></form>`;
}
async function examsPage(navId=activeNavigation){const exams=await api('/exams');if(navId!==activeNavigation)return;const filtered=exams.filter(x=>x.subject===state.analyticsSubject).reverse();
 $('#content').innerHTML=`${pageHero('MOCK EXAMS','模拟卷，是为了发现问题。','记录成绩趋势、时间和独立完成情况，不需要每天都刷卷。',`<button class="btn primary" data-action="new-exam">＋ 录入成绩</button>`)}<div class="grid grid-main mt24"><div class="stack"><div class="card"><div class="section-head"><h3 class="section-title">成绩趋势</h3><select id="exam-chart-subject" class="input short" style="max-width:160px">${options(SUBJECTS,state.analyticsSubject)}</select></div>${lineChart(filtered)}</div><div class="card"><div class="section-head"><h3 class="section-title">已录入试卷</h3><span class="small muted">共 ${exams.length} 套</span></div>${exams.length?exams.map(x=>`<div class="subject-row">${subjectIcon(x.subject)}<div class="grow"><h4>${esc(x.title)}</h4><small>${esc(x.exam_date)} · ${x.minutes?x.minutes+'分钟 · ':''}${x.independent?'独立完成':'非完全独立'} ${x.mistakes?' · '+esc(cut(x.mistakes,30)):''}</small></div><strong>${x.score===null?'—':x.score}<span class="muted small">/${x.max_score}</span></strong><button class="icon-btn" data-action="delete-exam" data-id="${x.id}" title="删除成绩">×</button></div>`).join(''):empty('还没有模拟考试记录','可以从最近一套已完成的试卷开始。')}</div></div><div class="stack"><div class="card-soft"><h3 class="section-title">成绩是复盘的起点</h3><p class="subtitle mt12">对每套卷子记录 R 识别、K 知识、C 计算等典型失分原因，并将需要独立重做的题目收进知识库。</p><button class="btn mt16" data-action="new-entry" data-kind="problem">＋ 从试卷录入错题</button></div></div></div>`}
function lineChart(data){if(!data.length)return '<div class="chart-empty">该科还没有成绩，录入后自动生成曲线。</div>';const valid=data.filter(x=>x.score!==null);if(!valid.length)return '<div class="chart-empty">尚无可显示的分数。</div>';const w=680,h=235,p=42;const top=Math.max(10,Math.ceil(Math.max(...valid.map(x=>x.max_score))/10)*10);const positions=valid.map((x,i)=>({x:p+(valid.length===1 ? 0.5 : i/(valid.length-1))*(w-2*p),y:h-p-x.score/top*(h-2*p),r:x}));let line=positions.map((s,i)=>(i?'L':'M')+s.x.toFixed(1)+' '+s.y.toFixed(1)).join(' ');return `<div class="chart-wrap"><svg viewBox="0 0 ${w} ${h}" role="img" aria-label="模拟成绩趋势图">${[0,.25,.5,.75,1].map(t=>`<line x1="${p}" x2="${w-p}" y1="${h-p-t*(h-2*p)}" y2="${h-p-t*(h-2*p)}" stroke="#e9efe8"/><text x="${p-9}" y="${h-p-t*(h-2*p)+4}" text-anchor="end" font-size="10" fill="#91a396">${Math.round(top*t)}</text>`).join('')}<path d="${line}" fill="none" stroke="#4f9672" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>${positions.map(s=>`<circle cx="${s.x}" cy="${s.y}" r="5" fill="#fff" stroke="#4f9672" stroke-width="3"><title>${esc(s.r.title)} ${s.r.score}/${s.r.max_score}</title></circle>`).join('')}${positions.filter((x,i)=>valid.length<6||i===0||i===valid.length-1||i%Math.ceil(valid.length/5)===0).map(s=>`<text x="${s.x}" y="${h-10}" text-anchor="middle" font-size="10" fill="#91a396">${esc(s.r.exam_date.slice(5))}</text>`).join('')}</svg></div><div class="small muted">按记录的绝对分数绘制，横轴为考试日期。不同满分的试卷请结合满分比较。</div>`}
function openExamModal(){modal('录入模拟卷成绩',`<form id="exam-form" class="stack"><div class="form-grid"><div class="field"><label>学科</label><select name="subject" class="input">${options(SUBJECTS,state.analyticsSubject)}</select></div><div class="field"><label>考试日期</label><input type="date" name="exam_date" class="input" value="${state.today}" required></div>${field('title','卷名 *','','例：李林六套卷 · 第3套',0,'span2')}<div class="field"><label>得分（可留空）</label><input type="number" name="score" class="input" min="0" step="0.5" placeholder="例如 127"></div><div class="field"><label>满分</label><input type="number" name="max_score" class="input" min="1" value="150"></div><div class="field"><label>用时（分钟）</label><input type="number" name="minutes" class="input" min="1" placeholder="可选"></div><div class="field"><label class="checklabel"><input type="checkbox" name="independent" checked> 整套独立完成</label></div>${field('mistakes','典型失分点 / 错误类型','','例：R审题漏条件，K傅里叶级数，C积分换元',3,'span2')}${field('notes','复盘小结','','这次哪里做得好，下一次如何补弱',3,'span2')}</div><div class="row" style="justify-content:flex-end"><button type="button" class="btn" data-action="close-modal">取消</button><button class="btn primary" type="submit">保存成绩</button></div></form>`)}
async function analyticsPage(navId=activeNavigation){const a=await api('/analytics');if(navId!==activeNavigation)return;const reviews=a.reviews;const successes=reviews.reduce((p,x)=>p+x.correct,0),total=reviews.reduce((p,x)=>p+x.n,0);
 $('#content').innerHTML=`${pageHero('INSIGHTS','不是记录多少，而是掌握多少。','统计来自真实卡片回忆和模拟卷，不会凭空填充学习数据。')}<div class="grid grid3 mt24"><div class="card"><div class="stat-name">近30天回忆次数</div><div class="stat-value">${total}</div><div class="stat-note">含重复练习与重做</div></div><div class="card"><div class="stat-name">近30天顺利回忆比例</div><div class="stat-value">${total?Math.round(100*successes/total)+'%':'—'}</div><div class="stat-note">评价为“想起来”或“熟练”的比例</div></div><div class="card"><div class="stat-name">已录模拟卷</div><div class="stat-value">${a.exams.length}</div><div class="stat-note">四科累计</div></div></div><div class="grid grid-main mt24"><div class="card"><h3 class="section-title mb8">反复遗忘 / 高优先级薄弱点</h3><p class="subtitle">优先展示多次遗忘，以及最近回忆困难的知识。</p>${a.weak.filter(x=>x.lapses>0||['again','hard'].includes(x.last_rating)).length?a.weak.filter(x=>x.lapses>0||['again','hard'].includes(x.last_rating)).slice(0,12).map(x=>`<div class="subject-row">${subjectIcon(x.subject)}<div class="grow"><h4>${esc(cut(x.title||x.front,38))}</h4><small>遗忘 ${x.lapses} 次 · ${x.reps} 次成功积累 · ${niceDate(x.due_date)} 复查</small></div><span class="badge ${x.lapses>2?'red':'warn'}">${x.last_rating==='again'?'尚未掌握':'待巩固'}</span></div>`).join(''):empty('暂时没有高频遗忘点','从主动回忆开始，经过几轮检测后，这里才会有可信的统计。')}</div><div class="stack"><div class="card"><h3 class="section-title mb8">近7天记忆练习</h3>${Array.from({length:7},(_,i)=>{const day=dayOffset(state.today,i-6),n=reviews.find(x=>x.day===day);const ratio=n?.n?(n.correct/n.n*100):0;return `<div class="row mt12"><span class="small muted" style="width:45px">${niceDate(day)}</span><div class="progress grow"><div class="progress-fill" style="width:${ratio}%"></div></div><span class="tiny muted" style="min-width:58px;text-align:right">${n?.n||0} 次</span></div>`}).join('')}<p class="help mt16">横条是本日顺利回忆的比例，不是任务完成率。</p><div class="divider"></div><h4 class="section-title mb8">近7天任务完成情况</h4>${Array.from({length:7},(_,i)=>{const day=dayOffset(state.today,i-6),t=a.task_progress.find(x=>x.day===day);const ratio=t?.total?(t.completed/t.total*100):0;return `<div class="row mt12"><span class="small muted" style="width:45px">${niceDate(day)}</span><div class="progress grow"><div class="progress-fill" style="width:${ratio}%"></div></div><span class="tiny muted" style="min-width:58px;text-align:right">${t?.completed||0}/${t?.total||0} 项</span></div>`}).join('')}<p class="help mt12">没有安排任务的日期不计为100%完成。</p></div><div class="card-soft"><h3 class="section-title">四科记忆进度</h3>${Object.entries(SUBJECTS).map(([id,s])=>{const n=a.by_subject.find(x=>x.subject===id);return `<div class="subject-row"><span class="grow">${s.short}</span><strong>${n?.mastered||0} / ${n?.total||0}</strong></div>`}).join('')}<p class="help">掌握卡片 / 全部卡片；至少3次成功积累且遗忘不超过1次。</p><p class="subtitle mt12">后续积累足够多的复习记录，就能比较不同科目的长期记忆情况，识别需要重新理解而非机械复背的知识。</p></div></div></div>`}
async function settingsPage(navId=activeNavigation){const [d,connection]=await Promise.all([api('/dashboard'),api('/integrations/status').catch(()=>({enabled:false}))]);if(navId!==activeNavigation)return;$('#content').innerHTML=`${pageHero('DATA & BACKUP','你的资料，属于你自己。','数据库和附件保存在服务器挂载的数据目录中，可随时打包备份。')}<div class="grid grid-main mt24"><div class="stack">${connection.enabled?`<div class="card"><h3 class="section-title">连接 ChatGPT 手机录题</h3><p class="subtitle mt12">在 ChatGPT 插件中添加自定义 MCP 服务器，选择 OAuth（动态注册 DCR），然后使用网站账号登录授权。日常直接在手机 Work 中拍照做题，再要求把整理好的文字和公式保存。</p><div class="field mt16"><label>服务器地址</label><input class="input" readonly value="${esc(connection.mcp_url)}" aria-label="MCP服务器地址"></div><div class="row wrap mt12"><button class="btn primary" data-action="copy-mcp-url" data-url="${esc(connection.mcp_url)}">复制连接地址</button><button class="btn" data-action="disconnect-mcp">撤销全部连接</button></div><p class="help">当前授权连接 ${connection.connections} 个。授权允许添加和检索知识、保存公式，不允许删除资料。临时域名变化后需要重新连接。</p></div>`:''}<div class="card"><h3 class="section-title">批量导入</h3><p class="subtitle mt12">支持 Markdown、TXT、UTF-8 CSV。Markdown 每个文件作为一条笔记导入；CSV 每一行可以自动建立知识条目和记忆卡。</p><form id="import-form" class="stack mt16"><div class="form-grid"><div class="field"><label>导入学科</label><select class="input" name="subject">${options(SUBJECTS,'english')}</select></div><div class="field"><label>归类为</label><select class="input" name="kind">${options(KINDS,'vocab')}</select></div></div><div class="field"><label>选择文件</label><input class="input" name="file" type="file" accept=".csv,.md,.markdown,.txt" required></div><button type="submit" class="btn primary">导入知识库</button></form><div class="info mt16">CSV建议表头：<span class="inline-code">title,front,back,chapter,content,source,tags</span><br>有 front/back 的行将自动生成记忆卡；空白行跳过。Notion中可先导出 Markdown/CSV。</div></div><div class="card"><h3 class="section-title">云服务器备份</h3><p class="subtitle mt12">导出 ZIP 包含 SQLite 数据库快照及所有附件。建议定期下载到电脑或其他安全位置，避免服务器故障丢失。</p><button class="btn primary mt16" data-action="export-backup">↓ 下载完整备份 ZIP</button><div class="info mt16">数据库存储目录为 <span class="inline-code">/data</span>（容器内）；宿主机为网站文件夹下 <span class="inline-code">data/</span>。不要将数据库备份或服务器密码公开。</div></div></div><div class="stack"><div class="card"><h3 class="section-title">修改密码</h3><form id="password-form" class="stack mt16"><input class="input" type="password" name="current_password" autocomplete="current-password" placeholder="当前密码" required><input class="input" type="password" name="new_password" autocomplete="new-password" placeholder="新密码（至少12字符）" minlength="12" required><button type="submit" class="btn primary">修改并重新登录</button></form><div class="divider"></div><h3 class="section-title">当前数据量</h3><div class="subject-row"><span class="grow">知识条目</span><strong>${d.knowledge_count}</strong></div><div class="subject-row"><span class="grow">记忆卡</span><strong>${d.card_total}</strong></div><div class="subject-row"><span class="grow">今天已回忆</span><strong>${d.reviews_today}</strong></div><div class="divider"></div><button class="btn full" data-action="logout">退出登录</button></div><div class="card-soft"><h3 class="section-title">学习逻辑</h3><p class="subtitle mt12">先回忆，再显示答案，再自评。忘记的内容缩短回测间隔；完成的内容逐步延长间隔。数学需要以独立重做为准。</p></div></div></div>`}
async function onAction(btn){
 const a=btn.dataset.action;
 try{
 switch(a){
  case 'copy-mcp-url':await navigator.clipboard.writeText(btn.dataset.url);toast('连接地址已复制');return;
  case 'disconnect-mcp':if(!confirm('撤销所有ChatGPT连接？已保存的题目和图片会保留。'))return;await api('/integrations/disconnect',{method:'POST',body:'{}'});toast('连接已撤销');return navigate('settings');
  case 'nav':return navigate(btn.dataset.page);
  case 'nav-subject':state.subject=btn.dataset.subject;return navigate('knowledge');
  case 'go-review':if(['knowledge','mistakes'].includes(state.page)&&SUBJECTS[state.subject])state.reviewRequestedSubject=state.subject;return navigate('review');
  case 'reload':invalidateReads();return navigate(state.page);
  case 'open-nav':$('#sidebar')?.classList.add('open');$('#mobile-backdrop')?.classList.add('open');return;
  case 'close-nav':$('#sidebar')?.classList.remove('open');$('#mobile-backdrop')?.classList.remove('open');return;
  case 'new-entry':return openEditEntry('',btn.dataset.kind||'');
  case 'edit-entry':return openEditEntry(btn.dataset.id);
  case 'open-entry':return openEntryDetail(btn.dataset.id);
  case 'close-modal':return closeModal();
  case 'filter-subject':state.subject=btn.dataset.subject;return navigate(state.page);
  case 'search-entries':return renderFilteredEntries();
  case 'load-more-entries':return renderFilteredEntries(true);
  case 'month-prev':case 'month-next':{let y=Number(state.month.slice(0,4)),m=Number(state.month.slice(5));m+=a==='month-prev'?-1:1;if(m===0){m=12;y--}if(m===13){m=1;y++}state.month=y+'-'+String(m).padStart(2,'0');return navigate(state.page)}
  case 'edit-day':return openDay(btn.dataset.day);
  case 'mood':state.selectedMood=state.selectedMood===btn.dataset.mood?'':btn.dataset.mood;$$('.mood-btn').forEach(b=>b.classList.toggle('selected',b.dataset.mood===state.selectedMood));return;
  case 'level':state.selectedLevel=Number(btn.dataset.level);$$('.range-btn').forEach(b=>b.classList.toggle('active',Number(b.dataset.level)===state.selectedLevel));return;
  case 'remove-attachment':state.attachments=state.attachments.filter(x=>x!==btn.dataset.id);$('#attachment-list').innerHTML=attachmentTiles(state.attachments,true);return;
  case 'preview-entry':{
    const form=$('#entry-form');const v=$('#entry-preview');const f=new FormData(form);
    const preview=['content','question','answer','hints','analysis','personal_block'].filter(x=>f.get(x)).map(x=>`**${({content:'正文',question:'问题',answer:'答案',hints:'提示',analysis:'解析',personal_block:'卡点'})[x]}**\n\n${f.get(x)}`).join('\n\n---\n\n');
    v.innerHTML=md(preview||'没有需要预览的内容');v.classList.remove('hidden');mathify(v);return;
  }
  case 'delete-entry':{
    if(!confirm('确定要删除这条知识及其关联的记忆卡吗？此操作不可撤销。'))return;
    await api('/entries/'+btn.dataset.id,{method:'DELETE'});closeModal();toast('知识已删除');return navigate(state.page)
  }
  case 'new-card-from-entry':{
    const e=state.entries.find(x=>x.id===btn.dataset.id);if(!e)return;
    const front=e.question||e.title,back=e.answer||e.analysis||e.content;
    if(!back){toast('请先编辑条目，填写答案或解析，再生成卡片。',true);return}
    await api('/cards',{method:'POST',body:JSON.stringify({entry_id:e.id,subject:e.subject,front,back,hints:e.hints,card_type:e.kind==='problem'?'redo':e.kind==='essay'?'outline':'recall'})});toast('已加入记忆与回测');closeModal();return;
  }
  case 'review-subject':await saveCurrentReviewNotes(true);state.reviewSubject=btn.dataset.subject;reviewPreferences.last_subject=state.reviewSubject;persistReviewPreferences();return navigate('review');
  case 'english-mode':await saveCurrentReviewNotes(true);reviewPreferences.english_mode=btn.dataset.mode;persistReviewPreferences();return navigate('review');
  case 'math-group':reviewPreferences.math_group=btn.dataset.group;persistReviewPreferences();return navigate('review');
  case 'toggle-all-cards':state.reviewAll=!state.reviewAll;return navigate('review');
  case 'reveal-hint':state.reviewAttempt=$('#review-attempt')?.value||'';state.reviewHints=!state.reviewHints;renderReview();return;
  case 'reveal-card':state.reviewAttempt=$('#review-attempt')?.value||'';state.reviewVisible=true;renderReview();return;
  case 'skip-card':if(state.reviewBusy)return;await saveCurrentReviewNotes(true);state.reviewIndex++;state.reviewVisible=false;state.reviewHints=false;state.reviewAttempt='';return renderReview();
  case 'rate-card':return submitReview(btn.dataset.rating,btn.dataset.id);
  case 'delete-task':if(!confirm('删除这项任务吗？'))return;await api('/tasks/'+btn.dataset.id,{method:'DELETE'});toast('任务已删除');return navigate(state.page);
  case 'new-exam':return openExamModal();
  case 'delete-exam':if(!confirm('删除这条成绩记录吗？'))return;await api('/exams/'+btn.dataset.id,{method:'DELETE'});toast('成绩已删除');return navigate('exams');
  case 'logout':await api('/logout',{method:'POST'});showLogin();return;
  case 'export-backup':{
    const r=await fetch('/api/export',{credentials:'same-origin'});
    if(!r.ok)throw new Error('备份导出失败');
    const blob=await r.blob(),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=`kaoyan-backup-${state.today}.zip`;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),15000);toast('完整备份已生成');return;
  }
 }
 }catch(e){toast(e.message,true)}
}
async function onSubmit(form){
 const data=new FormData(form),id=form.id;
 const submit=form.querySelector('[type=submit]');if(submit)submit.disabled=true;
 try{
  if(id==='review-notes-form'){await saveCurrentReviewNotes();return}
  if(id==='review-shortcut-form'){const key=String(data.get('shortcut')||'').trim();if(!['Enter','Space','ArrowRight','ArrowDown'].includes(key)&&!(/^[a-z0-9]$/i.test(key)))throw new Error('可用Enter、Space、ArrowRight、ArrowDown或单个字母/数字');reviewPreferences.english_shortcut=key;await persistReviewPreferences();toast('快捷键已保存');return}
  if(id==='login-form'){
    await api('/login',{method:'POST',body:JSON.stringify({username:data.get('username'),password:data.get('password')})});
    const me=await api('/me');state.today=me.today;state.examDay=me.exam_day;state.month=state.today.slice(0,7);shell();toast('登录成功');return navigate('dashboard');
  }
  if(id==='password-form'){
    await api('/password',{method:'POST',body:JSON.stringify({current_password:data.get('current_password'),new_password:data.get('new_password')})});showLogin();toast('密码已修改，请重新登录');return;
  }
  if(id==='add-task-form'){
    await api('/tasks',{method:'POST',body:JSON.stringify({title:data.get('title'),subject:data.get('subject')||'',due_date:data.get('due_date')||state.today,notes:''})});
    toast('任务已添加');return navigate(state.page)
  }
  if(id==='entry-form'){
    const body={subject:data.get('subject'),kind:data.get('kind'),title:String(data.get('title')||'').trim(),chapter:data.get('chapter')||'',source:data.get('source')||'',content:data.get('content')||'',question:data.get('question')||'',answer:data.get('answer')||'',hints:data.get('hints')||'',analysis:data.get('analysis')||'',personal_block:data.get('personal_block')||'',error_type:data.get('error_type')||'',tags:String(data.get('tags')||'').split(/[,，]/).map(s=>s.trim()).filter(Boolean),article_title:data.get('article_title')||'',phrases:data.get('phrases')||'',extra_meanings:data.get('extra_meanings')||'',rare_meanings:data.get('rare_meanings')||'',review_notes:data.get('review_notes')||'',attachment_ids:state.attachments,card_type:data.get('card_type'),make_card:!state.editEntryId&&data.has('make_card')};
    if(state.editEntryId){
      await api('/entries/'+state.editEntryId,{method:'PUT',body:JSON.stringify(body)});
      if(data.has('make_card')){
        const back=body.answer||body.content||body.analysis;
        if(!back)throw new Error('需要填写答案、正文或解析才能创建卡片');
        await api('/cards',{method:'POST',body:JSON.stringify({entry_id:state.editEntryId,subject:body.subject,card_type:body.card_type,front:body.question||body.title,back,hints:body.hints})});
      }
    }else await api('/entries',{method:'POST',body:JSON.stringify(body)});
    closeModal();toast('知识已保存到服务器');return navigate(state.page==='mistakes'?'mistakes':'knowledge')
  }
  if(id==='day-form'){
    const day=form.dataset.day;
    await api('/daily/'+day,{method:'PUT',body:JSON.stringify(dailyPayload(form))});
    closeModal();toast('复盘已保存，心情与任务情况已同步');return navigate(state.page)
  }
  if(id==='exam-form'){
    await api('/exams',{method:'POST',body:JSON.stringify({subject:data.get('subject'),title:data.get('title'),exam_date:data.get('exam_date'),score:data.get('score')===''?null:Number(data.get('score')),max_score:Number(data.get('max_score')||150),minutes:data.get('minutes')?Number(data.get('minutes')):null,independent:data.has('independent'),mistakes:data.get('mistakes')||'',notes:data.get('notes')||''})});
    closeModal();toast('成绩已保存');return navigate('exams')
  }
  if(id==='import-form'){
    const res=await api('/import',{method:'POST',body:data});toast(`导入完成：${res.imported} 条知识`);return navigate('knowledge')
  }
 }catch(e){toast(e.message,true)}finally{if(submit&&document.contains(submit))submit.disabled=false}
}
async function onChange(target){
 if(target.id==='review-include-future'){state.reviewAll=target.checked;reviewIncludeFuture[state.reviewSubject]=target.checked;await saveCurrentReviewNotes(true);return navigate('review')}
 if(target.dataset.englishKind){await saveCurrentReviewNotes(true);const group=ENGLISH_GROUPS.find(x=>x[0]===target.dataset.englishKind)[2];reviewPreferences.english_kinds=target.checked?[...new Set([...reviewPreferences.english_kinds,...group])]:reviewPreferences.english_kinds.filter(k=>!group.includes(k));persistReviewPreferences();return navigate('review')}
 if(target.dataset.englishSection){const key=target.dataset.englishSection;reviewPreferences.english_sections=target.checked?[...new Set([...reviewPreferences.english_sections,key])]:reviewPreferences.english_sections.filter(x=>x!==key);persistReviewPreferences();return renderReview()}
 if(target.matches('#entry-form [name=subject]'))$('#english-entry-fields').hidden=target.value!=='english';
 if(target.closest('#day-form'))scheduleDailyPreview(target.closest('#day-form'));
 if(target.matches('[data-task-toggle]')){
   try{await api('/tasks/'+target.dataset.taskToggle,{method:'PATCH',body:JSON.stringify({done:target.checked})});toast(target.checked?'任务已完成':'已撤销完成标记');return navigate(state.page)}catch(e){toast(e.message,true);target.checked=!target.checked}
 }
 if(target.id==='entry-file'&&target.files?.length){
  try{const body=new FormData();body.append('file',target.files[0]);target.disabled=true;const r=await api('/upload',{method:'POST',body});state.attachments.push(r.id);$('#attachment-list').innerHTML=attachmentTiles(state.attachments,true);toast('附件已上传到服务器')}catch(e){toast(e.message,true)}finally{target.disabled=false;target.value=''}
 }
 if(target.id==='exam-chart-subject'){state.analyticsSubject=target.value;return navigate('exams')}
}
document.addEventListener('click',e=>{
 const btn=e.target.closest('[data-action]');
 if(btn){e.preventDefault();onAction(btn);return}
 if(e.target.matches('[data-modal-backdrop]'))closeModal();
});
document.addEventListener('submit',e=>{e.preventDefault();onSubmit(e.target)});
document.addEventListener('change',e=>{onChange(e.target).catch(err=>toast(err.message,true))});
document.addEventListener('input',e=>{if(e.target.id==='review-notes'){const card=state.reviewQueue[state.reviewIndex];if(card)reviewDrafts.set(card.id,e.target.value)}if(e.target.id==='review-attempt')state.reviewAttempt=e.target.value;const form=e.target.closest('#day-form');if(form)scheduleDailyPreview(form)});
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&sessionReady){invalidateReads();if(!$('#modal-root .modal')&&state.page!=='review')navigate(state.page)}});
document.addEventListener('keydown',e=>{handleReviewShortcut(e);if(e.key==='Escape'&&$('#modal-root .modal'))closeModal();if(e.key==='Enter'&&e.target.id==='entry-search')renderFilteredEntries()});
init();
