#!/usr/bin/env node
// Takes every screenshot in docs/images/ from the demo server, so that none of them shows a real server.
// Usage: NODE_PATH=<folder with playwright> node scripts/capture_screenshots.cjs [output folder]
// Set CHROMIUM_PATH to use an installed browser.
'use strict';
const {spawn} = require('node:child_process'), path = require('node:path');
const {chromium} = require('playwright');

const NOW = '2030-01-09T14:30:00Z', PORT = 8791, HOST = 'ntp.example.com';
const out = path.resolve(process.argv[2] || path.join(__dirname, '../docs/images')), base = `http://${HOST}:${PORT}`;
// name, page, size, what to do first
const ADMIN = [
  ['admin-overview', 'overview', [1200, 900]], ['admin-sources', 'sources', [1200, 900]], ['admin-clock', 'clock', [1200, 900]], ['admin-alerts', 'alerts', [1200, 900]],
  ['admin-certificate', 'cert', [1200, 900]], ['admin-audit', 'audit', [1200, 900]], ['admin-account', 'account', [1200, 900]],
  ['admin-updates', 'updates', [1200, 900], async p => {await p.click('#up_check'); await p.waitForSelector('#job_result.good')}],
  ['admin-mobile', 'overview', [390, 844], null, false],
  ['admin-reboot', 'overview', [1200, 900], async p => {await p.click('#reboot'); await p.waitForSelector('#dlg[open]')}, false],
];

async function main(){
  const server = spawn(process.execPath, [path.join(__dirname, 'demo_server.cjs'), '--port', PORT, '--now', NOW], {stdio: ['ignore', 'pipe', 'inherit']});
  let browser;
  try{
    await new Promise((done, fail) => {server.stdout.once('data', done); server.once('exit', () => fail(new Error('the demo server did not start')))});
    browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH, args: ['--lang=en-GB', `--host-resolver-rules=MAP ${HOST} 127.0.0.1`, '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist']});
    const context = await browser.newContext({locale: 'en-GB', timezoneId: 'UTC'}), errors = [];
    const open = async (url, [width, height]) => {
      const page = await context.newPage(); page.on('pageerror', e => errors.push(`${url}: ${e.message}`));
      await page.setViewportSize({width, height}); await page.clock.install({time: new Date(NOW)}); // it keeps running, because the globe measures elapsed time
      await page.goto(base+url); return page};
    const shot = async (page, name, fullPage = true) => {await page.screenshot({path: path.join(out, name+'.png'), fullPage}); console.log(name); await page.close()};

    for(const [name, size] of [['dashboard-full', [1440, 900]], ['dashboard-mobile', [500, 900]]]){
      const page = await open('/', size);
      await page.waitForFunction(() => document.querySelectorAll('.sat.strong').length > 5 && document.querySelectorAll('#t_cl tr').length > 5, null, {timeout: 60000});
      await page.uncheck('#rot'); await page.waitForTimeout(4000);
      await shot(page, name);
    }
    let page = await open('/admin/', [1200, 760]);
    await page.waitForSelector('#login:not([hidden])'); await page.waitForTimeout(500);
    await shot(page, 'admin-login');
    page = await open('/admin/', [1200, 760]);
    await page.fill('[name=user]', 'operator'); await page.fill('#login [name=password]', 'demo'); await page.click('#login button'); await page.waitForSelector('#nav:not([hidden])'); await page.close();
    for(const [name, id, size, first, fullPage] of ADMIN){
      page = await open('/admin/#'+id, size);
      await page.waitForSelector(`#${id}:not([hidden])`); await page.waitForTimeout(800);
      if(first)await first(page);
      await shot(page, name, fullPage);
    }
    if(errors.length)throw new Error(errors.join('\n'));
  }finally{if(browser)await browser.close(); server.kill()}
}
main().catch(e => {console.error(e); process.exit(1)});
