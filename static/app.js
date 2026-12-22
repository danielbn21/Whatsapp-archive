const $=id=>document.getElementById(id);
const el=(t,text,cls)=>{const e=document.createElement(t);if(text)e.textContent=text;if(cls)e.className=cls;return e};
const node=(t,cls,...kids)=>{const e=el(t,null,cls);e.append(...kids.filter(Boolean));return e};
const btn=(text,fn,cls='btn')=>{const b=el('button',text,cls);b.onclick=fn;return b};
const api=async(u,o)=>{const r=await fetch(u,o),d=await r.json().catch(()=>({}));if(r.status===401&&!u.startsWith('/api/login'))location='/login';if(!r.ok)throw Error(d.error||'Server error '+r.status);return d};
const post=(u,body)=>api(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
let backups=[],prefs={},backup,chats=[],chat,groups=false,hits=[],at=0,busy=false,end={},timer,poll,seq=0,tab='Backups';
const keys={},picked=new Set();
const sel={db:null,contacts:[],media:[]};
let users=[];
let upName='',upNote='',upFor='',uploading=false,shown=[],pos=0;
let adding={}; // the existing backup that is getting more files
const base=()=>'/api/'+encodeURIComponent(backup);
const mediaUrl=f=>'/media/'+encodeURIComponent(backup)+'/'+f.split('/').map(encodeURIComponent).join('/');
const day=t=>new Date(t*1000).toLocaleDateString([], {dateStyle:'medium'});
const time=t=>new Date(t*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'});
const has=c=>document.body.classList.contains(c);
const layer=c=>{document.body.classList.add(c);history.pushState(c,'')};
onpopstate=()=>{const c=['viewer','settings','info','open'].find(has);if(c)document.body.classList.remove(c)};
const avatar=c=>el('div',c.grp?'👥':[...c.name][0],'av');
function label(name,sub){const n=el('b',name),s=el('small',sub);n.dir=s.dir='auto';return node('div','grow',n,s)}
function row(c,sub,ts,click){
  const r=btn('',click,'row'+(c.id===chat?.id?' on':''));
  r.append(avatar(c),label(c.name,sub),el('small',day(ts)));return r;
}
async function load(){
  [backups,prefs]=await Promise.all([api('/api/backups'),api('/api/settings')]);
  users=prefs.admin?await api('/api/users'):[];
  const ready=backups.filter(b=>b.ready);
  const next=(ready.find(b=>b.name===prefs.active)||ready.find(b=>!b.owner))?.name;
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
    Media:()=>{
      const media=d.files.filter(f=>['image','video'].includes(kind(f)));
      const seen=new IntersectionObserver(found=>{for(const e of found)if(e.isIntersecting){e.target.src=e.target.dataset.src;seen.unobserve(e.target)}},{rootMargin:'200px'});
      return node('div','grid',...media.map((f,i)=>{
        const m=el(kind(f)==='image'?'img':'video');m.dataset.src=mediaUrl(f.file);m.preload='metadata';m.muted=true;seen.observe(m);
        const t=btn('',()=>view(media,i),'tile '+kind(f));t.setAttribute('aria-label','Open '+f.file.split('/').pop());t.append(m);return t;
      }));
    },
    Docs:()=>node('div','',...d.files.filter(f=>!['image','video'].includes(kind(f))).map(f=>{const a=link(f,f.file.split('/').pop());a.className='pad';a.download='';return a})),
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
    if(tag==='a'){f.href=url;f.download=''}else{f.src=url;f.loading='lazy';if(tag!=='img'){f.controls=true;f.preload='metadata'}else f.onclick=()=>view([m],0)}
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
function view(list,i){
  shown=list;pos=i;if(!has('viewer'))layer('viewer');
  const f=list[i],url=mediaUrl(f.file),video=(f.mime||'').startsWith('video');
  const m=el(video?'video':'img');m.src=url;if(video)m.controls=m.autoplay=true;
  const save=el('a','Download','btn');save.href=url;save.download=f.file.split('/').pop();
  const step=(d,text,name)=>{const b=btn(text,()=>view(shown,pos+d),'icon');b.disabled=!shown[pos+d];b.setAttribute('aria-label',name);return b};
  $('viewer').replaceChildren(node('header','',btn('✕',()=>history.back(),'icon'),el('span',(i+1)+' of '+list.length,'grow'),save),
    node('div','stage',step(-1,'‹','Previous'),m,step(1,'›','Next')));
}
addEventListener('keydown',e=>{
  if(!has('viewer'))return;
  if(e.key==='Escape')history.back();
  const d={ArrowLeft:-1,ArrowRight:1}[e.key];if(d&&shown[pos+d])view(shown,pos+d);
});
new MutationObserver(()=>{if(!has('viewer'))$('viewer').replaceChildren()}).observe(document.body,{attributeFilter:['class']});
// Find the WhatsApp parts wherever they sit inside the chosen folder
function place(f){
  const path=f.webkitRelativePath||f.name;
  if(f.name==='msgstore.db.crypt15')return 'Databases/'+f.name;
  if(f.name==='wa.db.crypt15')return 'Backups/'+f.name;
  if(f.name==='contacts.vcf')return f.name;
  const i=('/'+path).indexOf('/Media/');return i<0?null:path.slice(i);
}
const progress=text=>{upNote=text;const e=$('upnote');if(e)e.textContent=text};
let upFrac=0,upXhr=null,renaming={};
const size=n=>n>1e9?(n/1e9).toFixed(2)+' GB':(n/1e6).toFixed(1)+' MB';
function bar(frac){ // null means waiting on the server
  upFrac=frac;const e=$('upbar');if(!e)return;
  if(frac===null)e.removeAttribute('value');else e.value=frac;
}
function send(url,file,onBytes){
  return new Promise((done,fail)=>{
    const x=upXhr=new XMLHttpRequest();x.open('PUT',url);
    x.upload.onprogress=e=>onBytes(e.loaded);
    x.onload=()=>{
      if(x.status===401)location='/login';
      if(x.status<300)return done();
      let text='Server error '+x.status;try{text=JSON.parse(x.responseText).error||text}catch{}
      fail(Error(text));
    };
    x.onerror=()=>fail(Error('Connection lost'));x.onabort=()=>fail(Error('Cancelled'));
    x.send(file);
  });
}
async function upload(to){ // to: an entry from backups, or nothing for the upload card
  const name=to?to.name:upName.trim(),url='/api/upload/'+encodeURIComponent(name),files=to?adding.sel:sel;
  uploading=true;upFor=to?to.name:'';upFrac=0;progress('Preparing…');settings();
  let clock;
  try{
    const have=await api(url);
    if(!files.db&&!have['Databases/msgstore.db.crypt15'])throw Error('Choose the database file first');
    const all=[...files.contacts.map(f=>[place(f),f]),...files.media];
    if(files.db)all.push(['Databases/msgstore.db.crypt15',files.db]); // last, so a half upload is not listed
    const todo=all.filter(([p,f])=>!(p.startsWith('Media/')&&have[p]===f.size));
    const total=todo.reduce((s,x)=>s+x[1].size,0)||1,start=Date.now();
    let sent=0,now=0,n=0,last=start,waiting=false;
    const report=()=>{
      const bytes=sent+now,idle=Math.round((Date.now()-last)/1000);
      bar(waiting?null:bytes/total);
      progress('File '+n+' of '+todo.length+', '+Math.floor(100*bytes/total)+'%, '+size(bytes)+' of '+size(total)+', '+size(bytes/Math.max(1,(Date.now()-start)/1000))+'/s. '+
        (waiting?'Waiting for the server ('+idle+' s). Unpacking a zip can take a while.':idle>30?'No data sent for '+idle+' s. It may be stuck: cancel and try again.':'Keep this page open.'));
    };
    clock=setInterval(report,1000);
    for(const [path,f] of todo){
      n++;now=0;waiting=false;last=Date.now();
      await send(url+'/'+path.split('/').map(encodeURIComponent).join('/'),f,loaded=>{if(loaded>now)last=Date.now();now=loaded;waiting=loaded>=f.size});
      sent+=f.size;now=0;
    }
    bar(1);files.db=null;files.contacts=[];files.media=[];
    progress(!to?'Upload complete: “'+name+'”. Enter its 64-digit key below and tap Import.':
      'Upload complete. Tap '+(to.ready?'Re-index':'Import')+' to include the new files.');
  }catch(e){bar(upFrac||0);progress('Upload stopped: '+e.message+'. Your choices are kept, so you can try again.')}
  clearInterval(clock);uploading=false;upXhr=null;await act(()=>{});
}
function chooseDb(files,to=sel){
  const f=files[0];
  if(!f.name.endsWith('.crypt15')||f.name.startsWith('wa.db'))return alert('Choose the msgstore .crypt15 file.');
  to.db=f;
}
function chooseContacts(files,to=sel){
  const found=files.filter(place).filter(f=>['wa.db.crypt15','contacts.vcf'].includes(f.name));
  if(!found.length)return alert('Choose wa.db.crypt15 or contacts.vcf.');
  to.contacts=found;
}
function chooseMedia(files,to=sel){
  if(files.length===1&&files[0].name.toLowerCase().endsWith('.zip'))return to.media=[['media.zip',files[0]]];
  const found=files.map(f=>[place(f),f]).filter(x=>x[0]?.startsWith('Media/'));
  if(!found.length)return alert('Choose the Media folder, or a .zip of it.');
  to.media=found;
}
function chooseAll(files){
  const db=files.find(f=>f.name==='msgstore.db.crypt15'),contacts=files.filter(f=>['wa.db.crypt15','contacts.vcf'].includes(f.name));
  const media=files.map(f=>[place(f),f]).filter(x=>x[0]?.startsWith('Media/'));
  if(!db)return alert('No msgstore.db.crypt15 found in that folder.');
  sel.db=db;sel.contacts=contacts;sel.media=media;
}
onbeforeunload=e=>{if(uploading)e.preventDefault()};
function pick(text,done,folder,multiple=true){
  const input=el('input');input.type='file';input.multiple=multiple;input.webkitdirectory=folder;input.hidden=true;
  input.onchange=()=>{if(input.files.length){done([...input.files]);settings()}};
  const b=btn(text,()=>input.click(),'btn tonal');b.disabled=uploading;return node('span','',b,input);
}
const slot=(title,chosen,...buttons)=>node('div','',el('b',title),el('div',chosen||'Nothing chosen','pad'),node('div','actions',...buttons));
const names=files=>files.map(f=>f.name).join(', ');
const mediaNames=media=>media[0]?.[0]==='media.zip'?media[0][1].name:media.length&&media.length+' files';
function meters(){
  const meter=el('progress');meter.id='upbar';meter.max=1;if(upFrac!==null)meter.value=upFrac;meter.hidden=!upNote&&!uploading;
  const note=el('div',upNote,'flag');note.id='upnote';note.hidden=!upNote&&!uploading;
  return [meter,note];
}
const cancel=()=>btn('Cancel upload',()=>upXhr?.abort(),'btn tonal');
function addBox(b){
  const s=adding.sel,mine=uploading&&upFor===b.name,h=b.has;
  const go=btn('Upload files',()=>upload(b));go.disabled=uploading||!(s.db||s.contacts.length||s.media.length);
  const found=[h.wa&&'wa.db.crypt15',h.vcf&&'contacts.vcf'].filter(Boolean).join(', ');
  return node('div','add',
    slot('Contacts: '+(found?'has '+found:'none yet'),names(s.contacts),pick('Choose contacts',f=>chooseContacts(f,s),false)),
    slot('Media: '+(h.media?'already added, new files are merged in':'none yet'),mediaNames(s.media),
      pick('Choose Media folder',f=>chooseMedia(f,s),true),pick('Choose Media zip',f=>chooseMedia(f,s),false,false)),
    slot('Newer message database (replaces the current one)',s.db?.name,pick('Choose database',f=>chooseDb(f,s),false,false)),
    node('div','actions',go,mine?cancel():!uploading&&btn('Close',()=>{adding={};if(upFor===b.name)upNote='';settings()},'btn tonal')),
    ...(upFor===b.name?meters():[]));
}
function uploadCard(){
  const go=btn('Upload',()=>upload());
  const ready=()=>go.disabled=uploading||!upName.trim()||!(sel.db||backups.some(b=>b.label===upName.trim()&&!b.owner&&!b.merged));
  const name=field('Backup name, for example phone-december','text',upName);name.oninput=()=>{upName=name.value;ready()};ready();
  return card(el('h2','Upload a backup'),name,
    slot('1. Message database (required)',sel.db?.name,pick('Choose database',chooseDb,false,false)),
    slot('2. Contacts (optional): wa.db.crypt15 or contacts.vcf',names(sel.contacts),pick('Choose contacts',chooseContacts,false)),
    slot('3. Media (optional)',mediaNames(sel.media),pick('Choose Media folder',chooseMedia,true),pick('Choose Media zip',chooseMedia,false,false)),
    el('small','Have the whole WhatsApp folder? This fills all three at once.'),
    node('div','actions',pick('Choose WhatsApp folder',chooseAll,true),go,uploading&&!upFor&&cancel()),...(upFor?[]:meters()));
}
const card=(...k)=>node('div','card',...k);
const field=(ph,type='text',value='')=>{const i=el('input');i.placeholder=ph;i.type=type;i.value=value;i.setAttribute('aria-label',ph);return i};
const choice=(type,text,checked,fn)=>{const i=field(text,type);i.checked=checked;i.name=type;i.onchange=()=>fn(i.checked);return node('label','',i,text)};
async function act(fn){try{await fn();await load()}catch(e){alert(e.message)}settings()}
function backupCard(b){
  const m=b.merged,running=b.status&&!b.status.startsWith('Failed'),receiving=uploading&&upFor===b.name;
  const key=field(b.needs_key?'64-digit key':'64-digit key (not needed to re-index)','password',keys[b.name]||'');key.oninput=()=>keys[b.name]=key.value;
  return card(el('h2',b.label+(b.owner?' ('+b.owner+')':'')),
    b.name===backup&&el('div','✓ Main archive (under review)','flag'),
    !b.ready&&el('small','Import it before it can be the main archive.'),
    b.ready&&choice('checkbox','Select for merge',picked.has(b.name),on=>on?picked.add(b.name):picked.delete(b.name)),
    b.status&&el('div',b.status,'flag'),
    b.changed&&!running&&el('div','Files were added since the last index. Re-index to show them.'+(b.needs_key?' Enter the key first.':''),'flag'),
    b.into&&el('div','Merged into “'+b.into+'”. Safe to delete.','flag'),
    m&&el('div','Merged from '+m.sources.join(', ')+'. '+m.total+' unique messages from '+m.read+' read. '+(m.verified?'Verified.':'Browse it, then mark it verified.'),'flag'),
    !m&&!running&&key,
    node('div','actions',
      !m&&!running&&!receiving&&btn(b.ready?'Re-index':'Import',()=>act(()=>post('/api/import',{name:b.name,key:key.value}))),
      m&&!m.verified&&btn('Mark verified',()=>act(()=>post('/api/verify',{name:b.name}))),
      b.ready&&b.name!==backup&&btn('Set as main',()=>act(()=>post('/api/active',{name:b.name}))),
      !m&&!running&&!uploading&&adding.id!==b.name&&btn('Add files',()=>{adding={id:b.name,sel:{db:null,contacts:[],media:[]}};upNote='';settings()},'btn tonal'),
      !running&&!uploading&&btn('Rename',()=>{renaming={id:b.name,value:b.label};settings()},'btn tonal'),
      !running&&!uploading&&btn('Delete',()=>confirm('Permanently delete “'+b.label+'”, including its original files and media?')&&act(async()=>{await post('/api/delete',{name:b.name});adding={}}),'btn tonal')),
    renaming.id===b.name&&renameBox(b),
    adding.id===b.name&&!m&&!running&&addBox(b));
}
function renameBox(b){
  const input=field('New name','text',renaming.value);input.oninput=()=>renaming.value=input.value;
  return node('div','actions',input,
    btn('Save name',()=>act(async()=>{await post('/api/rename',{name:b.name,to:input.value});renaming={};adding={};picked.delete(b.name);delete keys[b.name]})),
    btn('Cancel',()=>{renaming={};settings()},'btn tonal'));
}
function helpCard(){
  const step=(title,...lines)=>node('div','',el('b',title),node('ul','',...lines.map(t=>el('li',t))));
  const d=node('details','card',el('summary','Help: how to get your WhatsApp backup (Android)'),
    step('1. Create the .crypt15 backup','In WhatsApp open Settings, Chats, Chat backup, End-to-end encrypted backup.','Choose the 64-digit key, not a password. Save the key somewhere safe.','Tap Back up. You need msgstore.db.crypt15; older .crypt14 files do not work.'),
    step('2. Find the files on your phone','Folder: Android/media/com.whatsapp/WhatsApp','Messages: Databases/msgstore.db.crypt15','Contacts (optional): Backups/wa.db.crypt15','Photos, videos, voice notes and documents: the Media folder','Copy them to a computer by USB cable if your phone browser cannot select them.'),
    step('3. Upload and import','Upload them below, or copy them by hand into '+prefs.folder+'/<backup name>/ keeping the folder names.','Enter the 64-digit key and tap Import. The key is not saved.','Contacts and media can be added later: tap Add files on the backup, then Re-index.'),
    step('Contact names (optional)','You can also export Google Contacts as a .vcf file named contacts.vcf.','Numbers saved without a country code are treated as +972.'));
  return d;
}
function userCards(){
  const name=field('New username'),pw=field('Password (8+ characters)','password');let isAdmin=false;
  return [card(el('h2','Add user'),name,pw,choice('checkbox','Administrator (can see all backups)',false,v=>isAdmin=v),
      node('div','actions',btn('Create user',()=>act(()=>post('/api/users',{name:name.value,password:pw.value,admin:isAdmin}))))),
    ...users.map(u=>{
      const next=field('New password for '+u.name,'password'),url='/api/users/'+encodeURIComponent(u.id);
      return card(el('h2',u.name),el('small',u.role==='admin'?'Administrator':'User'),next,node('div','actions',
        btn('Reset password',()=>act(async()=>{await post(url+'/password',{password:next.value});alert('Password reset for '+u.name)}),'btn tonal'),
        u.id!=='main'&&btn('Delete user',()=>confirm('Delete the account “'+u.name+'”? Its backup files stay on the server.')&&act(()=>post(url+'/delete',{})),'btn tonal')));
    })];
}
const pages={
  Backups(){
    const name=field('Name for the merged backup');
    return [helpCard(),uploadCard(),el('p','Files copied into data/import by hand appear after Refresh.'),btn('Refresh',()=>act(()=>{}),'btn tonal'),el('p',''),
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
      try{await post('/api/password',{user:user.value,current:cur.value,password:next.value});location.reload()}catch(e){alert(e.message)}}),btn('Log out',async()=>{await post('/api/logout',{});location='/login'},'btn tonal'))),...(prefs.admin?userCards():[])];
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
