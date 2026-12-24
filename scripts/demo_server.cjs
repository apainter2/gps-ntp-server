#!/usr/bin/env node
// Serves both pages with invented data, for development and for the screenshots in docs/images/.
// Nothing here comes from a real server, network or place, and nothing can be changed.
// Usage: node scripts/demo_server.cjs [--port 8791] [--now 2030-01-09T14:30:00Z]
'use strict';
const http = require('node:http'), fs = require('node:fs'), path = require('node:path'), crypto = require('node:crypto');
const Orbits = require('../static/orbits.js'), satellite = require('../static/vendor/satellite.min.js');

const ROOT = path.join(__dirname, '..');
const option = (name, value) => {const i = process.argv.indexOf('--'+name); return i < 0 ? value : process.argv[i+1]};
const PORT = +option('port', 8791), FIXED = option('now', null);
const now = () => FIXED ? Date.parse(FIXED) : Date.now();
if(Number.isNaN(now()))throw new Error('--now must be a date');

const DAY = 86400, NAME = 'ntp.example.com', ADDRESS = '10.0.0.11';
const PLACE = {lat: 51.48, lon: 0, alt: 45}; // the Royal Observatory at Greenwich

// The same numbers on every run
let seed = 7;
const random = () => {seed = (seed*1103515245+12345)%2147483648; return seed/2147483648};
const noise = size => (random()+random()+random()-1.5)*size/1.5;
const round = (n, d) => Math.round(n*10**d)/10**d;

// ---- orbits: evenly spaced, invented constellations ----
const START = now();
function orbits(){
  const epoch = new Date(START).toISOString().replace('Z', ''), sidereal = satellite.gstime(new Date(START))*180/Math.PI;
  let id = 90000;
  const row = (name, motion, inclination, node, anomaly) => ({OBJECT_NAME: name, OBJECT_ID: '2030-001A', EPOCH: epoch, MEAN_MOTION: motion,
    ECCENTRICITY: .0005, INCLINATION: inclination, RA_OF_ASC_NODE: (node+720)%360, ARG_OF_PERICENTER: 0, MEAN_ANOMALY: (anomaly+720)%360, EPHEMERIS_TYPE: 0,
    CLASSIFICATION_TYPE: 'U', NORAD_CAT_ID: ++id, ELEMENT_SET_NO: 999, REV_AT_EPOCH: 1, BSTAR: 0, MEAN_MOTION_DOT: 0, MEAN_MOTION_DDOT: 0});
  const shell = (planes, each, motion, inclination, shift, name) => Array.from({length: planes*each}, (_, i) => {
    const plane = Math.floor(i/each); return row(name(i+1), motion, inclination, plane*360/planes+shift, (i%each)*360/each+plane*37)});
  const two = n => String(n).padStart(2, '0'), group = sats => ({fetched: Math.round(START/1000)-9*3600, sats});
  return {
    GPS: group(shell(6, 5, 2.0056, 55, 10, n => `GPS DEMO-${n} (PRN ${two(n)})`)),
    GLONASS: group(shell(3, 8, 2.1310, 64.8, 40, n => `GLONASS DEMO (${700+n})`)),
    Galileo: group(shell(3, 8, 1.7047, 56, 70, n => `GSAT-DEMO-${two(n)} (GALILEO)`)),
    BeiDou: group(shell(3, 8, 1.8623, 55, 25, n => `BEIDOU DEMO-${n} (C${two(n+18)})`)),
    SBAS: group([[123, 31.5], [136, 5]].map(([prn, east]) => row(`SBAS DEMO (PRN ${prn})`, 1.0027, .05, sidereal+east, 0))),
    ISS: group([row('ISS (ZARYA)', 15.5, 51.64, 200, 310)]),
  };
}
const ORBITS = orbits(), PLACED = Orbits.parse(ORBITS, START);

