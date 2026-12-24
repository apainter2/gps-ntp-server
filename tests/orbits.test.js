// Run: node --test tests/
const test=require('node:test'), assert=require('node:assert'), O=require('../static/orbits.js'), data=require('./orbits_sample.json');
const when=new Date(data.ISS.sats[0].EPOCH+'Z'), obs={lat:51.48,lon:0,alt:40}, sats=O.parse(data,when.getTime());
const at=k=>sats.filter(s=>s.kind===k);

test('heights and speeds are physically right',()=>{
  const iss=O.locate(at('ISS')[0],when), gps=O.locate(at('GPS')[0],when), sbas=O.locate(at('SBAS')[0],when);
  assert(iss.km>390&&iss.km<440,iss.km); assert(Math.abs(iss.speed-7.66)<.05); assert(Math.abs(iss.lat)<52);
  assert(gps.km>19500&&gps.km<21000); assert(Math.abs(sbas.km-35786)<120&&Math.abs(sbas.lat)<1);
  assert(Math.abs(O.period(at('GPS')[0])-718)<2);
});
test('names',()=>{
  assert.equal(O.shortName('GPS','GPS BIIF-3  (PRN 04)'),'G04'); assert.equal(O.shortName('BeiDou','BEIDOU-3 M1 (C19)'),'C19');
  assert.equal(O.shortName('SBAS','ASTRA 5B (EGNOS/PRN 123)'),'S123');
  assert.equal(O.shortName('QZSS','QZS-2 (QZSS/PRN 194)'),'J2'); assert.equal(O.shortName('Galileo','GSAT0101 (GALILEO-PFM)'),'GSAT0101');
});
test('old orbits are ignored',()=>assert.equal(O.parse(data,when.getTime()+40*864e5).length,0));
test('receiver entries pair with the right orbit',()=>{
  const placed=['GLONASS','GPS'].flatMap(k=>at(k)).map(sat=>({sat,pos:{...O.locate(sat,when,obs),el:40,az:sat===at('GLONASS')[0]?100:200}}));
  const g=at('GLONASS'), m=O.match([{gnss:'GLONASS',prn:70,az:101,el:40},{gnss:'GPS',prn:99,az:200,el:40},{gnss:'GLONASS',prn:71,az:0,el:5}],placed);
  assert.equal(m.size,1); assert.equal(m.get(g[0].id).prn,70);
});
test('next ISS pass',()=>{const p=O.nextPass(at('ISS')[0],when,obs,10,48); assert(p&&p.start>=when&&p.el>=10&&p.el<=90&&(p.end-p.start)<11*6e4)});
