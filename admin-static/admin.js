'use strict';
// All server text goes through textContent. Never use innerHTML here.
const $ = id => document.getElementById(id);
const FLAGS = [['enabled','On'],['nts','NTS'],['prefer','Prefer'],['trust','Trust'],['noselect','Monitor only']];
let csrf = null, cfg = null, draft = null, live = null, pending = null, poll = null, cert = null, alerts = null;

function el(tag, text, cls){const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;return e}
function say(text, kind){const m=$('msg');m.hidden=!text;m.textContent=text||'';m.className=kind||'';if(text)m.scrollIntoView({block:'nearest'})}
function when(t){return t?new Date(t*1000).toLocaleString('en-GB', {dateStyle:'medium',timeStyle:'short'}):'never'}
function fmt(s){if(s==null)return '–';const a=Math.abs(s);return a<1e-6?(s*1e9).toFixed(0)+' ns':a<1e-3?(s*1e6).toFixed(1)+' µs':a<1?(s*1e3).toFixed(1)+' ms':s.toFixed(3)+' s'}

// ---- requests ----
async function http(method, path, body, background){
  const h={}; if(body)h['Content-Type']='application/json'; if(csrf)h['X-CSRF-Token']=csrf; if(background)h['X-Background']='1';
  let r; try{r=await fetch('api/'+path,{method,headers:h,body:body&&JSON.stringify(body),cache:'no-store'})}
  catch(e){throw {code:'offline',message:'The server is not responding'}}
  const d=await r.json().catch(()=>({code:'offline',message:r.status===429?'There have been too many login attempts. Wait a minute, then try again.':'The server is not responding ('+r.status+')'}));
  if(!r.ok){if(d.code==='unauthenticated'&&csrf)showLogin('Your session has ended. Please log in again.');throw d}
  return d;
}
const op=(name,args,opt={})=>http('POST','op/'+name,{args:args||{},...(opt.password!=null?{password:opt.password}:{})},opt.background);
async function act(button, fn){ // run one action, with its button disabled and errors shown
  if(button)button.disabled=true; say('');
  try{return await fn()}catch(e){if(e.code!=='unauthenticated')say(e.message||String(e),'bad')}
  finally{if(button)button.disabled=false}
}

// ---- dialog ----
function ask({title,text,ok='OK',password=false,pre=null,danger=false}){
  const d=$('dlg'),pw=$('dlg_pw').querySelector('input');
  $('dlg_title').textContent=title;$('dlg_text').textContent=text||'';$('dlg_pre').textContent=pre||'';$('dlg_pre').hidden=pre==null;
  $('dlg_pw').hidden=!password;pw.required=password;pw.value='';$('dlg_ok').textContent=ok;$('dlg_ok').className=danger?'danger':'';$('dlg_cancel').hidden=pre!=null;
  d.returnValue='';d.showModal();if(password)pw.focus();
  return new Promise(res=>d.addEventListener('close',()=>{const v=pw.value;pw.value='';res(d.returnValue==='ok'?(password?v:true):null)},{once:true}));
}

// ---- login and pages ----
function showLogin(text){csrf=null;services=[];$('f_password').reset();cfg=draft=pending=cert=alerts=null;$('f_alert').reset();$('f_email').reset();clearLe();mailEdit=false;clearTimeout(poll);if($('dlg').open)$('dlg').close();
  for(const p of document.querySelectorAll('.page'))p.hidden=true;$('nav').hidden=$('who').hidden=true;$('login').hidden=false;say(text||'');$('login').elements.user.focus()}
async function enter(s){csrf=s.csrf;$('user').textContent=$('f_password').elements.user.value=s.user;
  await Promise.all([loadConfig(),loadUpdates(),loadCert(),loadAlerts()]);$('login').hidden=true;$('nav').hidden=$('who').hidden=false;route();resumeJob()}
function route(){
  if(!csrf)return; const want=location.hash.slice(1),id=document.querySelector('.page#'+CSS.escape(want||'x'))?want:'overview';
  for(const p of document.querySelectorAll('.page'))p.hidden=p.id!==id;
  for(const a of [...$('nav').children,$('user')])a.getAttribute('href')==='#'+id?a.setAttribute('aria-current','page'):a.removeAttribute('aria-current');
  if(id==='overview'){act(null,loadServices);drawPast();loadPast().catch(()=>{})} if(id==='audit')auditTo(0); if(id==='updates')act(null,loadUpdates); if(id==='cert')act(null,loadCert); if(id==='alerts')act(null,loadAlerts);
}
$('login').addEventListener('submit',e=>{e.preventDefault();const f=e.target;act(f.querySelector('button'),async()=>{
  const password=f.elements.password.value;f.elements.password.value='';
  await enter(await http('POST','login',{user:f.elements.user.value.trim(),password,remember:f.elements.remember.checked}))})});
$('logout').addEventListener('click',()=>act(null,async()=>{await http('POST','logout',{});showLogin('You have logged out.')}));
addEventListener('hashchange',()=>{say('');route()});

