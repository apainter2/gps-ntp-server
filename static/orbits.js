'use strict';
// Satellite positions from CelesTrak orbits (api/orbits.json), using the SGP4 model in satellite.js.
// No page code here, so that tests can run it in Node.
const Orbits = (() => {
  const lib = typeof satellite !== 'undefined' ? satellite : require('./vendor/satellite.min.js');
  const RAD = Math.PI/180, MAX_AGE_DAYS = 30, MATCH_DEG = 6;

  function shortName(kind, name){
    const m = kind==='GPS' ? /PRN (\d+)/.exec(name)  : kind==='SBAS'||kind==='QZSS' ? /PRN (\d+)/.exec(name) : kind==='BeiDou' ? /\((C\d+)\)/.exec(name) : kind==='GLONASS' ? /\((\d+)/.exec(name) : null;
    if(kind==='ISS')return 'ISS';
    if(!m)return name.split(' ')[0];
    return kind==='GPS' ? 'G'+m[1].padStart(2,'0') : kind==='GLONASS' ? 'R'+m[1]  : kind==='SBAS' ? 'S'+m[1] : kind==='QZSS' ? 'J'+(m[1]-192) : m[1];
  }
  function parse(data, now = Date.now()){
    const out=[], seen=new Set();
    for(const [listed,group] of Object.entries(data))for(const row of group.sats){
      const kind=/^QZS/.test(row.OBJECT_NAME)?'QZSS':listed; // CelesTrak lists these under SBAS
      const age=(now-Date.parse(row.EPOCH+(/Z$/.test(row.EPOCH)?'':'Z')))/864e5;
      if(!(Math.abs(age)<MAX_AGE_DAYS)||seen.has(row.NORAD_CAT_ID))continue;
      let rec; try{rec=lib.json2satrec(row)}catch(e){continue}
      if(rec.error)continue;
      seen.add(row.NORAD_CAT_ID); out.push({id:row.NORAD_CAT_ID,kind,name:row.OBJECT_NAME,short:shortName(kind,row.OBJECT_NAME),rec});
    }
    return out;
  }
  // Position over the ground, and direction from the observer {lat, lon (degrees), alt (metres)} if given
  function locate(sat, date, obs){
    const pv=lib.propagate(sat.rec,date); if(!pv||!pv.position)return null;
    const g=lib.gstime(date), geo=lib.eciToGeodetic(pv.position,g), v=pv.velocity;
    const p={lat:geo.latitude/RAD,lng:lib.degreesLong(geo.longitude),km:geo.height,speed:Math.hypot(v.x,v.y,v.z)};
    if(obs){const l=lib.ecfToLookAngles({latitude:obs.lat*RAD,longitude:obs.lon*RAD,height:(obs.alt||0)/1000},lib.eciToEcf(pv.position,g));p.az=(l.azimuth/RAD+360)%360;p.el=l.elevation/RAD}
    return p;
  }
  function apart(a,b){return Math.acos(Math.min(1,Math.max(-1,Math.sin(a.el*RAD)*Math.sin(b.el*RAD)+Math.cos(a.el*RAD)*Math.cos(b.el*RAD)*Math.cos((a.az-b.az)*RAD))))/RAD}
  // GPS and SBAS are paired by number (the receiver calls SBAS 120 "33"). Orbit data has no usable number for the
  // others, so each is paired with the orbit nearest the direction the receiver reports.
  const NUMBERED={GPS:'G',SBAS:'S'};
  // placed: [{sat, pos}]. Returns Map from orbit id to receiver entry.
  function match(received, placed){
    const pairs=[];
    received.forEach(r=>{if(r.az==null||r.el==null)return;placed.forEach(p=>{if(p.sat.kind!==r.gnss||p.pos.el<-5)return;
      if(NUMBERED[r.gnss]&&p.sat.short!==shortName(r.gnss,'PRN '+(r.gnss==='SBAS'&&r.prn<100?r.prn+87:r.prn)))return;
      const d=apart(r,p.pos);if(d<MATCH_DEG)pairs.push([d,r,p.sat.id])})});
    const out=new Map(), used=new Set();
    pairs.sort((a,b)=>a[0]-b[0]).forEach(([d,r,id])=>{if(!used.has(r)&&!out.has(id)){used.add(r);out.set(id,r)}});
    return out;
  }
  function path(sat, date, minutes, steps, alt){ // [lat, lng, alt] points centred on date
    const out=[];for(let i=0;i<=steps;i++){const p=locate(sat,new Date(date.getTime()+(i/steps-.5)*minutes*6e4));if(p)out.push([p.lat,p.lng,alt])}return out}
  function period(sat){return 2*Math.PI/sat.rec.no} // minutes
  function nextPass(sat, date, obs, minEl = 10, hours = 24){ // next time above minEl degrees
    let start=null,best=null;
    for(let s=0;s<hours*3600;s+=20){const t=new Date(date.getTime()+s*1000),p=locate(sat,t,obs);if(!p)return null;
      if(p.el>=minEl){start=start||t;if(!best||p.el>best.el)best={el:p.el,az:p.az,at:t}}else if(start)return {start,end:t,...best}}
    return start?{start,end:null,...best}:null;
  }
  return {parse,locate,match,path,period,nextPass,shortName,apart};
})();
if(typeof module!=='undefined')module.exports=Orbits;
