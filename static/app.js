'use strict';
// All server-provided text is inserted with textContent (never innerHTML).
const $ = id => document.getElementById(id);
const COL = {GPS:'#5aa9ff',GLONASS:'#ff6b6b',Galileo:'#3ddc97',BeiDou:'#ffb454',SBAS:'#c792ea',QZSS:'#f78fb3','?':'#8b97b8'};
const ORBIT_KM = {GPS:26560,GLONASS:25508,Galileo:29600,BeiDou:27906,SBAS:42164,QZSS:42164,'?':26560};
const R_E = 6371;
$('site').textContent = location.hostname;
let state = null, hist = [], globe = null, range = 'recent';

function el(tag, text, cls){const e=document.createElement(tag); if(text!==undefined&&text!==null)e.textContent=text; if(cls)e.className=cls; return e}
function fmtT(s){ // seconds -> readable
  if(s==null||isNaN(s))return '–'; const a=Math.abs(s);
  if(a<1e-6)return (s*1e9).toFixed(0)+' ns'; if(a<1e-3)return (s*1e6).toFixed(1)+' µs';
  if(a<1)return (s*1e3).toFixed(2)+' ms'; return s.toFixed(3)+' s';}
const ANTENNA={ok:'no antenna short circuit',short:'antenna short circuit',open:'antenna not connected',starting:'antenna check starting',unknown:'antenna state unknown'};
function fmtUp(s){const d=Math.floor(s/86400),h=Math.floor(s%86400/3600),m=Math.floor(s%3600/60);return (d?d+'d ':'')+h+'h '+m+'m'}
function fmtAgo(s){if(s==null)return '–'; if(s<90)return s+'s'; if(s<5400)return Math.round(s/60)+'m'; if(s<172800)return Math.round(s/3600)+'h'; return Math.round(s/86400)+'d'}
function card(k,v,s,cls){const c=el('div',null,'card');c.append(el('div',k,'k'),el('div',v,'v'+(cls?' '+cls:'')),el('div',s||'','s'));return c}

const STATUS={'*':'In use','+':'Combined','-':'Standby','?':'Unusable','x':'Disagrees','~':'Unstable'};
const ppm=n=>n==null?'–':n.toFixed(3)+' ppm';
const num=n=>n.toLocaleString('en-GB');
function srcName(x,sel){const td=el('td',x.name,sel?'sel':'');if(x.address&&x.address!==x.name)td.append(el('span',' '+x.address,'dim addr'));return td}