// ---- live status (same JSON as the public page) ----
async function tick(){
  try{const r=await fetch('/api/state.json',{cache:'no-store'});if(!r.ok)throw 0;live=await r.json()}catch(e){live=null}
  const c=$('sync');c.hidden=false;
  if(!live||Date.now()/1000-live.now>30){c.className='chip bad';c.textContent='No live data'}
  else{const t=live.chrony.tracking,ok=synced();c.className='chip '+(ok?(t.stratum===1?'':'warn'):'bad');
    c.textContent=ok?'Synchronised · stratum '+t.stratum+' · '+(t.ref_name||t.refid):'Not synchronised'}
  if(csrf&&!$('overview').hidden&&!document.hidden){
    if(Date.now()-servicesAt>30000)loadServices().catch(()=>{});
    if(Date.now()-pastAt>9000)loadPast().catch(()=>{});
  }
  if(csrf){renderOverview();if(cfg)renderClock()}
}
function synced(){const t=live&&live.chrony.tracking;return !!t&&t.stratum>0&&t.stratum<16&&t.leap!=='Not synchronised'}
function card(k,v,s,cls){const c=el('div',null,'card');c.append(el('div',k),el('strong',v,cls),el('div',s||''));return c}
const long=s=>{const d=Math.floor(s/86400),h=Math.floor(s%86400/3600),m=Math.floor(s%3600/60);return d?d+'d '+h+'h':h?h+'h '+m+'m':m+'m'};
const ANTENNA={ok:'Connected',short:'Short circuit',open:'Not connected',starting:'Starting',unknown:'Unknown'};
const mark=ok=>ok?'good':'bad';
function notice(text,label,fn){const n=el('div',text,'notice');if(label){const b=el('button',label,'quiet');b.addEventListener('click',()=>fn(b));n.append(b)}return n}
let noticeKey='';
function renderOverview(){
  const list=[],p=pending||{packages:[]},go=h=>()=>{location.hash=h};
  if(cfg&&cfg.last_restart&&Date.now()/1000-cfg.last_restart>180&&!synced()&&cfg.can_revert)
    list.push(['The clock has not synchronised since the last change.','Revert it',b=>revert(b)]);
  for(const x of services)if(!x.active&&ROLE[x.name])list.push([x.name+' is stopped.'+(x.name==='chrony'?' This server is not giving the time to other devices.':x.name==='gpsd'?' There is no GPS time.':''),...(x.name==='chrony'||x.name==='gpsd'?['Start',b=>start(b,x.name)]:[])]);
  for(const x of (live&&live.problems)||[])list.push([x.text]);
  for(const [k,n] of Object.entries(NAME)){const l=alerts&&alerts[k].last;if(l&&l.error)list.push(['The last alert by '+n+' was not sent. '+l.error,'View',go('#alerts')])}
  if(p.reboot)list.push(['A reboot is needed'+(p.reboot_reasons.length?': '+p.reboot_reasons.join(', '):'')+'.']);
  const le=cert&&cert.acme;
  if(le&&le.on&&le.last&&le.last.error)list.push(['The HTTPS certificate was not renewed. '+le.last.error,'View',go('#cert')]);
  if(cert&&cert.until-Date.now()/1000<(le&&le.on?14:30)*86400)list.push([cert.until<Date.now()/1000?'The HTTPS certificate has expired.':'The HTTPS certificate expires on '+day(cert.until)+'.','View',go('#cert')]);
  if(p.packages.length)list.push([p.packages.length+(p.packages.length>1?' updates are':' update is')+' available.','View',go('#updates')]);
  if(p.services&&p.services.length)list.push(['These services need a restart to use their updated files: '+p.services.join(', ')+'.']);
  if(cfg&&cfg.hand_edited)list.push(['A chrony file managed by this page was edited by hand. If you save a change here, you will be asked before it is replaced.']);
  for(const w of (cfg&&cfg.warnings)||[])list.push([w+'.']);
  const key=JSON.stringify(list);if(key!==noticeKey){noticeKey=key;$('notices').replaceChildren(...list.map(a=>notice(...a)))}
  if(live)renderCards(live,p);
  const at=p.reboot_at;$('scheduled').hidden=$('reboot_cancel').hidden=!at;$('scheduled').textContent=at?'A reboot is scheduled for '+when(at)+'.':'';
}

function renderCards(s,p){
  const c=s.chrony,t=c.tracking||{},g=s.gps,y=s.system,net=c.sources.filter(x=>x.mode!=='#'),usable=net.filter(x=>'*+-'.includes(x.state)).length;
  const pps=c.sources.find(x=>x.name==='PPS')||{},pulse=s.pps.present&&s.pps.age<3,locked=pulse&&pps.state==='*',num=n=>n.toLocaleString('en-GB');
  const heard=g.sats.filter(x=>x.used&&x.snr).map(x=>x.snr),a=g.antenna,fixed=g.connected&&g.mode>=2;
  $('c_time').replaceChildren(card('PPS',locked?'Locked':pulse?'Pulsing':'No pulse',pulse?'Jitter '+fmt(pps.std_dev):'No signal from the receiver',mark(locked)),
    card('Clock offset',fmt(t.system_offset),'Average '+fmt(t.rms_offset)),
    card('Internet sources usable',usable+' of '+net.length,'They check the GPS clock',usable?'':'bad'),
    card('Clients in last hour',String(c.clients.active_1h),c.server?num(c.server.ntp_rx)+' requests, '+num(c.server.ntp_drop)+' dropped':''));
  $('c_gps').replaceChildren(card('GPS fix',fixed?g.mode+'D fix':'No fix',g.connected?'HDOP '+(g.hdop??'–')+' · PDOP '+(g.pdop??'–'):'gpsd is not running',mark(fixed)),
    card('Satellites in use',g.sats_used+' of '+g.sats_seen,'Of those visible'),
    card('Average signal',heard.length?Math.round(heard.reduce((x,n)=>x+n,0)/heard.length)+' dB-Hz':'–',heard.length?'Strongest '+Math.round(Math.max(...heard))+' dB-Hz':'No signals'),
    card('Antenna',a?ANTENNA[a.status]||'Unknown':'–',!a?'No report from the receiver':a.power===false?'Power off':a.power?'Power on':'',a&&(a.status==='short'||a.status==='open'||a.power===false)?'bad':''));
  const days=cert?Math.floor((cert.until-Date.now()/1000)/86400):0,n=p.packages.length,mb=x=>bytes(x*1048576);
  $('c_server').replaceChildren(card('CPU use',y.cpu_pct==null?'–':Math.round(y.cpu_pct)+'%','Load '+y.load.map(x=>x.toFixed(2)).join(' ')+' · '+y.cpus+' cores'),
    card('CPU temperature',y.temp_c==null?'–':y.temp_c+' °C',y.temp_c>=60?'Slightly slowed above 60 °C':'Slows slightly at 60 °C',y.temp_c>=75?'bad':''),
    card('Memory in use',Math.round(100*(1-y.mem_avail_mb/y.mem_total_mb))+'%',mb(y.mem_avail_mb)+' of '+mb(y.mem_total_mb)+' free'),
    card('Disk space free',bytes(y.disk_free),'of '+bytes(y.disk_total)+' ('+Math.floor(y.disk_free_pct)+'%)',y.disk_free_pct<10?'bad':''),
    card('Uptime',long(y.uptime),'Since '+when(s.now-y.uptime)),
    card('Power supply',y.low_voltage==null?'–':y.low_voltage?'Low voltage':'Good',y.low_voltage?'Check the adapter and cable':'',y.low_voltage==null?'':mark(!y.low_voltage)),
    card('Updates',!p.checked?'–':n?n+' available':'Up to date','Checked '+when(p.checked)),
    card('Certificate',!cert?'–':days<0?'Expired':days+(days===1?' day':' days'),cert?'Until '+day(cert.until):'',cert&&days<14?'bad':''));
}

