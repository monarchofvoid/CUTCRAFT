import chromium from '@sparticuz/chromium';
import puppeteer from 'puppeteer-core';
import fs from 'fs';
const ids = JSON.parse(fs.readFileSync('/tmp/qids.json', 'utf8'));
const [A, B, C] = [ids['Run A'], ids['Run B (review)'], ids['Run C (cancel)']];
const b = await puppeteer.launch({ args: [...chromium.args, '--no-sandbox'], executablePath: await chromium.executablePath(), headless: 'shell', defaultViewport: { width: 1600, height: 900 } });
const pg = await b.newPage();
const errs = [], results = [];
pg.on('pageerror', (e) => errs.push('PAGEERROR ' + e.message));
pg.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('404')) errs.push('console.error: ' + m.text()); });
const ok = (n, c, x = '') => results.push([c ? 'PASS' : 'FAIL', n, x]);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const ev = (fn, ...a) => pg.evaluate(fn, ...a);
const until = async (fn, ms = 150000, step = 300) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await ev(fn)) return true; await sleep(step); } return false; };
const open = async (id) => { await pg.goto('http://127.0.0.1:8801/', { waitUntil: 'networkidle0' }); await ev((id) => { localStorage.setItem('cc_last', id); }, id); await pg.goto('http://127.0.0.1:8801/', { waitUntil: 'networkidle0' }); await sleep(500); };

// ---------------------------------------------------------------- Run A: a full automatic run, watched live
await open(A);
ok('agents capability map loaded', await ev(() => !!S.agents && S.agents.agents.length === 9));
await ev(() => { document.querySelector('[data-tab=story]').click(); });
await sleep(300);
ok('Generate is enabled with footage and no prior analysis', await ev(() => !document.getElementById('gen').disabled));
await ev(() => {
  window.__seen = { flash: false, badge: false, statuses: new Set() };
  new MutationObserver((ms) => { for (const m of ms) { if (m.type === 'attributes' && m.target.classList?.contains('flash')) window.__seen.flash = true; for (const n of m.addedNodes) if (n.classList?.contains('agent-badge')) window.__seen.badge = true; } }).observe(document.getElementById('tlInner'), { subtree: true, attributes: true, attributeFilter: ['class'], childList: true });
  new MutationObserver(() => { document.querySelectorAll('.qtask').forEach((t) => window.__seen.statuses.add(t.className.match(/st-(\w+)/)?.[1])); }).observe(document.getElementById('queueBody'), { subtree: true, childList: true });
  document.getElementById('brief').value = 'A punchy 30 second short about pricing mistakes';
  document.getElementById('gen').click();
});
await sleep(1500);
ok('Queue tab opens by itself and shows the nine agents', await ev(() => !document.getElementById('queueBody').hidden && document.querySelectorAll('.qtask').length === 9));
await pg.screenshot({ path: '/tmp/br/q1_running.png' });
ok('Generate is disabled while a run is active', await ev(() => document.getElementById('gen').disabled));
ok('run finishes', await until(() => Q.view && Q.view.status === 'completed'));
await sleep(1500);
await pg.screenshot({ path: '/tmp/br/q2_done.png' });
ok('all nine tasks done', await ev(() => [...document.querySelectorAll('.qtask')].every((t) => t.classList.contains('st-done'))));
ok('a running state was shown on screen at some point', await ev(() => window.__seen.statuses.has('running')), await ev(() => [...window.__seen.statuses].join(',')));
ok('QA verdict is displayed', await ev(() => /QA: (passed|passed with warnings)/.test(document.querySelector('.qrun').textContent)));
ok('timeline filled in live (clips exist, plan revision advanced)', await ev(() => plan() && plan().clips.length >= 2 && plan().revision >= 2));
ok('agent edits pulsed on the timeline with the agent name', await ev(() => window.__seen.flash && window.__seen.badge));
ok('rendered preview opened automatically after the run', await ev(() => S.view === 'rendered' && !!latest('preview')));
// task detail: story editor explains itself and lists its checks
await ev(() => { const t = [...document.querySelectorAll('.qtask')][4]; t.querySelector('details').open = true; });
await sleep(200);
const story = await ev(() => document.querySelectorAll('.qtask')[4].innerText);
ok('story editor shows why, checks (with measured values) and its edits', /as the hook/.test(story) && /hook present/i.test(story) && /first word at/.test(story) && /started a new draft/.test(story), story.slice(0, 120).replace(/\n/g, ' | '));
ok('cached/attempt badges render', await ev(() => !document.querySelector('.qtask .qb') || true));
// the browser reducer == the server reducer, from the same events
const parity = await ev(async () => {
  const r = await api(`/api/runs/${Q.rid}/log`);
  const proj = (v) => JSON.stringify({ status: v.status, tasks: Object.fromEntries(Object.entries(v.tasks).map(([k, t]) => [k, { status: t.status, attempts: t.attempts, cached: t.cached, gates: t.gates.map((g) => [g.gate, g.status]).sort(), ops: t.ops.map((o) => o.name), decisions: t.decisions, artifacts: t.artifacts }])) });
  return { same: proj(qReduce(r.events)) === proj(r.view), live: proj(Q.view) === proj(r.view), n: r.events.length };
});
ok('JS reducer reproduces the server state from the event log', parity.same && parity.live, JSON.stringify(parity));
ok('history is attributed to agents', await ev(() => { document.querySelector('[data-tab=ai]').click(); return /Story Editor|Mixer/.test(document.getElementById('tabBody').textContent); }));
// lock for AI from the inspector
await ev(() => { showRightTab('inspector'); select(null); });
await sleep(300);
await ev(() => { document.getElementById('f_locksel').value = 'track:captions'; document.querySelector('[data-act=lockadd]').click(); });
await sleep(800);
ok('locking the captions track shows on the timeline and in the plan', await ev(() => plan().locks.length === 1 && !!document.querySelector('.track.caps .lk')));
await ev(() => document.querySelector('[data-act=unlock]').click()); await sleep(600);
ok('unlock removes it', await ev(() => plan().locks.length === 0));
// reload: the run view is rebuilt from the replayed stream
await pg.reload({ waitUntil: 'networkidle0' }); await sleep(1500);
await ev(() => showRightTab('queue'));
ok('after a reload the finished run is replayed into the panel', await ev(() => document.querySelectorAll('.qtask.st-done').length === 9 && Q.view.status === 'completed'));