function satellites(){
  seed = 21;
  const out = [], prn = {GLONASS: 64};
  for(const sat of PLACED){
    if(!['GPS', 'GLONASS', 'SBAS'].includes(sat.kind))continue; // what the receiver supports
    const number = sat.kind === 'GPS' ? +sat.short.slice(1) : sat.kind === 'SBAS' ? sat.short.slice(1)-87 : ++prn.GLONASS;
    const p = Orbits.locate(sat, new Date(now()), PLACE), snr = Math.round(15+p.el*.32+random()*10);
    if(p.el < 3)continue;
    const used = sat.kind !== 'SBAS' && p.el > 10 && snr > 19;
    out.push({prn: number, gnss: sat.kind, az: Math.round(p.az), el: Math.round(p.el), snr: p.el < 7 ? 0 : snr, used});
  }
  return out;
}

// ---- dashboard data ----
const SOURCES = [['time.cloudflare.com', 'server', 3], ['ntp1.npl.co.uk', 'server', 1], ['ntp1.ja.net', 'server', 1], ['ntp0.cam.ac.uk', 'server', 2], ['0.uk.pool.ntp.org', 'pool', 2]];
const CLIENTS = [['10.0.0.20', 'desktop.example.com'], ['10.0.0.21', 'laptop.example.com'], ['10.0.0.5', 'nas.example.com'], ['10.0.0.31', null], ['10.0.20.14', 'thermostat.example.com'],
  ['10.0.0.8', 'printer.example.com'], ['10.0.30.12', 'camera-1.example.com'], ['10.0.30.13', 'camera-2.example.com'], ['10.0.0.40', null]];

function state(){
  const sats = satellites(), t = now()/1000;
  seed = 5;
  const source = (mode, name, address, stratum, extra) => ({mode, state: '-', name, address, stratum, poll: 10, reach: 255, last_rx: Math.round(60+random()*900), adj_offset: noise(9e-4), meas_offset: 0, error: .003+random()*.006, std_dev: 5e-5+random()*3e-4, ...extra});
  const clients = CLIENTS.map(([addr, name], i) => ({addr, name, ntp: 1840-i*173, ntp_drop: 0, interval: i%3+6, last: 4+i*19}));
  return {
    now: t, problems: [], clear: [],
    chrony: {
      tracking: {refid: '50505300', ref_name: 'PPS', stratum: 1, ref_time: t-9, system_offset: 8.4e-8, last_offset: -1.12e-7, rms_offset: 3.31e-7, freq_ppm: -4.217, resid_freq_ppm: 0, skew_ppm: .041, root_delay: 1e-9, root_dispersion: 1.63e-5, update_interval: 16, leap: 'Normal'},
      sources: [source('#', 'PPS', 'PPS', 0, {state: '*', last_rx: 9, adj_offset: 6.2e-8, error: 2.4e-7, std_dev: 3.12e-7}), source('#', 'GPS', 'GPS', 0, {last_rx: 11, adj_offset: 4.21e-4, error: .2, std_dev: .0029}),
        ...SOURCES.flatMap(([name, type, stratum]) => type === 'pool' ? [[name, stratum], [name, stratum]] : [[name, stratum]]).map(([name, stratum], i) => source('^', name, '198.51.100.'+(21+i*17), stratum))],
      server: {ntp_rx: 11327, ntp_drop: 0, cmd_rx: 0, log_drop: 0},
      clients: {total: clients.length+1, active_1h: clients.length, list: clients},
    },
    gps: {connected: true, age: .4, mode: 3, time: new Date(now()).toISOString(), pos: PLACE, hdop: .82, pdop: 1.34, vdop: 1.06, sats_seen: sats.length, sats_used: sats.filter(s => s.used).length, sats, antenna: {status: 'ok', power: true}},
    pps: {present: true, sequence: 412907, age: .3, edge_offset: 0},
    system: {hostname: 'ntp', os: 'Debian GNU/Linux 13 (trixie)', kernel: '6.12.0-demo', arch: 'aarch64', model: 'Raspberry Pi 3 Model B Plus Rev 1.3', uptime: 4*DAY+18*3600+1500, load: [.31, .24, .18], temp_c: 51.5,
      mem_total_mb: 954, mem_avail_mb: 690, cpu_pct: 4, cpus: 4, low_voltage: false, disk_free: 26.4e9, disk_total: 31.2e9, disk_free_pct: 84.6, reboot_required: false, reboot_pkgs: [], updates: 0, security_updates: 0},
  };
}

