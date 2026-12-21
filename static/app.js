const $=id=>document.getElementById(id);
const el=(t,text,cls)=>{const e=document.createElement(t);if(text)e.textContent=text;if(cls)e.className=cls;return e};
const api=async(u,o)=>{const r=await fetch(u,o),d=await r.json().catch(()=>({}));if(!r.ok)throw Error(d.error||'Server error '+r.status);return d};
let backups=[],backup,chats=[],chat,groups=false,hits=[],at=0,busy=false,end={},timer,seq=0;
const base=()=>'/api/'+encodeURIComponent(backup);
const day=t=>new Date(t*1000).toLocaleDateString([], {dateStyle:'medium'});
const time=t=>new Date(t*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'});

async function load(){
  clearTimeout(timer);backups=await api('/api/backups');
  $('backup').replaceChildren(...backups.map(b=>new Option(b.name,b.name)));
  if(backups.some(b=>b.name===backup))$('backup').value=backup;
  backup=$('backup').value;
  const b=backups.find(b=>b.name===backup);
  if(!b)return $('list').replaceChildren(el('p','No backups found in data/import. See the README.'));
  if(!b.ready)return manage();
  chats=await api(base()+'/chats');show();
}
function manage(){
  clearTimeout(timer);
  const b=backups.find(b=>b.name===backup);if(!b)return;
  const key=el('input',null,'wide'),go=el('button',b.ready?'Re-import':'Import'),note=el('p',b.status);
  key.type='password';key.placeholder='64-digit key';
  const running=b.status&&!b.status.startsWith('Failed');
  go.onclick=async()=>{try{await api('/api/import',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:backup,key:key.value})});backups=await api('/api/backups');manage()}catch(e){note.textContent=e.message}};
  $('list').replaceChildren(...(running?[note]:[key,go,note]));
  if(running)timer=setTimeout(async()=>{backups=await api('/api/backups');backups.find(x=>x.name===backup)?.status?manage():load()},4000);
}
function row(c,sub,ts,click){
  const r=el('div',null,'row'+(c.id===chat?.id?' on':'')),body=el('div'),name=el('b',c.name),s=el('small',sub);
  name.dir=s.dir='auto';body.append(name,s,el('small',day(ts)));
  r.append(el('div',c.grp?'👥':[...c.name][0],'av'),body);r.onclick=click;return r;
}
async function show(){
  const mine=++seq,q=$('q').value.trim().toLowerCase(),digits=q.replace(/\D/g,'').replace(/^0/,'');
  const pool=chats.filter(c=>!groups||c.grp);
  const found=pool.filter(c=>!q||c.name.toLowerCase().includes(q)||(digits.length>2&&c.phone.includes(digits)));
  const items=found.map(c=>row(c,c.last,c.ts,()=>open_(c)));
  if(q.length>1){
    const ids=new Map(pool.map(c=>[c.id,c]));
    const msgs=(await api(base()+'/search?q='+encodeURIComponent(q))).filter(m=>ids.has(m.chat));
    if(msgs.length)items.push(el('p','Messages'),...msgs.map(m=>row(ids.get(m.chat),m.text,m.ts,()=>open_(ids.get(m.chat),m.n))));
  }
  if(mine===seq)$('list').replaceChildren(...(items.length?items:[el('p','No matches')]));
}
function bubble(m){
  if(m.meta)return wrap(m,el('div',m.text||'System message','m sys'));
  const b=el('div',null,'m'+(m.me?' me':''));
  if(!m.me&&chat.grp&&m.sender)b.append(el('small',m.sender));
  if(m.quote){const q=el('blockquote',m.quote);q.dir='auto';b.append(q)}
  if(m.file){
    const kind=(m.mime||'').split('/')[0],tag={image:'img',video:'video',audio:'audio'}[kind]||'a';
    const f=el(tag,tag==='a'?m.file.split('/').pop():null);
    const url='/media/'+encodeURIComponent(backup)+'/'+m.file.split('/').map(encodeURIComponent).join('/');
    if(tag==='a'){f.href=url;f.download=''}else{f.src=url;f.loading='lazy';if(tag!=='img'){f.controls=true;f.preload='metadata'}else f.onclick=()=>open(url)}
    b.append(f);
  }
  if(m.text){const t=el('div',m.text,'text');t.dir='auto';b.append(t)}
  b.append(el('small',time(m.ts)));
  return wrap(m,b);
}
function wrap(m,b){const w=el('div');w.dataset.n=m.n;w.dataset.day=day(m.ts);w.append(b);return w}
function dates(){
  let last;
  for(const w of $('msgs').children){
    w.querySelector('.day')?.remove();
    if(w.dataset.day!==last)w.prepend(el('div',last=w.dataset.day,'day'));
  }
}
async function open_(c,n){
  if(!document.body.classList.contains('open'))history.pushState(1,'');
  if(chat?.id!==c.id){$('cq').value='';hits=[];$('count').textContent='';$('prev').hidden=$('next').hidden=true}
  chat=c;document.body.classList.add('open');$('title').textContent=c.name;$('cq').hidden=false;
  busy=true;
  const found=await api(base()+'/chat/'+c.id+(n?'?around='+n:''));
  const box=$('msgs');box.replaceChildren(...found.map(bubble));dates();
  end={top:false,bottom:!n};
  if(n){const w=box.querySelector(`[data-n="${n}"]`);w?.scrollIntoView({block:'center'});w?.lastChild.classList.add('hit')}
  else box.scrollTop=box.scrollHeight;
  busy=false;
}
$('msgs').onscroll=async()=>{
  const box=$('msgs');if(busy||!box.firstChild)return;
  const up=box.scrollTop<300&&!end.top,down=box.scrollHeight-box.scrollTop-box.clientHeight<300&&!end.bottom;
  if(!up&&!down)return;
  busy=true;const id=chat.id;
  try{
    const next=await api(base()+'/chat/'+id+(up?'?before='+box.firstChild.dataset.n:'?after='+box.lastChild.dataset.n));
    if(id!==chat.id)return;
    if(!next.length)end[up?'top':'bottom']=true;
    else if(up){const h=box.scrollHeight,t=box.scrollTop;box.prepend(...next.map(bubble));dates();box.scrollTop=t+box.scrollHeight-h}
    else{box.append(...next.map(bubble));dates()}
  }finally{busy=false}
};
function jump(i){
  if(!hits.length)return;
  at=(i+hits.length)%hits.length;$('count').textContent=(at+1)+' of '+hits.length;open_(chat,hits[at].n);
}
$('cq').onchange=async()=>{
  const q=$('cq').value.trim();
  hits=q?await api(base()+'/search?chat='+chat.id+'&q='+encodeURIComponent(q)):[];
  $('prev').hidden=$('next').hidden=!hits.length;$('count').textContent=q&&!hits.length?'No matches':'';
  jump(0);
};
$('prev').onclick=()=>jump(at+1);$('next').onclick=()=>jump(at-1);
$('q').oninput=()=>{clearTimeout(timer);timer=setTimeout(show,300)};
for(const id of ['all','groups'])$(id).onclick=()=>{groups=id==='groups';$('all').classList.toggle('on',!groups);$('groups').classList.toggle('on',groups);show()};
$('backup').onchange=()=>{backup=$('backup').value;chat=null;$('msgs').replaceChildren();load()};
$('manage').onclick=manage;
$('back').onclick=()=>history.back();
onpopstate=()=>document.body.classList.remove('open');
navigator.serviceWorker?.register('/sw.js');
load();