// ---- server history ----
let span='recent',past=[],pastAt=0;
function drawPast(){
  if($('overview').hidden)return; const line=(id,c,key,fmt,opt)=>lineChart($(id),[{c,d:past.map(p=>p[key+'_min']==null?[p.t,p[key]]:[p.t,p[key],p[key+'_min'],p[key+'_max']])}],fmt,span,opt);
  // each scale covers a sensible range, so that small changes do not look like large ones
  line('h_temp','#ffb454','temp',v=>v.toFixed(0)+' °C',{include:[40,80]});
  line('h_cpu','#5aa9ff','cpu',v=>v.toFixed(0)+'%',{floor:0,include:[0,20]});
  line('h_mem','#3ddc97','mem',v=>v.toFixed(0)+'%',{floor:0,include:[0,100]});
}
async function loadPast(){
  pastAt=Date.now();const want=span,r=await fetch('/api/'+RANGES[want].file+'.json',{cache:'no-store'});if(!r.ok)return;
  const d=await r.json();if(want===span){past=d;drawPast()}
}
for(const b of document.querySelectorAll('.ranges button'))b.addEventListener('click',()=>{span=b.dataset.range;past=[];
  for(const x of document.querySelectorAll('.ranges button'))x.setAttribute('aria-pressed',x===b);drawPast();loadPast().catch(()=>{})});
addEventListener('resize',()=>{if(csrf)drawPast()});

// ---- services ----
const ROLE={chrony:'Time service',gpsd:'Reads the GPS receiver',nginx:'Web server','ntpdash-collector':'Live figures for these pages'};
let servicesAt=0,services=[];
async function loadServices(){
  servicesAt=Date.now();({services}=await op('service.status',{},{background:true}));
  const head=el('tr');['Service','Purpose','Status','Running for',''].forEach(h=>head.append(el('th',h)));
  $('t_services').replaceChildren(head,...services.map(s=>{const r=el('tr'),td=el('td');
    if(s.name==='chrony'||s.name==='gpsd')for(const [label,fn] of s.active?[['Restart',restart],['Stop',stop]]:[['Start',start]]){
      const b=el('button',label,label==='Start'?'':'quiet');b.setAttribute('aria-label',label+' '+s.name);b.addEventListener('click',()=>fn(b,s.name));td.append(b)}
    r.append(el('td',s.name),el('td',ROLE[s.name]||'','dim'),el('td',s.active?'Running':'Stopped',mark(s.active)),el('td',s.active&&s.since?long(Date.now()/1000-s.since):'–'),td);return r}));
  renderOverview();
}
const restart=(b,service)=>act(b,async()=>{
  if(!await ask({title:'Restart '+service+'?',text:service==='chrony'?'Time service will stop for a few seconds.':'GPS data will stop for a few seconds.',ok:'Restart'}))return;
  try{await op('service.restart',{service});say(service+' has restarted.','ok')}finally{if(csrf)loadServices().catch(()=>{})}});
const start=(b,service)=>act(b,async()=>{try{await op('service.start',{service});say(service+' has started.'+(service==='chrony'?' It takes about a minute to lock on to PPS.':' Satellites take up to a minute to appear.'),'ok')}finally{if(csrf)loadServices().catch(()=>{})}});
const stop=(b,service)=>act(b,async()=>{
  const password=await ask({title:'Stop '+service+'?',text:(service==='chrony'?'This server will stop giving the time to other devices.':'GPS time will stop, and the clock will follow the internet sources instead.')+' It stays off until you start it here or the server reboots.',password:true,ok:'Stop '+service,danger:true});
  if(password==null)return;try{await op('service.stop',{service},{password});say(service+' has stopped.','ok')}finally{if(csrf)loadServices().catch(()=>{})}});

// ---- configuration ----
async function loadConfig(){setConfig(await op('config.get'))}
function setConfig(c){cfg=c;draft=structuredClone(c.sources);renderSources();
  const f=$('f_clock').elements;f.gps_offset.value=c.refclocks.gps_offset;f.pps_offset.value=c.refclocks.pps_offset;
  $('f_allow').elements.allow.value=c.allow.join('\n');
  const w=c.firewall,nets=[w.lan,...w.ntp_only];
  $('fw_ranges').textContent='The firewall admits only '+(nets.length>1?nets.slice(0,-1).join(', ')+' and ':'')+nets.at(-1)+', whatever you enter here.'+(nets.length>1?' Networks other than '+w.lan+' get NTP only, with no SSH or web access.':'');
  renderClock();renderOverview()}
