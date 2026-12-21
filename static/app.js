const $=id=>document.getElementById(id);
const el=(t,text,cls)=>{const e=document.createElement(t);if(text)e.textContent=text;if(cls)e.className=cls;return e};
const node=(t,cls,...kids)=>{const e=el(t,null,cls);e.append(...kids.filter(Boolean));return e};
const btn=(text,fn,cls='btn')=>{const b=el('button',text,cls);b.onclick=fn;return b};
const api=async(u,o)=>{const r=await fetch(u,o),d=await r.json().catch(()=>({}));if(!r.ok)throw Error(d.error||'Server error '+r.status);return d};
const post=(u,body)=>api(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
let backups=[],prefs={},backup,chats=[],chat,groups=false,hits=[],at=0,busy=false,end={},timer,poll,seq=0,tab='Backups';
const keys={},picked=new Set();
const base=()=>'/api/'+encodeURIComponent(backup);
const mediaUrl=f=>'/media/'+encodeURIComponent(backup)+'/'+f.split('/').map(encodeURIComponent).join('/');
const day=t=>new Date(t*1000).toLocaleDateString([], {dateStyle:'medium'});
const time=t=>new Date(t*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'});
const has=c=>document.body.classList.contains(c);
const layer=c=>{document.body.classList.add(c);history.pushState(c,'')};
onpopstate=()=>{const c=['settings','info','open'].find(has);if(c)document.body.classList.remove(c)};
const avatar=c=>el('div',c.grp?'👥':[...c.name][0],'av');
function label(name,sub){const n=el('b',name),s=el('small',sub);n.dir=s.dir='auto';return node('div','grow',n,s)}
function row(c,sub,ts,click){
  const r=btn('',click,'row'+(c.id===chat?.id?' on':''));
  r.append(avatar(c),label(c.name,sub),el('small',day(ts)));return r;
}
async function load(){
  [backups,prefs]=await Promise.all([api('/api/backups'),api('/api/settings')]);
  const ready=backups.filter(b=>b.ready);
  const next=(ready.find(b=>b.name===prefs.active)||ready[0])?.name;
  if(next!==backup){backup=next;chat=null;$('msgs').replaceChildren();$('who').hidden=$('find').hidden=true}
  chats=backup?await api(base()+'/chats'):[];
  if(backup)show();else $('list').replaceChildren(el('p','No imported backup yet. Open Settings to import one.','pad'));
}
async function show(){
  const mine=++seq,q=$('q').value.trim().toLowerCase(),digits=q.replace(/\D/g,'').replace(/^0/,'');
  const pool=chats.filter(c=>!groups||c.grp);
  const items=pool.filter(c=>!q||c.name.toLowerCase().includes(q)||(digits.length>2&&c.phone.includes(digits))).map(c=>row(c,c.last,c.ts,()=>open_(c)));
  if(q.length>1){
    const ids=new Map(pool.map(c=>[c.id,c]));
    const msgs=(await api(base()+'/search?q='+encodeURIComponent(q))).filter(m=>ids.has(m.chat));
    if(msgs.length)items.push(el('p','Messages','pad'),...msgs.map(m=>row(ids.get(m.chat),m.text,m.ts,()=>open_(ids.get(m.chat),m.n))));
  }
  if(mine===seq)$('list').replaceChildren(...(items.length?items:[el('p','No matches','pad')]));
}
function head(){
  $('who').hidden=$('find').hidden=false;
  $('who').replaceChildren(avatar(chat),label(chat.name,chat.grp?'Tap for group info':'Tap for contact info'));
  if(has('info'))info();
}
async function info(){
  const c=chat,d=await api(base()+'/info/'+c.id);if(c!==chat)return;
  const kind=f=>(f.mime||'').split('/')[0];
  const link=(f,child)=>{const a=node('a','',child);a.href=mediaUrl(f.file);a.target='_blank';return a};
  const body=el('div');
  const views={
    Media:()=>node('div','grid',...d.files.filter(f=>['image','video'].includes(kind(f))).map(f=>{const m=el(kind(f)==='image'?'img':'video');m.src=mediaUrl(f.file);m.loading='lazy';m.preload='metadata';return link(f,m)})),
    Docs:()=>node('div','',...d.files.filter(f=>!['image','video'].includes(kind(f))).map(f=>{const a=link(f,f.file.split('/').pop());a.className='pad';return a})),
    Links:()=>node('div','',...d.links.flatMap(m=>(m.text.match(/https?:\/\/\S+/g)||[]).map(u=>{const a=el('a',u,'pad');a.href=u;a.target='_blank';a.rel='noreferrer';return a}))),
    ...(c.grp&&{Members:()=>node('div','',...d.members.map(m=>el('div',m,'pad')))})
  };
  const tabs=node('div','tabs',...Object.keys(views).map(k=>btn(k,e=>{for(const b of tabs.children)b.classList.toggle('on',b===e.target);const v=views[k]();body.replaceChildren(v.children.length?v:el('p','Nothing here','pad'))},'')));
  const name=el('h2',c.name);name.dir='auto';
  $('info').replaceChildren(node('header','',btn('✕',()=>history.back(),'icon'),el('h2',c.grp?'Group info':'Contact info')),
    node('div','scroll',node('div','hero',avatar(c),name,el('small',(c.grp?'':'+'+c.phone+', ')+d.total+' messages')),tabs,body));
  tabs.firstChild.click();
}
function bubble(m){
  if(m.meta)return wrap(m,el('div',m.text||'System message','m sys'));
  const b=el('div',null,'m'+(m.me?' me':''));
  if(!m.me&&chat.grp&&m.sender)b.append(el('small',m.sender));
  if(m.quote){const q=el('blockquote',m.quote);q.dir='auto';b.append(q)}
  if(m.file){
    const kind=(m.mime||'').split('/')[0],tag={image:'img',video:'video',audio:'audio'}[kind]||'a';
    const f=el(tag,tag==='a'?m.file.split('/').pop():null);
    const url=mediaUrl(m.file);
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
  if(!has('open'))layer('open');else if(has('info')&&innerWidth<=800)history.back();
  if(chat?.id!==c.id){$('cq').value='';hits=[];$('count').textContent='';}
  chat=c;head();show();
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
  $('count').textContent=q&&!hits.length?'No matches':'';
  jump(0);
};
$('prev').onclick=()=>jump(at+1);$('next').onclick=()=>jump(at-1);
const card=(...k)=>node('div','card',...k);
const field=(ph,type='text',value='')=>{const i=el('input');i.placeholder=ph;i.type=type;i.value=value;i.setAttribute('aria-label',ph);return i};
const choice=(type,text,checked,fn)=>{const i=field(text,type);i.checked=checked;i.name=type;i.onchange=()=>fn(i.checked);return node('label','',i,text)};
async function act(fn){try{await fn();await load()}catch(e){alert(e.message)}settings()}
function backupCard(b){
  const m=b.merged,running=b.status&&!b.status.startsWith('Failed');
  const key=field('64-digit key','password',keys[b.name]||'');key.oninput=()=>keys[b.name]=key.value;
  return card(el('h2',b.name),
    b.ready&&choice('radio','Use as active archive',b.name===backup,()=>act(()=>post('/api/active',{name:b.name}))),
    b.ready&&choice('checkbox','Select for merge',picked.has(b.name),on=>on?picked.add(b.name):picked.delete(b.name)),
    b.status&&el('div',b.status,'flag'),
    b.into&&el('div','Merged into “'+b.into+'”. Safe to delete.','flag'),
    m&&el('div','Merged from '+m.sources.join(', ')+'. '+m.total+' unique messages from '+m.read+' read. '+(m.verified?'Verified.':'Browse it, then mark it verified.'),'flag'),
    !m&&!running&&key,
    node('div','actions',
      !m&&!running&&btn(b.ready?'Re-import':'Import',()=>act(()=>post('/api/import',{name:b.name,key:key.value}))),
      m&&!m.verified&&btn('Mark verified',()=>act(()=>post('/api/verify',{name:b.name}))),
      !running&&b.name!==backup&&btn('Delete',()=>confirm('Permanently delete “'+b.name+'”, including its original files and media?')&&act(()=>post('/api/delete',{name:b.name})),'btn tonal')));
}
const pages={
  Backups(){
    const name=field('Name for the merged backup');
    return [el('p','To add a backup, copy its folder into data/import, then press Refresh.'),btn('Refresh',()=>act(()=>{}),'btn tonal'),el('p',''),
      ...backups.map(backupCard),
      card(el('h2','Merge backups'),el('small','Select two or more backups of the same phone above. Duplicates are removed and originals are kept.'),name,
        node('div','actions',btn('Merge selected',()=>act(()=>post('/api/merge',{name:name.value,sources:[...picked]})))))];
  },
  Appearance(){
    const now=document.documentElement.dataset.theme||'system';
    return [card(el('h2','Theme'),...['system','light','dark'].map(t=>choice('radio',t[0].toUpperCase()+t.slice(1),t===now,()=>theme(t))))];
  },
  Account(){
    const user=field('Username','text',prefs.user),cur=field('Current password','password'),next=field('New password (8+ characters)','password');
    return [card(el('h2','Login'),user,cur,next,node('div','actions',btn('Save login',async()=>{
      try{await post('/api/password',{user:user.value,current:cur.value,password:next.value});location.reload()}catch(e){alert(e.message)}})))];
  }
};
function settings(){
  clearTimeout(poll);if(!has('settings'))return;
  const old=$('settings').querySelector('.scroll')?.scrollTop;
  const box=node('div','scroll',node('div','page',...pages[tab]()));
  $('settings').replaceChildren(node('header','',btn('←',()=>history.back(),'icon'),el('h1','Settings')),
    node('nav','tabs',...Object.keys(pages).map(k=>btn(k,()=>{tab=k;settings()},k===tab?'on':''))),box);
  box.scrollTop=old||0;
  if(backups.some(b=>b.status&&!b.status.startsWith('Failed')))poll=setTimeout(()=>act(()=>{}),4000);
}
function theme(t){document.documentElement.dataset.theme=t;try{localStorage.theme=t}catch{}}
try{theme(localStorage.theme||'system')}catch{}
$('gear').onclick=()=>{layer('settings');act(()=>{})};
$('who').onclick=()=>{if(!has('info'))layer('info');info()};
$('q').oninput=()=>{clearTimeout(timer);timer=setTimeout(show,300)};
for(const id of ['all','groups'])$(id).onclick=()=>{groups=id==='groups';$('all').classList.toggle('on',!groups);$('groups').classList.toggle('on',groups);show()};
$('back').onclick=()=>history.back();
navigator.serviceWorker?.register('/sw.js');
load();