function history(step, span){
  seed = 99;
  const out = [], end = Math.floor(now()/1000/step)*step, long = step > 10;
  let drift = 0;
  for(let t = end-span+step; t <= end; t += step){
    drift = drift*.97+noise(6e-8);
    const wave = Math.sin(t/DAY*2*Math.PI), off = drift+noise(1.6e-7)*(long ? .4 : 1), used = 14+3*Math.sin(t/7000)+noise(2), cpu = Math.max(1, 4+noise(3)+(random() > .985 ? 18 : 0));
    const p = {t, off, freq: -4.2+wave*.1, used: long ? used : Math.round(used), seen: Math.round(used+8+noise(1.5)), clients: 9, temp: round(51.5+wave*2.5+noise(.8), 1), cpu: round(cpu, 1), mem: round(27.5+noise(.7), 1)};
    if(long)Object.assign(p, {off_min: off-3e-7-random()*3e-7, off_max: off+3e-7+random()*3e-7, cpu_min: 1, cpu_max: cpu+8+random()*12});
    out.push(p);
  }
  return out;
}

// ---- admin data ----
const fingerprint = crypto.createHash('sha256').update('demo').digest('hex').toUpperCase().match(/../g).join(':');
const CONFIG = {
  sources: SOURCES.map(([address, type]) => ({type, address, enabled: true, nts: address === 'time.cloudflare.com', prefer: false, trust: false, noselect: false})),
  refclocks: {gps_offset: .15, pps_offset: 0}, allow: ['10.0.0.0/24', '10.0.20.0/24', '10.0.30.0/24'], version: 4, hand_edited: false, can_revert: true, last_restart: null, warnings: [],
  firewall: {lan: '10.0.0.0/24', ntp_only: ['10.0.20.0/24', '10.0.30.0/24']},
};
const ago = seconds => Math.floor(now()/1000)-seconds;
let checked = null;
const LOG = 'Hit:1 http://deb.debian.org/debian trixie InRelease\nHit:2 http://archive.raspberrypi.com/debian trixie InRelease\nReading package lists...\n';
const idle = {running: false, id: '', ok: null};
const AUDIT = [[600, 'operator', 'login', 'ok'], [4200, 'operator', 'config.set_allow', 'ok', {before: ['10.0.0.0/24', '10.0.20.0/24'], after: CONFIG.allow}], [4320, 'operator', 'login', 'ok', {remembered: true}],
  [90000, 'operator', 'logout', 'ok'], [90400, 'operator', 'updates.check', 'ok'], [90700, 'operator', 'login', 'ok'], [90730, 'operator', 'login', 'refused: The user name or password is wrong.'],
  [176000, 'operator', 'service.restart', 'ok', {service: 'gpsd'}], [176400, 'operator', 'alerts.confirm', 'ok', {alerts: 'Operator, from @example_ntp_bot'}], [176900, 'operator', 'cert.acme_issue', 'ok', {provider: 'cloudflare'}],
  [178000, 'operator', 'config.set_refclocks', 'ok', {before: {gps_offset: .14, pps_offset: 0}, after: CONFIG.refclocks}], [178300, 'unknown', 'login', 'refused: The user name or password is wrong.'], [178500, 'operator', 'login', 'ok']];
