'use strict';
const requestId=new URLSearchParams(location.search).get('request');let csrf='';
const status=document.querySelector('#connection-status');
async function load(){
 if(!requestId){status.textContent='缺少授权请求，请从ChatGPT的插件连接页面重新打开。';return}
 const r=await fetch('/api/integrations/request/'+encodeURIComponent(requestId),{credentials:'same-origin'});
 if(r.status===401){document.querySelector('#connect-login').hidden=false;status.textContent='请使用网站账号登录。密码仅提交到你的网站。';return}
 const d=await r.json();if(!r.ok)throw new Error(d.detail||'无法读取授权请求');
 csrf=d.csrf;document.querySelector('#connect-login').hidden=true;document.querySelector('#connect-consent').hidden=false;
 document.querySelector('#client-info').textContent='请求应用：'+d.client_name+'；授权完成后返回：'+d.redirect_host;
 status.textContent='已登录网站，请确认是否允许这次连接。';
}
document.querySelector('#connect-login').addEventListener('submit',async e=>{
 e.preventDefault();const button=e.target.querySelector('button');button.disabled=true;
 try{const f=new FormData(e.target),r=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:f.get('username'),password:f.get('password')})});const d=await r.json();if(!r.ok)throw new Error(d.detail||'登录失败');e.target.reset();await load()}catch(err){status.textContent=err.message}finally{button.disabled=false}
});
async function decide(approve){
 document.querySelectorAll('#connect-consent button').forEach(b=>b.disabled=true);
 try{const r=await fetch('/api/integrations/approve',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({request_id:requestId,csrf,approve})});const d=await r.json();if(!r.ok)throw new Error(d.detail||'授权失败');location.assign(d.redirect)}catch(e){status.textContent=e.message;document.querySelectorAll('#connect-consent button').forEach(b=>b.disabled=false)}
}
document.querySelector('#allow').onclick=()=>decide(true);document.querySelector('#deny').onclick=()=>decide(false);
load().catch(e=>status.textContent=e.message);