function renderClock(){
  const g=live&&live.chrony.sources.find(s=>s.name==='GPS');
  $('gps_now').textContent=g?'GPS time currently differs from PPS time by '+fmt(g.adj_offset)+'. A GPS offset of about '+(cfg.refclocks.gps_offset+g.adj_offset).toFixed(3)+' seconds would centre it.':'';
}
function renderSources(){
  const head=el('tr');['Type','Address',...FLAGS.map(f=>f[1]),''].forEach(h=>head.append(el('th',h)));
  $('t_sources').replaceChildren(head,...draft.map((s,i)=>{
    const r=el('tr',null,s.enabled?'':'off');r.append(el('td',s.type),el('td',s.address,'mono'));
    for(const [k,name] of FLAGS){const td=el('td'),c=el('input');c.type='checkbox';c.checked=s[k];c.setAttribute('aria-label',name+' '+s.address);
      c.addEventListener('change',()=>{s[k]=c.checked;if(c.checked&&k==='noselect')s.prefer=s.trust=false;if(c.checked&&(k==='prefer'||k==='trust'))s.noselect=false;renderSources();
        $('t_sources').rows[i+1].querySelectorAll('input')[FLAGS.findIndex(f=>f[0]===k)].focus()});td.append(c);r.append(td)}
    const td=el('td'),b=el('button','Remove','quiet');b.setAttribute('aria-label','Remove '+s.address);b.addEventListener('click',()=>{draft.splice(i,1);renderSources()});td.append(b);r.append(td);return r}));
  const same=JSON.stringify(draft)===JSON.stringify(cfg.sources);$('save_sources').disabled=$('undo_sources').disabled=same;
}
$('add').addEventListener('submit',e=>{e.preventDefault();const f=e.target.elements;
  draft.push({type:f.type.value,address:f.address.value.trim(),enabled:true,nts:f.nts.checked,prefer:false,trust:false,noselect:false});e.target.reset();renderSources()});
$('undo_sources').addEventListener('click',()=>{draft=structuredClone(cfg.sources);renderSources()});
async function change(name,args,done){ // retries once, with consent, over a hand-edited file
  let r;try{r=await op(name,{...args,version:cfg.version})}
  catch(e){if(e.code!=='drift'||!await ask({title:'Replace the hand-edited file?',text:e.message,ok:'Replace it',danger:true}))throw e;
    r=await op(name,{...args,version:cfg.version,force:true})}
  setConfig(r);say([done,...r.warnings.map(w=>w+".")].join('\n'),r.warnings.length?'':'ok');
}
$('save_sources').addEventListener('click',e=>act(e.target,()=>change('config.set_sources',{sources:draft},'The sources have been saved.')).then(()=>csrf&&renderSources()));
$('f_clock').addEventListener('submit',e=>{e.preventDefault();const f=e.target.elements,n=x=>x.value.trim()===''?NaN:Number(x.value);
  act(e.submitter,()=>{const refclocks={gps_offset:n(f.gps_offset),pps_offset:n(f.pps_offset)};
    if(Object.values(refclocks).some(isNaN))throw {message:'Enter each offset as a number of seconds.'};
    return change('config.set_refclocks',{refclocks},'The offsets have been saved. chrony has restarted, and will take about a minute to lock on to PPS again.')})});
$('f_allow').addEventListener('submit',e=>{e.preventDefault();const allow=e.target.elements.allow.value.split(/[\s,]+/).filter(Boolean);
  act(e.submitter,()=>change('config.set_allow',{allow},'The networks have been saved. chrony has restarted, and will take about a minute to lock on to PPS again.'))});
const revert=b=>act(b,async()=>{if(await ask({title:'Revert the last change?',text:'chrony will restart if the offsets or client networks are different.',ok:'Revert'}))await change('config.revert',{},'The previous configuration has been restored.')});
for(const b of document.querySelectorAll('.revert'))b.addEventListener('click',e=>{if(!cfg.can_revert)return say('There is no earlier configuration yet.');revert(e.target)});

// ---- settings backup ----
$('set_save').addEventListener('click',()=>{const now=new Date().toISOString();
  save('ntp-settings-'+now.slice(0,10)+'.json',JSON.stringify({format:'ntpdash-settings',format_version:1,saved:now,config:{sources:cfg.sources,refclocks:cfg.refclocks,allow:cfg.allow}},null,1)+'\n','application/json')});
$('set_load').addEventListener('click',()=>$('set_file').click());
$('set_file').addEventListener('change',e=>{const file=e.target.files[0];if(!file)return;
  act($('set_load'),async()=>{let s,text;
    try{if(file.size>30000)throw 0;s=JSON.parse(await file.text());const c=s.config,r=c.refclocks;
      text='Saved '+(isNaN(Date.parse(s.saved))?'on an unknown date':'on '+day(Date.parse(s.saved)/1000))+'. Sources: '+c.sources.map(x=>x.address+(x.enabled?'':' (off)')).join(', ')+'. GPS offset: '+r.gps_offset+' seconds. PPS offset: '+r.pps_offset+' seconds. Client networks: '+c.allow.join(', ')+'. chrony will restart if the offsets or client networks are different.'}
    catch(x){throw {message:'That is not a settings file from this page.'}}
    finally{e.target.value=''}
    if(await ask({title:'Restore these settings?',text,ok:'Restore'}))await change('config.restore',{settings:s},'The settings have been restored.')})});

// ---- services and reboot ----
async function reboot(b,args,text,ok){const password=await ask({title:'Reboot the server?',text,password:true,ok,danger:true});if(password==null)return;
  await act(b,async()=>{const r=await op('system.reboot',args,{password});if(args.at){pending.reboot_at=r.reboot_at;renderOverview();say('The reboot has been scheduled.','ok')}else say('The server is rebooting. This page will work again in about a minute, and you will need to log in.','ok')})}