const providers = () => Object.fromEntries(Object.entries(JSON.parse(fs.readFileSync(path.join(ROOT, 'helper/ntpdash_helper/providers.json'), 'utf8'))).map(([k, {name, url, hint, fields}]) => [k, {name, url, hint, fields}]));
const OPS = {
  'config.get': () => CONFIG,
  'service.status': () => ({services: ['chrony', 'gpsd', 'nginx', 'ntpdash-collector'].map((name, i) => ({name, active: true, since: ago(4*DAY+18*3600-i*4)}))}),
  'updates.list': () => ({checked: checked || ago(2700), packages: [], reboot: false, reboot_reasons: [], services: [], reboot_at: null, jobs: {update: idle, upgrade: idle}}),
  'updates.check': () => {checked = ago(-1); return {}},
  'job.log': ({offset}) => ({running: false, id: 'demo', ok: true, text: LOG.slice(offset), offset: LOG.length, size: LOG.length}),
  'cert.get': () => ({subject: 'CN='+NAME, issuer: 'CN=Example CA,O=Example', self_signed: false, from: ago(12*DAY), until: ago(-78*DAY), fingerprint, names: [NAME], pem: '', chain: 2, missing: [ADDRESS], wanted: [NAME, ADDRESS], csr: null,
    acme: {on: false, running: false, names: [NAME], provider: null, renews: null, last: null}}),
  'cert.providers': () => ({providers: providers()}),
  'alerts.get': () => ({telegram: {connected: true, bot: 'example_ntp_bot', to: 'Operator', last: {time: ago(3*DAY)}, pending: null}, email: {connected: false, last: null, settings: null}}),
  'audit.list': ({offset = 0, count = 50}) => ({entries: AUDIT.slice(offset, offset+count).map(([s, user, op, result, detail]) => ({time: new Date(ago(s)*1000).toISOString().slice(0, 19)+'Z', user, addr: '10.0.0.20', op, result, ...(detail ? {detail} : {})})),
    total: AUDIT.length, size: 6100, disk_free: 26.4e9, disk_total: 31.2e9}),
};

// ---- server ----
const TYPES = {'.html': 'text/html; charset=utf-8', '.css': 'text/css', '.js': 'text/javascript', '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg'};
const DATA = {'/api/state.json': state, '/api/orbits.json': () => ORBITS, '/api/history.json': () => history(10, 3*3600), '/api/history-day.json': () => history(120, DAY), '/api/history-week.json': () => history(900, 7*DAY)};
const SESSION = {user: 'operator', csrf: 'demo'};

function api(req, url, body){ // [status, answer, cookie]
  const name = url.slice('/admin/api/'.length), signedIn = /(^|; )demo=1/.test(req.headers.cookie || '');
  if(name === 'login')return [200, SESSION, 'demo=1; Path=/; HttpOnly; SameSite=Strict'];
  if(name === 'logout')return [200, {}, 'demo=; Path=/; Max-Age=0'];
  if(!signedIn)return [401, {code: 'unauthenticated', message: 'Please log in.'}];
  if(name === 'session')return [200, SESSION];
  const op = Object.hasOwn(OPS, name.replace(/^op\//, '')) && OPS[name.replace(/^op\//, '')];
  return op ? [200, op(body.args || {})] : [400, {code: 'invalid', message: 'This is a demonstration, so nothing can be changed.'}];
}
function file(url){
  const [base, rest] = url.startsWith('/admin/') ? ['admin-static', url.slice(7)] : ['static', url.slice(1)], folder = path.join(ROOT, base), full = path.join(folder, rest || 'index.html');
  return full.startsWith(folder+path.sep) && fs.existsSync(full) && fs.statSync(full).isFile() ? full : null;
}
http.createServer((req, res) => {
  const send = (status, type, data, extra = {}) => {res.writeHead(status, {'Content-Type': type, 'Cache-Control': 'no-store', ...extra}); res.end(data)};
  const json = (status, data, cookie) => send(status, 'application/json', JSON.stringify(data), cookie ? {'Set-Cookie': cookie} : {});
  let text = '';
  req.on('data', d => {text += d; if(text.length > 65536)req.destroy()});
  req.on('end', () => {
    try{
      const url = decodeURIComponent(req.url.split('?')[0]);
      if(url === '/admin')return send(302, 'text/plain', '', {Location: '/admin/'});
      if(url.startsWith('/admin/api/'))return json(...api(req, url, text ? JSON.parse(text) : {}));
      if(Object.hasOwn(DATA, url))return json(200, DATA[url]());
      const found = file(url);
      found ? send(200, TYPES[path.extname(found)] || 'application/octet-stream', fs.readFileSync(found)) : send(404, 'text/plain', 'Not found');
    }catch(e){send(400, 'text/plain', 'Bad request')}
  });
}).listen(PORT, '127.0.0.1', () => console.log(`Demonstration with invented data: http://127.0.0.1:${PORT}/ and http://127.0.0.1:${PORT}/admin/ (any user name and password)`));
