import chromium from '@sparticuz/chromium';
import puppeteer from 'puppeteer-core';
import fs from 'fs';
const pid = fs.readFileSync('/tmp/pid.txt', 'utf8').trim();
const b = await puppeteer.launch({ args: [...chromium.args, '--no-sandbox'], executablePath: await chromium.executablePath(), headless: 'shell', defaultViewport: { width: 1500, height: 900 } });
const pg = await b.newPage();
const errs = [], results = [];
pg.on('pageerror', (e) => errs.push('PAGEERROR ' + e.message));
pg.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('404')) errs.push('console.error: ' + m.text()); });  // 404s are deliberate (probing deleted projects)
const ok = (n, c, x = '') => results.push([c ? 'PASS' : 'FAIL', n, x]);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const ev = (fn, ...a) => pg.evaluate(fn, ...a);
const cards = () => ev(() => [...document.querySelectorAll('.pcard')].map((c) => ({ id: c.dataset.id, name: c.querySelector('.pname').textContent, stat: c.querySelector('.pstat').textContent })));
const status = (id) => ev(async (id) => (await fetch('/api/projects/' + id)).status, id);
const act = async (id, a) => { await ev((id, a) => { const c = document.querySelector(`.pcard[data-id="${id}"]`); c.querySelector('details').open = true; c.querySelector(`[data-act="${a}"]`).click(); }, id, a); await sleep(500); };

// 1) first visit, nothing remembered -> home
await pg.goto('http://127.0.0.1:8801/', { waitUntil: 'networkidle0' });
await ev(() => localStorage.clear());
await pg.goto('http://127.0.0.1:8801/', { waitUntil: 'networkidle0' }); await sleep(500);
ok('home shows when no project is remembered', await ev(() => document.body.classList.contains('home-open') && !document.getElementById('home').hidden));
let cs = await cards();
ok('existing project listed with status + thumbnail', cs.length >= 1 && cs.some((c) => c.id === pid && c.stat === 'Draft ready') && await ev((id) => { const i = document.querySelector(`.pcard[data-id="${id}"] img`); return !!i && i.complete && i.naturalWidth > 0; }, pid), JSON.stringify(cs.map((c) => c.stat)));
await pg.screenshot({ path: '/tmp/br/p1_home.png' });

// 2) create a project through the dialog
await ev(() => document.getElementById('homeNew').click()); await sleep(300);
ok('new-project dialog opens with a default name', await ev(() => document.getElementById('dlg').open && document.getElementById('dlgIn').value === 'Untitled project'));
await pg.keyboard.type('Brand film'); await pg.keyboard.press('Enter'); await sleep(900);
ok('creating opens the project in the editor', await ev(() => !document.body.classList.contains('home-open') && document.getElementById('projName').textContent === 'Untitled projectBrand film' ? false : document.getElementById('projName').textContent.includes('Brand film')), await ev(() => document.getElementById('projName').textContent));
const newId = await ev(() => S.pid);
await pg.screenshot({ path: '/tmp/br/p2_new_editor.png' });

// 3) rename from the top bar
await ev(() => document.getElementById('projName').click()); await sleep(300);
await ev(() => { const i = document.getElementById('dlgIn'); i.value = 'Brand film v2'; });
await pg.keyboard.press('Enter'); await sleep(600);
ok('rename from the editor top bar', await ev(() => document.getElementById('projName').textContent === 'Brand film v2'));

// 4) back to home: both listed, search, sort
await ev(() => document.getElementById('homeBtn2').click()); await sleep(600);
cs = await cards();
ok('home lists both projects after rename', cs.length >= 2 && cs.some((c) => c.name === 'Brand film v2' && c.stat === 'Empty'));
await ev(() => { const i = document.getElementById('homeSearch'); i.value = 'zzzz'; i.dispatchEvent(new Event('input')); });
ok('search with no match shows an empty message', (await cards()).length === 0 && await ev(() => document.getElementById('homeGrid').textContent.includes('No project matches')));
await ev(() => { const i = document.getElementById('homeSearch'); i.value = 'brand'; i.dispatchEvent(new Event('input')); });
ok('search filters by name', (await cards()).length === 1);
await ev(() => { const i = document.getElementById('homeSearch'); i.value = ''; i.dispatchEvent(new Event('input')); });
await ev(() => { const s = document.getElementById('homeSort'); s.value = 'name'; s.dispatchEvent(new Event('change')); });
const names = (await cards()).map((c) => c.name);
ok('sort by name orders alphabetically', JSON.stringify(names) === JSON.stringify([...names].sort((a, b) => a.localeCompare(b))), names.join(' | '));