$('reboot').addEventListener('click',e=>reboot(e.target,{},'Time service will stop for about a minute.','Reboot now'));
$('reboot_later').addEventListener('click',e=>{const at=$('reboot_at').value;if(at)reboot(e.target,{at},'The server will next reboot at '+at+', server time. Time service will stop for about a minute.','Schedule reboot')});
$('power_off').addEventListener('click',async e=>{
  const password=await ask({title:'Power off the server?',text:'Time service will stop, and will not come back by itself. This page cannot turn the server on again: someone must disconnect its power supply and connect it again.',password:true,ok:'Power off',danger:true});
  if(password!=null)await act(e.target,async()=>{await op('system.power_off',{},{password});say('The server is powering off. Wait until its green light stops flashing before you disconnect the power supply.','ok')})});
$('reboot_cancel').addEventListener('click',e=>act(e.target,async()=>{const r=await op('system.cancel_reboot');pending.reboot_at=r.reboot_at;renderOverview();say('The scheduled reboot has been cancelled.','ok')}));

// ---- updates ----
async function loadUpdates(background){pending=await op('updates.list',{},{background});renderUpdates();renderOverview()}
function available(p){const n=p.packages.length,sec=p.packages.filter(x=>x.security).length,held=p.packages.filter(x=>x.held).length;
  return n?n+(n>1?' updates are':' update is')+' available'+(sec?', including '+sec+' for security':'')+(held?'. '+held+(held>1?' are':' is')+' held back':'')+'.':'Everything is up to date.'}
function renderUpdates(){
  const p=pending,n=p.packages.length,held=p.packages.filter(x=>x.held).length,busy=p.jobs.update.running||p.jobs.upgrade.running;
  $('up_summary').textContent=(p.checked?available(p)+' Last checked on '+when(p.checked)+'.':'The server has not checked for updates yet.');
  $('up_install').disabled=busy||n===held;$('up_check').disabled=busy;
  if(!n)return $('t_updates').replaceChildren();
  const head=el('tr');['Package','Installed','Available','',''].forEach(h=>head.append(el('th',h)));
  $('t_updates').replaceChildren(head,...p.packages.map(x=>{const r=el('tr'),name=el('td',x.name,'mono'),td=el('td'),b=el('button','Changes','quiet');name.title=x.summary;
    b.setAttribute('aria-label','Changes in '+x.name);b.addEventListener('click',()=>act(b,async()=>{const c=await op('updates.changelog',{package:x.name});await ask({title:x.name,pre:c.text||'No changelog is available.',ok:'Close'})}));
    td.append(b);r.append(name,el('td',x.current,'mono'),el('td',x.new,'mono'),el('td',x.held?'Held back':x.security?'Security':'',x.security?'tag':'dim'),td);return r}));
}
const JOB={update:'Checking for updates',upgrade:'Installing updates'};
function resumeJob(){for(const j of ['upgrade','update'])if(pending.jobs[j].running)return follow(j)}
function result(text,cls){const r=$('job_result');r.textContent=text;r.className=cls||''}
function follow(job){
  clearTimeout(poll);let offset=0,id=null,misses=0,waited=0;const before=pending.checked,log=$('job_log');log.textContent='';result('Running…');$('job').hidden=false;$('job_title').textContent=JOB[job]+'…';$('up_check').disabled=$('up_install').disabled=true;
  const step=async()=>{let d;
    try{d=await op('job.log',{job,offset},{background:true});misses=0}
    catch(e){if(!csrf)return;if(++misses>60)return say(e.message,'bad');poll=setTimeout(step,2000);return} // the upgrade may restart this service
    if(id!==null&&d.id!==id&&d.id){offset=0;id=d.id;log.textContent='';poll=setTimeout(step,300);return} id=d.id||id;
    const end=log.scrollTop+log.clientHeight>log.scrollHeight-30;log.append(d.text);offset=d.offset;if(end)log.scrollTop=log.scrollHeight;
    if(d.running||offset<d.size){poll=setTimeout(step,d.running?1000:50);return}
    $('job_title').textContent=JOB[job];if(d.ok!==false)result('Counting the available updates…');finish(d.ok)};
  const finish=async ok=>{ // the package list is refreshed just after the job, so the result waits for it
    try{await loadUpdates(true)}catch(e){if(!csrf)return}
    const fresh=pending.checked>before;
    if(!fresh&&++waited<60)poll=setTimeout(()=>finish(ok),2000);
    if(ok===false)return result('Failed. The messages above show the reason.','bad');
    if(!fresh)return waited<60?0:result('Finished, but the list of available updates was not refreshed.','bad');
    const partial=job==='update'&&/^(Err:|W: |E: )/m.test(log.textContent),n=pending.packages.length;
    result((partial?'Finished with problems. Some package lists could not be downloaded, so updates may be missing. '+(n?available(pending):''):'Finished. '+available(pending))+(pending.reboot?' A reboot is needed.':''),partial||n||pending.reboot?'bad':'good')};
  step();
}
$('up_check').addEventListener('click',()=>act(null,async()=>{await op('updates.check');follow('update')}));
$('up_install').addEventListener('click',async e=>{const n=pending.packages.filter(x=>!x.held).length;
  const password=await ask({title:'Install '+n+' update'+(n>1?'s':'')+'?',text:'Some services may restart. No packages will be removed, and existing configuration files will be kept.',password:true,ok:'Install'});
  if(password!=null)act(null,async()=>{await op('updates.install',{},{password});follow('upgrade')})});