function render(){
  const s=state, c=s.chrony, tr=c.tracking||{}, g=s.gps, sy=s.system;
  $('model').textContent=sy.model?' · '+sy.model:'';
  const synced=tr.stratum!=null&&tr.stratum<16&&tr.leap!=='3'&&tr.leap!=='Not synchronised';
  const chip=$('chip'), pps=['PPS','GPS'].includes(tr.ref_name);
  chip.className='chip '+(synced?(pps?'ok':'warn'):'bad');
  chip.textContent=synced?('Synchronised · stratum '+tr.stratum+' · '+(tr.ref_name||tr.refid)):'Not synchronised';
  const b=$('banner');
  const notes=[], problems=s.problems||[];
  for(const p of problems)notes.push(p.text+' Since '+new Date(p.since*1000).toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit'})+'.');
  if(sy.reboot_required)notes.push('A reboot is needed'+(sy.reboot_pkgs.length?' to finish updating '+sy.reboot_pkgs.join(', '):'')+'.');
  if(sy.updates)notes.push(sy.updates+(sy.updates>1?' updates are':' update is')+' available'+(sy.security_updates?', including '+sy.security_updates+' for security':'')+'.');
  b.hidden=!notes.length;b.className='banner'+(problems.length?' bad':'');b.textContent=notes.join('\n');
  const pp=s.pps||{}, ps=(c.sources||[]).find(x=>x.name==='PPS')||{};
  const pulsing=pp.present&&pp.age<3, ppsState=!pulsing?'No pulse':(ps.state==='*'?'Locked':'Pulsing');
  const ant=g.antenna, antText=ant?' · '+(ant.power===false?'antenna power off':ANTENNA[ant.status]):'';
  const antBad=ant&&(ant.status==='short'||ant.status==='open'||ant.power===false);
  // order: clock, GPS, clients, then the server itself
  const cards=$('cards'); cards.replaceChildren(
    card('PPS',ppsState,pulsing?'Offset '+fmtT(ps.adj_offset)+' · jitter '+fmtT(ps.std_dev)+' · pulse '+num(pp.sequence):'No signal on /dev/pps0',ppsState==='Locked'?'ok':'bad'),
    card('Clock offset',fmtT(tr.system_offset),'Last update '+fmtT(tr.last_offset)+' · average '+fmtT(tr.rms_offset)),
    card('Frequency error',ppm(tr.freq_ppm),'Skew '+ppm(tr.skew_ppm)),
    card('Root delay',fmtT(tr.root_delay),'Dispersion '+fmtT(tr.root_dispersion)),
    card('GPS fix',['No fix','No fix','2D fix','3D fix'][g.mode]||'–',g.connected?('HDOP '+(g.hdop??'–')+' · PDOP '+(g.pdop??'–')+antText):'The GPS service is not running',g.mode>=2&&!antBad?'ok':'bad'),
    card('Satellites in use',String(g.sats_used),g.sats_seen+' visible'),
    card('Clients in last hour',String(c.clients.active_1h),c.clients.total+' since the service started'),
    card('NTP requests',(c.server?num(c.server.ntp_rx):'–'),(c.server?num(c.server.ntp_drop)+' dropped':'')),
    card('Uptime',fmtUp(sy.uptime),'Load '+sy.load.map(x=>x.toFixed(2)).join(' ')),
    card('CPU temperature',sy.temp_c==null?'–':sy.temp_c+' °C',sy.mem_avail_mb+' MB of '+sy.mem_total_mb+' MB memory free'),
    card('System',sy.os.replace('Debian GNU/Linux','Debian'),sy.kernel+' · '+sy.arch));
  // sources
  const t=$('t_src'); const th=el('tr');
  ['Status','Source','Stratum','Reach','Last reply','Offset','Margin of error','Standard deviation'].forEach((h,i)=>th.append(el('th',h,i>1?'n':'')));
  const rank=x=>x.state==='*'?0:x.mode==='#'?1:2; // in use, then GPS and PPS, then internet sources by name
  const rows=[th]; [...(c.sources||[])].sort((a,b)=>rank(a)-rank(b)||a.name.localeCompare(b.name,'en-GB')).forEach(x=>{const r=el('tr');
    const sel=x.state==='*'; r.append(el('td',STATUS[x.state]||x.state,sel?'sel':'dim'),srcName(x,sel),el('td',x.stratum,'n'),
      el('td',Math.round(x.reach.toString(2).replace(/0/g,'').length/8*100)+'%','n'),el('td',x.last_rx==null?'–':fmtAgo(x.last_rx)+' ago','n'),el('td',fmtT(x.adj_offset),'n'),el('td',fmtT(x.error),'n'),el('td',fmtT(x.std_dev),'n')); rows.push(r)});
  t.replaceChildren(...rows);
  // clients
  $('cl_sum').textContent=c.clients.active_1h+' active in the last hour, '+c.clients.total+' in total';
  const tc=$('t_cl'); const h2=el('tr'); ['Address','Name','Requests','Dropped','Average interval','Last seen'].forEach((h,i)=>h2.append(el('th',h,i>1?'n':'')));
  const cr=[h2]; c.clients.list.forEach(x=>{const r=el('tr'); r.append(el('td',x.addr),el('td',x.name||'–',x.name?'':'dim'),el('td',num(x.ntp),'n'),el('td',x.ntp_drop,'n'),
      el('td',x.interval==null?'–':fmtAgo(Math.round(2**x.interval)),'n'),el('td',x.last==null?'–':fmtAgo(x.last)+' ago','n')); cr.push(r)});
  if(cr.length===1){const r=el('tr');r.append(el('td','No clients yet.','dim'));cr.push(r)}
  tc.replaceChildren(...cr);
  $('foot').textContent='Updated '+new Date(s.now*1000).toLocaleTimeString('en-GB')+'. This page refreshes every 2 seconds.';
  drawSky(); drawSignals(); updateGlobe(); listSatellites();
}

// ---- satellite table ----
function listSatellites(){
  if(!state)return; const g=state.gps,seen=g.sats||[];
  $('sat_sum').textContent='('+g.sats_seen+' visible, '+g.sats_used+' in use)';
  if(!$('satlist').open)return;
  const key=s=>s.gnss+' '+s.prn,names=new Map(); // the globe has worked out which satellite each number is
  for(const p of placed){const s=used.get(p.sat.id);if(s)names.set(key(s),p.sat.name)}
  const head=el('tr');['Status','Satellite','System','Number','Signal','Above the horizon','Direction'].forEach((h,i)=>head.append(el('th',h,i>2?'n':'')));
  // not by signal: that changes all the time, and the rows would jump about
  const rows=[...seen].sort((a,b)=>b.used-a.used||a.gnss.localeCompare(b.gnss)||a.prn-b.prn).map(s=>{const r=el('tr'),name=el('td',null,s.used?'':'dim'),dot=el('i');
    dot.style.background=COL[s.gnss]||COL['?'];name.append(dot,names.get(key(s))||key(s));
    r.append(el('td',s.used?'In use':'Not in use',s.used?'sel':'dim'),name,el('td',s.gnss==='?'?'Unknown':s.gnss,s.used?'':'dim'),el('td',s.prn,'n'),el('td',s.snr?Math.round(s.snr)+' dB-Hz':'–','n'),
      el('td',s.el==null?'–':Math.round(s.el)+'°','n'),el('td',s.az==null||s.el==null?'–':compass(s.az)+' ('+Math.round(s.az)+'°)','n'));return r});
  if(!rows.length){const r=el('tr');r.append(el('td','No satellites yet.','dim'));rows.push(r)}
  $('t_sat').replaceChildren(head,...rows);
}
$('satlist').addEventListener('toggle',listSatellites);

// ---- charts ----
function drawCharts(){
  lineChart($('c_off'),[{c:'#5aa9ff',d:hist.map(p=>p.off_min==null?[p.t,p.off]:[p.t,p.off,p.off_min,p.off_max])}],v=>fmtT(v),range,{trim:.01});
  lineChart($('c_sat'),[{c:'#3ddc97',d:hist.map(p=>[p.t,p.used])},{c:'#8b97b8',d:hist.map(p=>[p.t,p.seen])}],v=>v.toFixed(0),range,{floor:0});
}
function setRange(name){
  range=name;hist=[];
  document.querySelectorAll('.ranges button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.range===name));
  document.querySelectorAll('.span').forEach(e=>e.textContent=RANGES[name].label);
  drawCharts();tickHist();
}

// ---- sky plot ----
function drawSky(){
  const cv=$('sky'),[x,w,h]=setupCanvas(cv),cx=w/2,cy=h/2,R=Math.min(w,h)/2-22; x.clearRect(0,0,w,h);
  x.strokeStyle='#25304f';x.fillStyle='#8b97b8';x.font='11px system-ui';x.textAlign='center';
  [0,30,60].forEach(e=>{x.beginPath();x.arc(cx,cy,R*(90-e)/90,0,7);x.stroke()});
  for(let a=0;a<360;a+=45){const r=a*Math.PI/180;x.beginPath();x.moveTo(cx,cy);x.lineTo(cx+R*Math.sin(r),cy-R*Math.cos(r));x.stroke()}
  [['N',0],['E',90],['S',180],['W',270]].forEach(([l,a])=>{const r=a*Math.PI/180;x.fillText(l,cx+(R+12)*Math.sin(r),cy-(R+12)*Math.cos(r)+4)});
  (state.gps.sats||[]).forEach(s=>{if(s.az==null||s.el==null)return;const r=s.az*Math.PI/180,d=R*(90-s.el)/90,px=cx+d*Math.sin(r),py=cy-d*Math.cos(r);
    x.beginPath();x.arc(px,py,7,0,7);x.fillStyle=COL[s.gnss]||COL['?'];x.globalAlpha=s.used?1:.35;x.fill();x.globalAlpha=1;
    x.fillStyle='#0b1020';x.font='bold 8px system-ui';x.fillText(s.prn,px,py+3);});
  const iss=placed.find(p=>p.sat.kind==='ISS'&&p.pos.el>0);
  if(iss){const r=iss.pos.az*Math.PI/180,d=R*(90-iss.pos.el)/90;x.fillStyle='#fff';x.font='bold 13px system-ui';x.fillText('★ ISS',cx+d*Math.sin(r),cy-d*Math.cos(r)+4)}
}

// ---- signal strength ----
function drawSignals(){
  const cv=$('snr'),[x,w,h]=setupCanvas(cv);x.clearRect(0,0,w,h);
  const sys=Object.keys(COL),sats=(state.gps.sats||[]).filter(s=>s.snr>0).sort((a,b)=>sys.indexOf(a.gnss)-sys.indexOf(b.gnss)||a.prn-b.prn);
  const best=sats.filter(s=>s.used).map(s=>s.snr).sort((a,b)=>b-a).slice(0,4);
  $('snrsum').textContent=best.length?'Average of the strongest '+best.length+' in use: '+Math.round(best.reduce((a,b)=>a+b)/best.length)+' dB-Hz.':'';
  cv.setAttribute('aria-label',sats.length?'Signal strength of '+sats.length+' satellites':'No satellite signals');
  x.font='11px system-ui';x.fillStyle='#8b97b8';
  if(!sats.length){x.fillText('No satellite signals.',0,h/2);return}
  const pad={l:22,t:6,b:16},top=Math.max(50,...sats.map(s=>s.snr)),Y=v=>h-pad.b-v/top*(h-pad.t-pad.b),step=(w-pad.l)/sats.length;
  x.strokeStyle='#25304f';x.textAlign='right';
  for(let v=0;v<=top;v+=10){if(v%20&&v)continue;x.beginPath();x.moveTo(pad.l,Y(v));x.lineTo(w,Y(v));x.stroke();x.fillText(v,pad.l-5,Y(v)+4)}
  x.textAlign='center';x.font=(step<16?8:10)+'px system-ui';
  sats.forEach((s,i)=>{const cx=pad.l+step*(i+.5),bw=Math.max(3,Math.min(16,step-3));
    x.fillStyle=COL[s.gnss]||COL['?'];x.globalAlpha=s.used?1:.35;x.fillRect(cx-bw/2,Y(s.snr),bw,h-pad.b-Y(s.snr));x.globalAlpha=1;
    x.fillStyle='#8b97b8';x.fillText(s.prn,cx,h-4)});
}

// ---- globe ----
function satGeo(obs,s){ // az/el -> sub-satellite lat/lon on a spherical Earth
  const d2r=Math.PI/180,la=obs.lat*d2r,lo=obs.lon*d2r,az=s.az*d2r,e=s.el*d2r,Rr=R_E+(obs.alt||0)/1000,r=ORBIT_KM[s.gnss]||26560;
  const O=[Rr*Math.cos(la)*Math.cos(lo),Rr*Math.cos(la)*Math.sin(lo),Rr*Math.sin(la)];
  const E=[-Math.sin(lo),Math.cos(lo),0],N=[-Math.sin(la)*Math.cos(lo),-Math.sin(la)*Math.sin(lo),Math.cos(la)],U=[Math.cos(la)*Math.cos(lo),Math.cos(la)*Math.sin(lo),Math.sin(la)];
  const k=[Math.sin(az)*Math.cos(e),Math.cos(az)*Math.cos(e),Math.sin(e)];
  const u=[0,1,2].map(i=>E[i]*k[0]+N[i]*k[1]+U[i]*k[2]);
  const b=O[0]*u[0]+O[1]*u[1]+O[2]*u[2],c=Rr*Rr-r*r,disc=b*b-c; if(disc<0)return null;
  const dd=-b+Math.sqrt(disc),P=[0,1,2].map(i=>O[i]+dd*u[i]),n=Math.hypot(...P);
  return {lat:Math.asin(P[2]/n)/d2r,lng:Math.atan2(P[1],P[0])/d2r};
}
const NAMES={GPS:'GPS',GLONASS:'GLONASS',Galileo:'Galileo',BeiDou:'BeiDou',SBAS:'SBAS (corrections for aircraft and ships)',QZSS:'QZSS',ISS:'Space station'};
COL.ISS='#ffffff';
let orbits=[], placed=[], used=new Map(), picked=null, pass=null, passFor=0, labels=new Map(), home=null;
function marker(id){const n=el('div');n.append(el('i'),el('span'));if(id)n.addEventListener('click',()=>pick(id));return n}
const showAlt=km=>km<2000?.1:km<30000?.5:.75;   // squeezed: the real heights would not fit on screen
const rgba=(hex,a)=>'rgba('+[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)).join(',')+','+a+')';
const clockTime=d=>d.toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit'});
const compass=a=>['north','north-east','east','south-east','south','south-west','west','north-west'][Math.round(a/45)%8];
function initGlobe(){
  if(typeof Globe==='undefined'||globe)return;
  const box=$('globe');
  globe=Globe()(box).globeImageUrl('vendor/earth-night.jpg').backgroundImageUrl('vendor/night-sky.png')
    .atmosphereColor('#5aa9ff').width(box.clientWidth).height(box.clientHeight)
    .htmlLat('lat').htmlLng('lng').htmlAltitude('alt').htmlElement('node').htmlTransitionDuration(0)
    .htmlElementVisibilityModifier((n,shown)=>{n.style.visibility=shown?'visible':'hidden'})
    .pathPoints('pts').pathPointLat(p=>p[0]).pathPointLng(p=>p[1]).pathPointAlt(p=>p[2]).pathColor('color').pathStroke('w').pathDashLength('dash').pathDashGap('gap').pathDashAnimateTime('ms').pathTransitionDuration(0)
    .ringLat('lat').ringLng('lng').ringColor(()=>t=>'rgba(61,220,151,'+(1-t)+')').ringMaxRadius(4).ringPropagationSpeed(2).ringRepeatPeriod(1400);
  const c=globe.controls();c.autoRotate=true;c.autoRotateSpeed=.6;c.enableZoom=true;
  globe.pointOfView({lat:50,lng:-2,altitude:2.4},0);
  $('rot').addEventListener('change',e=>{c.autoRotate=e.target.checked});
  $('allsats').addEventListener('change',drawGlobe);
  $('satpick').addEventListener('change',e=>pick(e.target.value));
  new ResizeObserver(()=>globe.width(box.clientWidth).height(box.clientHeight)).observe(box);
  const lg=$('legend');Object.entries(COL).filter(([k])=>k!=='?').forEach(([k,v])=>{const s=el('span');const i=el('i');i.style.background=v;s.append(i,k);lg.append(s)});
}
function pick(id){picked=String(id)===picked?null:String(id)||null;$('satpick').value=picked||'';
  const p=placed.find(p=>String(p.sat.id)===picked);if(p){$('rot').checked=false;globe.controls().autoRotate=false;globe.pointOfView({lat:p.pos.lat,lng:p.pos.lng,altitude:2.6},900)}drawGlobe()}
// Work out where everything is. Satellites the receiver reports but CelesTrak does not list use the old estimate.
function place(){
  const obs=state.gps.pos,now=new Date(),seen=state.gps.sats||[];
  placed=orbits.map(sat=>({sat,pos:Orbits.locate(sat,now,obs)})).filter(p=>p.pos);
  used=obs?Orbits.match(seen,placed):new Map();
  if(!obs)return; const paired=new Set(used.values());
  seen.filter(s=>!paired.has(s)&&s.az!=null&&s.el!=null).forEach(s=>{const g=satGeo(obs,s);if(!g)return;const id=s.gnss+s.prn,n=s.gnss==='SBAS'&&s.prn<100?s.prn+87:s.prn;
    placed.push({guess:true,sat:{id,kind:s.gnss,name:s.gnss+' '+n,short:({SBAS:'S',GPS:'G'}[s.gnss]||'')+n},pos:{...g,az:s.az,el:s.el,km:(ORBIT_KM[s.gnss]||26560)-R_E}});used.set(id,s)});
}
function updateGlobe(){
  initGlobe(); if(!globe||!state)return; if(Date.now()-(updateGlobe.last||0)<3500)return; updateGlobe.last=Date.now();
  place();drawGlobe();
}
// Put each label on whichever side of its dot is free. A label keeps its side while that still works.
const SIDES=['right','left','above','below'];
function arrangeLabels(){
  if(document.hidden||!globe)return;
  const nodes=[...document.querySelectorAll('.sat.strong,.sat.home')].filter(n=>n.style.visibility!=='hidden'),taken=[];
  const work=nodes.map(n=>{const r=n.getBoundingClientRect(),s=n.lastChild;return {n,x:r.left+r.width/2,y:r.top+r.height/2,w:s.offsetWidth,h:s.offsetHeight}});
  work.forEach(o=>taken.push([o.x-4,o.y-4,o.x+4,o.y+4]));
  for(const o of work){
    const at={right:[o.x+7,o.y-o.h/2],left:[o.x-7-o.w,o.y-o.h/2],above:[o.x-o.w/2,o.y-7-o.h],below:[o.x-o.w/2,o.y+7]};
    const box=s=>[at[s][0],at[s][1],at[s][0]+o.w,at[s][1]+o.h], hits=s=>{const b=box(s);return taken.filter(t=>b[0]<t[2]&&t[0]<b[2]&&b[1]<t[3]&&t[1]<b[3]).length};
    const now=o.n.dataset.side||'right', best=[now,...SIDES].reduce((a,s)=>hits(s)<hits(a)?s:a);
    o.n.dataset.side=best;taken.push(box(best));
  }
}
function drawGlobe(){
  if(!globe||!state)return; const obs=state.gps.pos,all=$('allsats').checked,keep=new Map(),paths=[];
  for(const p of placed){const id=String(p.sat.id),r=used.get(p.sat.id),up=p.pos.el>0,iss=p.sat.kind==='ISS',sel=id===picked;
    if(!all&&!up&&!iss&&!sel)continue;
    const d=labels.get(id)||{id,node:marker(id)}, hex=COL[p.sat.kind]||COL['?'], strong=sel||iss||(r&&r.used);
    Object.assign(d,{lat:p.pos.lat,lng:p.pos.lng,alt:showAlt(p.pos.km)});
    d.node.className='sat'+(strong?' strong':up?' up':'')+(sel?' sel':'');d.node.style.color=hex;d.node.lastChild.textContent=strong?p.sat.short:'';d.node.title=p.sat.name;
    keep.set(id,d);
    if(obs&&r&&r.used)paths.push({pts:[[d.lat,d.lng,d.alt],[obs.lat,obs.lon,.01]],color:rgba(hex,.7),w:null,dash:.08,gap:.04,ms:4000}); // the dashes move along the points in order, as the signal does
    if(p.guess)continue;
    if(iss||sel)paths.push({pts:Orbits.path(p.sat,new Date(),Orbits.period(p.sat),iss?90:120,d.alt),color:rgba(hex,sel?.9:.35),w:sel?1.2:null,dash:1,gap:0,ms:0});
  }
  labels=keep;
  if(obs){home=home||{node:marker('')};home.lat=obs.lat;home.lng=obs.lon;home.alt=.01;home.node.className='sat home';home.node.lastChild.textContent='This server'}
  const here=obs?[home]:[];
  globe.htmlElementsData([...here,...keep.values()]).pathsData(paths);
  if(obs&&!globe.ringsData().length)globe.ringsData([{lat:obs.lat,lng:obs.lon}]);
  describe();
}
function describe(){
  const p=placed.find(p=>String(p.sat.id)===picked), up=p&&p.pos.el>0, r=p&&used.get(p.sat.id);
  $('satinfo').textContent=!p?'':[NAMES[p.sat.kind]||p.sat.kind,(p.guess?'about ':'')+num(Math.round(p.pos.km/10)*10)+' km high'+(p.pos.speed?', travelling at '+p.pos.speed.toFixed(1)+' km/s':''),
    p.pos.el==null?'':up?Math.round(p.pos.el)+'° above the horizon to the '+compass(p.pos.az):'below the horizon',
    r?(r.used?'in use':'received but not in use')+(r.snr?', signal '+r.snr+' dB-Hz':''):''].filter(Boolean).join(' · ');
  const iss=placed.find(p=>p.sat.kind==='ISS'),obs=state.gps.pos,now=Date.now(); let text='';
  if(iss&&obs){
    if(now>passFor){pass=Orbits.nextPass(iss.sat,new Date(),obs);passFor=pass?(pass.end||pass.start).getTime():now+36e5}
    if(pass)text=iss.pos.el>=10?'The ISS is above this server now, '+Math.round(iss.pos.el)+'° up to the '+compass(iss.pos.az)+'.'
      :'The ISS next passes over this server '+(pass.start.toDateString()===new Date().toDateString()?'today':'tomorrow')+' at '+clockTime(pass.start)+', reaching '+Math.round(pass.el)+'° above the horizon to the '+compass(pass.az)+'.';
    else text='The ISS does not pass high enough to see from here in the next 24 hours.'}
  $('isspass').textContent=text;
}
async function loadOrbits(){
  try{const data=await get('api/orbits.json');orbits=Orbits.parse(data);if(!orbits.length)throw 0;
    const when=Math.min(...Object.values(data).map(g=>g.fetched));
    $('orbitsrc').textContent='Orbit data from CelesTrak (celestrak.org), downloaded on '+new Date(when*1000).toLocaleDateString('en-GB',{day:'numeric',month:'long',year:'numeric'})+'.'}
  catch(e){orbits=[];$('orbitsrc').textContent='Orbit data is not available, so only satellites in view are shown, at estimated positions.'}
  const s=$('satpick'),keep=picked||'';s.replaceChildren(s.options[0]);
  for(const kind of Object.keys(COL)){const list=orbits.filter(o=>o.kind===kind).sort((a,b)=>a.name.localeCompare(b.name,'en-GB',{numeric:true}));if(!list.length)continue;
    const g=el('optgroup');g.label=kind;list.forEach(o=>{const x=el('option',o.name);x.value=o.id;g.append(x)});s.append(g)}
  s.value=keep;pass=null;passFor=0;updateGlobe.last=0;if(state)updateGlobe();
}

// ---- data loop ----
async function get(u){const r=await fetch(u,{cache:'no-store'});if(!r.ok)throw new Error(r.status);return r.json()}
async function tick(){try{state=await get('api/state.json');render();$('chip').title='';}catch(e){$('chip').className='chip bad';$('chip').textContent='Data unavailable'}}
async function tickHist(){const want=range;try{const d=await get('api/'+RANGES[want].file+'.json');if(want===range){hist=d;drawCharts()}}catch(e){}}
setInterval(()=>{$('clock').textContent=new Date().toISOString().replace('T',' ').slice(0,19)+' UTC'},500);
document.querySelectorAll('.ranges button').forEach(b=>b.addEventListener('click',()=>setRange(b.dataset.range)));
setInterval(arrangeLabels,400);tick();tickHist();loadOrbits();setInterval(loadOrbits,6*36e5);setInterval(tick,2000);setInterval(tickHist,10000);
addEventListener('resize',()=>{if(state){drawSky();drawSignals();drawCharts()}});
