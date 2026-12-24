'use strict';
// Line charts, shared by the dashboard and the admin page.
const RANGES={recent:{file:'history',span:3*3600,step:10,label:'last 3 hours'},day:{file:'history-day',span:86400,step:120,label:'last 24 hours'},
  week:{file:'history-week',span:7*86400,step:900,label:'last 7 days'}};
function setupCanvas(cv){const r=cv.getBoundingClientRect(),d=window.devicePixelRatio||1;cv.width=Math.max(10,r.width*d);cv.height=Math.max(10,r.height*d);const x=cv.getContext('2d');x.setTransform(d,0,0,d,0,0);return [x,r.width,r.height]}
// Time runs over the whole chosen range, so missing history shows as empty space.
// range: a key of RANGES. floor: never draw below this. include: values that the scale always covers.
// trim: when a spike would flatten the rest, fit the scale without this share of values at each end.
function lineChart(cv,series,fmt,range,{floor,include=[],trim=0}={}){
  const [x,w,h]=setupCanvas(cv); x.clearRect(0,0,w,h); const pad={l:56,r:8,t:8,b:20};
  const vals=series.flatMap(s=>s.d.flatMap(p=>p.slice(1).filter(v=>v!=null)));
  if(!vals.length){x.fillStyle='#8b97b8';x.fillText('Collecting data…',pad.l,h/2);return}
  const R=RANGES[range], t1=Math.max(...series.flatMap(s=>s.d.map(p=>p[0]))), t0=t1-R.span;
  const sv=[...vals].sort((a,b)=>a-b),q=n=>sv[Math.round(n*(sv.length-1))];
  let lo=q(0),hi=q(1);
  if(hi-lo>5*(q(1-trim)-q(trim))){lo=q(trim);hi=q(1-trim)} // ordinary peaks stay on the chart if(hi-lo<1e-12){hi+=1;lo-=1} const m=(hi-lo)*.1;lo-=m;hi+=m; if(floor!=null)lo=Math.max(lo,floor);
  if(include.length){lo=Math.min(lo,...include);hi=Math.max(hi,...include)}
  const X=t=>pad.l+(t-t0)/(t1-t0)*(w-pad.l-pad.r), Y=v=>h-pad.b-(v-lo)/(hi-lo)*(h-pad.t-pad.b);
  x.strokeStyle='#25304f';x.fillStyle='#8b97b8';x.font='11px system-ui';x.textAlign='right';
  for(let i=0;i<=4;i++){const v=lo+(hi-lo)*i/4,y=Y(v);x.beginPath();x.moveTo(pad.l,y);x.lineTo(w-pad.r,y);x.stroke();x.fillText(fmt(v),pad.l-6,y+4)}
  const when=d=>range==='week'?d.toLocaleDateString('en-GB',{weekday:'short',day:'numeric'}):d.toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit'});
  [0,.5,1].forEach(f=>{x.textAlign=f===0?'left':f===1?'right':'center';x.fillText(when(new Date((t0+R.span*f)*1000)),X(t0+R.span*f),h-5)});
  x.save();x.beginPath();x.rect(pad.l,pad.t,w-pad.l-pad.r,h-pad.t-pad.b);x.clip(); // values beyond the scale run off the chart
  series.forEach(s=>{
    // split into unbroken runs: a gap in the history must not be drawn as a straight line
    const runs=[];let last=null;
    s.d.forEach(p=>{if(p[0]<t0)return;if(p[1]==null){last=null;return}
      if(last==null||p[0]-last>R.step*2.5)runs.push([]);runs[runs.length-1].push(p);last=p[0]});
    runs.forEach(run=>{
      if(run[0].length>2){x.fillStyle=s.c;x.globalAlpha=.22;x.beginPath();run.forEach(p=>x.lineTo(X(p[0]),Y(p[3])));[...run].reverse().forEach(p=>x.lineTo(X(p[0]),Y(p[2])));x.fill();x.globalAlpha=1}
      x.strokeStyle=s.c;x.lineWidth=1.5;x.beginPath();run.forEach(p=>x.lineTo(X(p[0]),Y(p[1])));
      if(run.length===1)x.lineTo(X(run[0][0])+1.5,Y(run[0][1]));x.stroke()});
  });
  x.restore();
}