// ---- certificate ----
const day=t=>new Date(t*1000).toLocaleDateString('en-GB',{day:'numeric',month:'long',year:'numeric'});
async function loadCert(){if(!providers)providers=(await op('cert.providers',{},{background:true})).providers;cert=await op('cert.get',{},{background:true});renderCert();renderOverview()}
let providers=null,leEdit=false,lePoll=null;
function clearLe(){leEdit=false;clearTimeout(lePoll);$('f_le').reset();leFields()}
function leFields(){ // only the chosen provider's fields
  const p=providers&&providers[$('f_le').elements.provider.value]; if(!p)return;
  const link=el('a','Instructions for '+p.name);link.href=p.url;link.target='_blank';link.rel='noreferrer';
  $('le_hint').replaceChildren((p.hint||'Fill in the fields that your provider needs. Some are alternatives to each other.')+' ',link,'.');
  const field=f=>{const l=el('label',f.about+' '),n=el('code',f.name),i=el(f.kind==='file'?'textarea':'input');l.append(n);
    if(f.kind==='file'){i.rows=4;i.placeholder='Paste the contents of the file here'}else i.type=f.kind==='secret'?'password':'text';
    i.dataset.field=f.name;i.autocomplete=f.kind==='secret'?'new-password':'off';i.spellcheck=false;i.autocapitalize='none';l.append(i);return l};
  $('le_fields').replaceChildren(...p.fields.filter(f=>!f.extra).map(field));
  const extra=p.fields.filter(f=>f.extra);$('le_more').hidden=!extra.length;$('le_more').open=false;$('le_extra').replaceChildren(...extra.map(field))}
function renderLe(){const a=cert.acme,s=$('f_le').elements.provider;
  if(!s.options.length){s.replaceChildren(...Object.entries(providers).map(([k,p])=>new Option(p.name,k,k==='cloudflare',k==='cloudflare')));leFields()}
  $('le_names').textContent=a.names.join(', ');
  $('le_busy').hidden=!a.running;$('le_on').hidden=a.running||!a.on||leEdit;$('f_le').hidden=a.running||(a.on&&!leEdit);$('le_cancel').hidden=!leEdit;
  $('le_state').textContent=a.on?'This certificate renews itself through '+a.provider+'. The next renewal is on or soon after '+day(a.renews)+'.':'';
  const bad=!a.running&&a.last&&a.last.error;$('le_error').hidden=!bad;
  if(bad)$('le_error').textContent=(a.on?'The last renewal failed on ':'The last request failed on ')+when(a.last.time)+'. '+a.last.error+(a.last.detail?' Details: '+a.last.detail:'')+(a.on?' The server tries again every day.':'');
  clearTimeout(lePoll);if(a.running)lePoll=setTimeout(leWait,3000)}
async function leWait(){if(!csrf)return; // the web server reloads near the end, so one failed request means nothing
  try{cert=await op('cert.get',{},{background:true})}catch(e){if(csrf)lePoll=setTimeout(leWait,3000);return}
  renderCert();const a=cert.acme;
  if(!a.running&&a.last&&!a.last.error)say('The Let’s Encrypt certificate has been installed. Reload the page to use it.','ok')}
$('f_le').elements.provider.addEventListener('change',leFields);
$('le_edit').addEventListener('click',()=>{leEdit=true;renderLe()});
$('le_cancel').addEventListener('click',()=>{clearLe();renderLe()});
$('f_le').addEventListener('submit',async e=>{e.preventDefault();const f=e.target.elements,fields={};
  for(const i of e.target.querySelectorAll('[data-field]'))if(i.value.trim())fields[i.dataset.field]=i.value;
  const settings={provider:f.provider.value,fields};
  const password=await ask({title:'Get a Let’s Encrypt certificate?',text:'It replaces the current certificate once it has been issued. '+CERT_WARNING,password:true,ok:'Get certificate'});if(password==null)return;
  await act(e.target.querySelector('button:not([type])'),async()=>{cert=await op('cert.acme_start',{settings,agree:f.agree.checked},{password});clearLe();renderCert()})});
$('le_off').addEventListener('click',async e=>{if(!await ask({title:'Turn off automatic renewal?',text:'The stored credentials are deleted. The certificate stays in use until '+day(cert.until)+', and must be replaced before then.',ok:'Turn off'}))return;
  act(e.target,async()=>{cert=await op('cert.acme_off');renderCert();say('Automatic renewal is off.','ok')})});
function renderCert(){
  const c=cert,left=Math.floor((c.until-Date.now()/1000)/86400),dl=$('cert_info');
  $('cert_note').textContent=(c.self_signed?'This certificate is self-signed. Browsers warn about it until you trust it on each device: compare the fingerprint below with the one that the browser shows.':'This certificate was issued by a certificate authority. Devices that trust that authority show no warning.')
    +(c.missing.length?' It does not cover '+c.missing.join(' or ')+', so browsers will warn when you use '+(c.missing.length>1?'those addresses.':'that address.'):'');
  dl.replaceChildren();
  for(const [k,v] of [['Issued to',c.subject],['Issued by',c.self_signed?'Itself':c.issuer],['Covers',c.names.join(', ')||'No names'],['Valid from',day(c.from)],['Expires',day(c.until)+(left<0?' (expired)':' ('+left.toLocaleString('en-GB')+' day'+(left===1?'':'s')+' left)')],['Certificates in chain',String(c.chain)],['SHA-256 fingerprint',c.fingerprint]])
    dl.append(el('dt',k),el('dd',v,k==='SHA-256 fingerprint'?'mono':''));
  $('csr_box').hidden=!c.csr;$('csr_text').textContent=c.csr||'';renderLe();
}
function save(name,text,type='application/x-pem-file'){const a=el('a'),u=URL.createObjectURL(new Blob([text],{type}));a.href=u;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),1000)}
$('cert_download').addEventListener('click',()=>save('ntp-certificate.crt',cert.pem));
$('csr_download').addEventListener('click',()=>save('ntp-request.csr',cert.csr));
const CERT_WARNING='Your browser may show a warning or ask you to reload. Time service is not affected.';
$('f_cert').addEventListener('submit',async e=>{e.preventDefault();const f=e.target.elements,b=e.target.querySelector('button');
  const file=async i=>{const x=i.files[0];if(!x)return '';if(x.size>20000)throw {message:x.name+' is too large to be a PEM file.'};return x.text()};
  let args;const ok=await act(b,async()=>{const certificate=(await file(f.cert_file))||f.certificate.value,key=await file(f.key_file);
    if(!certificate.trim())throw {message:'Choose or paste a certificate first.'};args={certificate,...(key?{key}:{})};return true});
  if(!ok)return; const password=await ask({title:'Install this certificate?',text:CERT_WARNING,password:true,ok:'Install'});if(password==null)return;
  await act(b,async()=>{cert=await op('cert.install',args,{password});e.target.reset();renderCert();say('The certificate has been installed. Reload the page to use it.','ok')})});