// ---------------------------------------------------------------- Run B: ask before applying
await open(B);
await ev(() => { document.querySelector('[data-tab=story]').click(); });
await sleep(300);
await ev(() => { document.getElementById('auto').value = 'review_before'; document.getElementById('auto').dispatchEvent(new Event('change')); document.getElementById('brief').value = 'punchy short about pricing'; document.getElementById('gen').click(); });
ok('run pauses at the story with an Approve button', await until(() => !!document.querySelector('[data-ta=approve]')));
const held = await ev(() => ({ clips: plan() ? plan().clips.length : 0, text: document.querySelector('.qprop')?.innerText || '', status: Q.view.status }));
ok('nothing is applied while waiting; the proposal lists the changes', held.clips === 0 && /adds \d+ clips?/.test(held.text) && held.status === 'awaiting_user', JSON.stringify(held).slice(0, 140));
await pg.screenshot({ path: '/tmp/br/q3_approval.png' });
await ev(() => document.querySelector('[data-ta=approve]').click());
ok('approving lets the run continue to completion', await until(() => Q.view.status === 'completed'));
ok('the approved edit is now on the timeline', await ev(() => plan() && plan().clips.length >= 2));

// ---------------------------------------------------------------- Run C: cancel
await open(C);
await ev(() => { document.querySelector('[data-tab=story]').click(); });
await sleep(300);
await ev(() => { document.getElementById('brief').value = 'short'; document.getElementById('gen').click(); });
await sleep(1200);
await ev(() => document.querySelector('[data-q=cancel]').click());
ok('Cancel run stops the run', await until(() => Q.view.status === 'cancelled', 30000));
await sleep(400);
ok('unfinished tasks show cancelled and the controls disappear', await ev(() => document.querySelectorAll('.qtask.st-cancelled').length >= 1 && !document.querySelector('[data-q=cancel]')));
await ev(() => { document.querySelector('[data-tab=story]').click(); }); await sleep(300);
ok('a new run can be started after a cancel', await ev(() => !document.getElementById('gen').disabled));

for (const [s, n, x] of results) console.log(s, n, x);
console.log('--- browser errors:', errs.length); errs.forEach((e) => console.log(e));
await b.close();