// 5) duplicate the prepared project
await act(pid, 'dup');
cs = await cards();
const copy = cs.find((c) => c.name.endsWith('(copy)'));
ok('duplicate creates an independent copy', !!copy && copy.stat === 'Draft ready');
await pg.screenshot({ path: '/tmp/br/p3_home_three.png' });

// 6) delete dialog: gating, usage table, then delete the copy
await act(copy.id, 'del');
ok('delete dialog shows what will be removed', await ev(() => document.getElementById('dlg').open && document.querySelector('table.usage .tot') && document.getElementById('dlg').textContent.includes('Total freed') && document.getElementById('dlg').textContent.includes('Original footage')));
await pg.screenshot({ path: '/tmp/br/p4_delete_dialog.png' });
ok('Delete is disabled until the name is typed', await ev(() => document.getElementById('dlgGo').disabled));
await pg.type('#dlgConfirm', 'wrong name');
ok('wrong name keeps it disabled', await ev(() => document.getElementById('dlgGo').disabled));
await ev(() => { document.getElementById('dlgConfirm').value = ''; });
await pg.type('#dlgConfirm', copy.name);
ok('exact name enables it', await ev(() => !document.getElementById('dlgGo').disabled));
await pg.click('#dlgGo'); await sleep(900);
ok('deleted project disappears from the list and the server', !(await cards()).some((c) => c.id === copy.id) && (await status(copy.id)) === 404);
ok('the original project is untouched by deleting its copy', (await status(pid)) === 200 && (await ev(async (id) => (await (await fetch(`/api/projects/${id}/plan`)).json()).plan.clips.length, pid)) >= 2);

// 7) cancel leaves everything in place
await act(pid, 'del'); await pg.keyboard.press('Escape'); await sleep(300);
ok('Esc cancels the delete dialog', !(await ev(() => document.getElementById('dlg').open)) && (await status(pid)) === 200);

// 8) backup + import round trip through the UI input
await ev(async (id) => { const blob = await (await fetch(`/api/projects/${id}/archive`)).blob(); const f = new File([blob], 'backup.cutcraft.zip', { type: 'application/zip' }); const dt = new DataTransfer(); dt.items.add(f); const inp = document.getElementById('homeFile'); inp.files = dt.files; inp.dispatchEvent(new Event('change')); }, pid);
await sleep(2500);
cs = await cards();
ok('importing a backup adds a project', cs.some((c) => c.name.endsWith('(imported)') && c.stat === 'Draft ready'), cs.map((c) => c.name).join(' | '));

// 9) delete the project that is currently open
await ev((id) => document.querySelector(`.pcard[data-id="${id}"] [data-act=open]`).click(), newId); await sleep(900);
ok('open a project from its card', (await ev(() => S.pid)) === newId && !(await ev(() => document.body.classList.contains('home-open'))));
await ev(() => document.getElementById('homeBtn2').click()); await sleep(500);
await act(newId, 'del'); await pg.type('#dlgConfirm', 'Brand film v2'); await pg.click('#dlgGo'); await sleep(900);
ok('deleting the open project clears the editor and the remembered project', (await ev(() => S.pid)) === null && (await ev(() => localStorage.getItem('cc_last'))) === null);

// 10) resume: reload goes straight to the last opened project
await ev((id) => document.querySelector(`.pcard[data-id="${id}"] [data-act=open]`).click(), pid); await sleep(900);
await pg.reload({ waitUntil: 'networkidle0' }); await sleep(900);
ok('reload resumes the last project without showing home', (await ev(() => S.pid)) === pid && !(await ev(() => document.body.classList.contains('home-open'))));
ok('top bar shows saved state', await ev(() => document.getElementById('saved').textContent.includes('saved')), await ev(() => document.getElementById('saved').textContent));
await pg.screenshot({ path: '/tmp/br/p5_resumed.png' });
await ev(() => { document.getElementById('homeBtn').click(); }); await sleep(400);
ok('keyboard shortcuts do not fire while the home screen is open', await ev(() => { const n = plan()?.clips.length; document.dispatchEvent(new KeyboardEvent('keydown', { key: 's' })); window.dispatchEvent(new KeyboardEvent('keydown', { key: 's', bubbles: true })); return plan()?.clips.length === n; }));

for (const [s, n, x] of results) console.log(s, n, x);
console.log('--- browser errors:', errs.length); errs.forEach((e) => console.log(e));
await b.close();