$('csr_make').addEventListener('click',async e=>{
  if(cert.csr&&!await ask({title:'Replace the waiting request?',text:'A certificate issued for the earlier request will no longer work without its key.',ok:'Replace'}))return;
  act(e.target,async()=>{cert=await op('cert.request',{key_type:$('csr_type').value});renderCert();say('The request has been created.','ok')})});
$('cert_self').addEventListener('click',async e=>{const password=await ask({title:'Create a self-signed certificate?',text:'It replaces the current certificate. '+CERT_WARNING,password:true,ok:'Create'});if(password==null)return;
  act(e.target,async()=>{cert=await op('cert.self_sign',{},{password});renderCert();say('The self-signed certificate has been installed. Reload the page to use it.','ok')})});

// ---- alerts ----
async function loadAlerts(){alerts=await op('alerts.get',{},{background:true});renderAlerts()}
let mailEdit=false;
const lastSent=l=>!l?'No alerts have been sent yet.':l.error?'The last alert, on '+when(l.time)+', was not sent: '+l.error+' The server keeps trying.':'The last alert was sent on '+when(l.time)+'.';
function renderAlerts(){const t=alerts.telegram,e=alerts.email,p=t.pending,s=e.settings;
  $('al_on').hidden=!t.connected;$('f_alert').hidden=t.connected;$('al_code').hidden=!p;
  $('al_state').textContent=t.connected?'Alerts go to '+t.to+' on Telegram, from @'+t.bot+'. '+lastSent(t.last):'';
  $('al_num').textContent=p?p.code:'';$('al_until').textContent=p?'Valid until '+new Date(p.expires*1000).toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit'})+'.':'';
  $('em_on').hidden=!e.connected;$('f_email').hidden=e.connected&&!mailEdit;$('em_cancel').hidden=!e.connected;
  $('em_state').textContent=e.connected?'Alerts go to '+s.to.join(', ')+', from '+s.from+', through '+s.host+' (port '+s.port+', '+{tls:'SSL/TLS',starttls:'STARTTLS',none:'not encrypted'}[s.security]+'). '+lastSent(e.last):''}
$('f_alert').addEventListener('submit',e=>{e.preventDefault();const f=e.target.elements,token=f.token.value.trim();f.token.value='';
  act(e.submitter,async()=>{alerts=await op('alerts.connect',{token});renderAlerts()})});
$('al_done').addEventListener('click',e=>act(e.target,async()=>{alerts=await op('alerts.confirm');renderAlerts();say('Telegram is connected. A message has been sent to your phone.','ok')}));
$('f_email').elements.security.addEventListener('change',e=>{const p=$('f_email').elements.port;if(['465','587','25',''].includes(p.value))p.value={tls:465,starttls:587,none:25}[e.target.value]});
$('em_edit').addEventListener('click',()=>{const f=$('f_email').elements,s=alerts.email.settings;for(const k of ['host','port','security','username','from'])f[k].value=s[k];f.to.value=s.to.join(', ');f.password.value='';
  mailEdit=true;renderAlerts();say(s.username?'Enter the password again to save a change.':'');f.host.focus()});
$('em_cancel').addEventListener('click',()=>{mailEdit=false;$('f_email').reset();renderAlerts();say('')});
$('f_email').addEventListener('submit',e=>{e.preventDefault();const f=e.target.elements,settings={host:f.host.value.trim(),port:Number(f.port.value),security:f.security.value,username:f.username.value.trim(),password:f.password.value,
    from:f.from.value.trim(),to:f.to.value.split(/[\s,;]+/).filter(Boolean)};
  act(e.submitter,async()=>{alerts=await op('alerts.set_email',{settings});mailEdit=false;e.target.reset();renderAlerts();say('Email is set up. The mail server has accepted a test message, so check that it arrives. Look in the junk folder too.','ok')})});
const NAME={telegram:'Telegram',email:'email'};
for(const b of document.querySelectorAll('[data-test]'))b.addEventListener('click',()=>act(b,async()=>{await op('alerts.test',{channel:b.dataset.test});say('The test message has been sent.','ok')}));
for(const b of document.querySelectorAll('[data-off]'))b.addEventListener('click',()=>act(b,async()=>{const channel=b.dataset.off,n=NAME[channel];
  if(!await ask({title:'Disconnect '+n+'?',text:'You will no longer be told about faults by '+n+'. Its settings and '+(channel==='email'?'password':'bot token')+' are deleted from the server.',ok:'Disconnect',danger:true}))return;
  alerts=await op('alerts.disconnect',{channel});mailEdit=false;renderAlerts();say('Alerts by '+n+' have been turned off.','ok')}));

// ---- account ----
$('f_password').addEventListener('submit',e=>{e.preventDefault();const f=e.target.elements,current=f.current.value,next=f.new.value;
  act(e.submitter,async()=>{if(next!==f.again.value)throw {message:'The new passwords do not match.'};
    if(next===current)throw {message:'The new password must be different from the current one.'};
    await op('account.set_password',{new:next},{password:current});f.current.value=f.new.value=f.again.value='';say('Your password has been changed. Any other sessions have been logged out.','ok')})});

// ---- audit ----
const ACTION={login:'Log in',logout:'Log out','config.set_sources':'Change time sources','config.set_refclocks':'Change GPS and PPS offsets','config.set_allow':'Change client networks','config.revert':'Revert last change','config.restore':'Restore settings',
  'service.restart':'Restart service','service.start':'Start service','service.stop':'Stop service','updates.check':'Check for updates','updates.changelog':'View changelog','updates.install':'Install updates','cert.request':'Request certificate','cert.install':'Install certificate','cert.self_sign':'Create self-signed certificate','cert.acme_start':'Request Let’s Encrypt certificate','cert.acme_issue':'Install Let’s Encrypt certificate','cert.acme_off':'Turn off automatic renewal','system.reboot':'Reboot','system.power_off':'Power off','system.cancel_reboot':'Cancel reboot','account.set_password':'Change password','alerts.connect':'Enter Telegram token','alerts.confirm':'Connect Telegram','alerts.set_email':'Set up email alerts','alerts.test':'Send test alert','alerts.disconnect':'Disconnect alerts','audit.clear':'Clear log'};
const num=n=>n.toLocaleString('en-GB');
const bytes=n=>{const u=['bytes','kB','MB','GB','TB'];let i=0;while(n>=1000&&i<4){n/=1000;i++}return (i&&n<10?n.toFixed(1):Math.round(n))+' '+u[i]};
let auditAt=0;
async function loadAudit(){const count=+$('au_count').value,{entries,total,size,disk_free:free,disk_total:disk}=await op('audit.list',{offset:auditAt,count});
  if(auditAt&&auditAt>=total){auditAt=0;return loadAudit()} // the log was cleared meanwhile
  $('au_usage').textContent='Log size: '+bytes(size)+'. Free disk space: '+bytes(free)+' of '+bytes(disk)+' ('+Math.floor(100*free/disk)+'%).';
  $('au_range').textContent=total?num(auditAt+1)+' to '+num(Math.min(auditAt+count,total))+' of '+num(total):'The log is empty.';$('au_back').disabled=!auditAt;$('au_next').disabled=auditAt+count>=total;$('t_audit').parentElement.scrollTop=0;
  const head=el('tr');['Time','User','From','Action','Result','Detail'].forEach(h=>head.append(el('th',h)));
  $('t_audit').replaceChildren(head,...entries.map(x=>{const r=el('tr');r.append(el('td',x.time.replace('T',' ').replace('Z',''),'mono nowrap'),el('td',x.user),el('td',x.addr,'mono nowrap'),el('td',ACTION[x.op]||x.op),
    el('td',x.result==='ok'?'Done':x.result==='error'?'Error':x.result.replace(/^refused: /,'Refused: '),x.result==='ok'?'good':'tag'),el('td',x.detail?summary(x.detail):'','mono'));return r}))}
const auditTo=n=>{auditAt=Math.max(0,n);act(null,loadAudit)};
$('au_count').addEventListener('change',()=>auditTo(0));
$('au_back').addEventListener('click',()=>auditTo(auditAt-$('au_count').value));
$('au_next').addEventListener('click',()=>auditTo(auditAt+ +$('au_count').value));
$('au_clear').addEventListener('click',async()=>{
  const password=await ask({title:'Clear the audit log?',text:'This permanently deletes every entry, including older ones that are not on this page. It cannot be undone. The new log starts with an entry that says who cleared it.',password:true,ok:'Clear Log',danger:true});
  if(password!=null)act(null,async()=>{await op('audit.clear',{},{password});auditAt=0;await loadAudit();say('The audit log has been cleared.','ok')})});
function summary(d){ // sources lists are long, so show only what changed
  if(Array.isArray(d.before)&&Array.isArray(d.after)){const k=x=>typeof x==='string'?x:[x.type,x.address,...FLAGS.map(f=>f[0]).filter(f=>f==='enabled'?!x[f]:x[f]).map(f=>f==='enabled'?'off':f)].join(' ');
    const a=d.before.map(k),b=d.after.map(k);return [...a.filter(x=>!b.includes(x)).map(x=>'− '+x),...b.filter(x=>!a.includes(x)).map(x=>'+ '+x)].join('; ')||'Order changed'}
  if(d.before&&d.after)return Object.keys(d.after).filter(k=>d.before[k]!==d.after[k]).map(k=>(k==='gps_offset'?'GPS':'PPS')+' offset: '+d.before[k]+' to '+d.after[k]+' seconds').join('; ')||'No difference';
  if(d.at)return d.at==='now'?'Immediately':'At '+d.at;
  if(d.certificate)return 'Expires '+d.certificate.until+'; issued by '+d.certificate.issuer+'; fingerprint '+d.certificate.fingerprint.slice(0,23)+'…';
  if(d.provider)return 'DNS provider: '+(providers&&providers[d.provider]?providers[d.provider].name:d.provider);
  if(d.cleared!=null)return num(d.cleared)+' '+(d.cleared===1?'entry':'entries')+' deleted';
  if(d.remembered)return 'Remembered for 30 days';
  if(d.alerts)return 'To '+d.alerts;
  if(d.channel)return NAME[d.channel]==='email'?'Email':'Telegram';
  if(d.service||d.package)return d.service||d.package;
  if(d.packages)return d.packages.join(', ');
  return Object.values(d).filter(v=>v&&v.before).map(summary).join('; ')}

// ---- start ----
(async()=>{tick();setInterval(tick,5000);setInterval(()=>{if(csrf&&!document.hidden)http('GET','session',null,true).catch(()=>{})},60000);
  try{await enter(await http('GET','session'))}catch(e){showLogin(e.code==='unauthenticated'?'':e.message)}})();
const clock=()=>{$('utc').textContent=new Date().toISOString().replace('T',' ').slice(0,19)+' UTC'};clock();setInterval(clock,500);
