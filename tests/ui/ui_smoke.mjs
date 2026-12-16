import chromium from '@sparticuz/chromium';
import puppeteer from 'puppeteer-core';
import fs from 'fs';

const pid = fs.readFileSync('/tmp/pid.txt', 'utf8').trim();
const b = await puppeteer.launch({ args: [...chromium.args, '--no-sandbox', '--autoplay-policy=no-user-gesture-required'], executablePath: await chromium.executablePath(), headless: 'shell', defaultViewport: { width: 1600, height: 900 } });
const pg = await b.newPage();
const errs = [];
pg.on('pageerror', (e) => errs.push('PAGEERROR ' + e.message));
pg.on('console', (m) => { if (m.type() === 'error') errs.push('console.error: ' + m.text()); });
const results = [];
const ok = (name, cond, extra = '') => { results.push([cond ? 'PASS' : 'FAIL', name, extra]); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const ev = (fn, ...a) => pg.evaluate(fn, ...a);
const settle = async () => { await ev(() => opChain); await sleep(350); };

await pg.goto('http://127.0.0.1:8801/', { waitUntil: 'networkidle0' });
await ev((id) => { try { localStorage.setItem('cc_last', id); } catch {} }, pid);
await pg.goto('http://127.0.0.1:8801/', { waitUntil: 'networkidle0' });
await sleep(600);
await pg.screenshot({ path: '/tmp/br/s1_load.png' });
ok('project auto-selected and plan loaded', await ev(() => !!S.pid && !!plan() && plan().clips.length >= 2), await ev(() => `${plan()?.clips.length} clips`));
ok('timeline renders all tracks', await ev(() => ['ruler', 'titles', 'video', 'dialog', 'caps', 'bed', 'sfx'].every((t) => document.querySelector(`.track.${t}`))));
ok('video clips drawn', await ev(() => document.querySelectorAll('.it.clip').length === plan().clips.length));
ok('sound + title + bed items drawn', await ev(() => document.querySelectorAll('.it.snd.sfx').length === 1 && document.querySelectorAll('.it.ov').length === 1 && document.querySelectorAll('.it.bed').length === 1));
await sleep(700);
ok('waveform canvases painted', await ev(() => [...document.querySelectorAll('#tlInner canvas')].some((c) => { const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; for (let i = 3; i < d.length; i += 4) if (d[i] > 0) return true; return false; })));

// --- select a clip by clicking it
const box = async (sel, i = 0) => ev((s, i) => { const r = document.querySelectorAll(s)[i].getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height }; }, sel, i);
let r0 = await box('.it.clip', 0);
await pg.mouse.click(r0.x + r0.w / 2, r0.y + r0.h / 2);
await sleep(300);
ok('click selects clip + inspector shows clip', await ev(() => S.sel?.type === 'clip' && document.querySelector('#inspBody h3')?.textContent.includes('Clip 1')));
ok('click moved playhead into the clip', await ev(() => Player.t > 0 && Player.t < layoutPlan(plan())[0].end));
await pg.screenshot({ path: '/tmp/br/s2_selected.png' });

// --- trim right edge by dragging -50px
const before = await ev(() => plan().clips[0].src_out_ms);
r0 = await box('.it.clip', 0);
await pg.mouse.move(r0.x + r0.w - 3, r0.y + r0.h / 2);
await pg.mouse.down();
await pg.mouse.move(r0.x + r0.w - 30, r0.y + r0.h / 2, { steps: 4 });
await pg.mouse.move(r0.x + r0.w - 53, r0.y + r0.h / 2, { steps: 4 });
await pg.screenshot({ path: '/tmp/br/s3_trimming.png' });
await pg.mouse.up();
await settle();
const after = await ev(() => plan().clips[0].src_out_ms);
ok('edge-drag trim changed src_out (server op)', after < before, `${before} -> ${after}`);

// --- reorder: drag clip 1 past clip 3
const ids0 = await ev(() => plan().clips.map((c) => c.id));
r0 = await box('.it.clip', 0);
const r2 = await box('.it.clip', ids0.length - 1);
await pg.mouse.move(r0.x + r0.w / 2, r0.y + r0.h / 2);
await pg.mouse.down();
await pg.mouse.move(r0.x + r0.w / 2 + 40, r0.y + r0.h / 2, { steps: 3 });
await pg.mouse.move(r2.x + r2.w - 10, r0.y + r0.h / 2, { steps: 8 });
await pg.screenshot({ path: '/tmp/br/s4_reorder.png' });
await pg.mouse.up();
await settle();
const ids1 = await ev(() => plan().clips.map((c) => c.id));
ok('drag reorder moved first clip to the end', ids1[ids1.length - 1] === ids0[0] && ids1[0] === ids0[1], ids1.map((x) => x.slice(-4)).join(','));

// --- undo restores order
await pg.keyboard.down('Control'); await pg.keyboard.press('z'); await pg.keyboard.up('Control');
await sleep(500);
ok('Ctrl+Z undoes the reorder', JSON.stringify(await ev(() => plan().clips.map((c) => c.id))) === JSON.stringify(await ev(() => plan().clips.map((c) => c.id))) && (await ev(() => plan().clips[0].id)) === ids0[0]);

// --- split at playhead with the S key
await ev(() => Player.seek(layoutPlan(plan())[0].start + 1500));
const n0 = await ev(() => plan().clips.length);
await pg.keyboard.press('s');
await settle();
ok('S splits the clip at the playhead', (await ev(() => plan().clips.length)) === n0 + 1);
await pg.keyboard.down('Control'); await pg.keyboard.press('z'); await pg.keyboard.up('Control');
await sleep(500);
ok('undo removes the split', (await ev(() => plan().clips.length)) === n0);

// --- drag & drop a built-in SFX onto the timeline
await ev(() => { document.querySelector('[data-tab=sounds]').click(); });
await sleep(300);
await pg.screenshot({ path: '/tmp/br/s5_sounds_tab.png' });
const nS = await ev(() => plan().sounds.length);
await ev(() => {
  const dt = new DataTransfer(); dt.setData('text/cc', JSON.stringify({ kind: 'sfx', name: 'pop' }));
  const r = document.querySelector('.track.sfx .lane').getBoundingClientRect();
  document.getElementById('tlInner').dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt, clientX: r.x + 300, clientY: r.y + 10 }));
});
await sleep(1200); await settle();
ok('dropping an SFX adds a sound item', (await ev(() => plan().sounds.length)) === nS + 1);

// --- select sound, edit volume in the inspector
const sb = await box('.it.snd.sfx', 0);
await pg.mouse.click(sb.x + sb.w / 2, sb.y + sb.h / 2);
await sleep(300);
ok('selecting a sound opens its inspector', await ev(() => document.querySelector('#inspBody h3')?.textContent.includes('Sound effect')));
await ev(() => { const el = document.querySelector('[data-k=gain]'); el.value = -12; el.dispatchEvent(new Event('change', { bubbles: true })); });
await settle();
ok('inspector slider changes the sound gain', await ev(() => plan().sounds.some((s) => s.gain_db === -12)));
await pg.screenshot({ path: '/tmp/br/s6_sound_inspector.png' });

// --- move a sound by dragging
const sid = await ev(() => plan().sounds.find((s) => s.gain_db === -12).id);
const sb2 = await ev((id) => { const r = document.querySelector(`.it.snd[data-id="${id}"]`).getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height }; }, sid);
const st0 = await ev(() => plan().sounds.find((s) => s.gain_db === -12).start_ms);
await pg.mouse.move(sb2.x + sb2.w / 2, sb2.y + sb2.h / 2);
await pg.mouse.down(); await pg.mouse.move(sb2.x + sb2.w / 2 + 60, sb2.y + sb2.h / 2, { steps: 5 }); await pg.mouse.up();
await settle();
ok('dragging a sound moves its start time', (await ev(() => plan().sounds.find((s) => s.gain_db === -12).start_ms)) !== st0);

// --- captions + project inspector, tabs
await ev(() => select({ type: 'captions', id: 'cap' }));
await sleep(300);
ok('captions inspector renders', await ev(() => document.querySelector('#inspBody h3')?.textContent.includes('Captions')));
await ev(() => { const el = document.querySelector('[data-k=preset]'); el.value = 'boxed'; el.dispatchEvent(new Event('change', { bubbles: true })); });
await settle();
ok('caption preset change applied', await ev(() => plan().captions.preset === 'boxed'));
for (const t of ['story', 'ai', 'media']) { await ev((t) => document.querySelector(`[data-tab=${t}]`).click(), t); await sleep(250); }
await ev(() => document.querySelector('[data-tab=story]').click()); await sleep(250);
await pg.screenshot({ path: '/tmp/br/s7_story.png' });

// --- zoom + fit
await ev(() => fitZoom()); await sleep(300);
ok('fit zoom changes pps', await ev(() => S.pps > 0));
await pg.screenshot({ path: '/tmp/br/s8_fit.png' });

// --- live playback: time advances, music plays, playback crosses a cut
await ev(() => { select(null); S.view = 'live'; Player.seek(0); });
await ev(() => Player.play()); await sleep(2300);
const t1 = await ev(() => Player.t);
ok('live playback advances the playhead', t1 > 1500 && t1 < 3600, String(Math.round(t1)));
ok('music bed audio is playing during live playback', await ev(() => { const a = Player.audios.get('bed'); return !!a && !a.paused; }));
await ev(() => Player.pause());
const end0 = await ev(() => layoutPlan(plan())[0].end);
await ev((e) => Player.seek(e - 900), end0);
await ev(() => Player.play()); await sleep(2600);
const st = await ev(() => ({ t: Player.t, idx: Player.idx, playing: Player.playing }));
ok('playback crosses the cut into clip 2', st.idx >= 1 && st.t > end0 + 300, JSON.stringify(st));
await ev(() => Player.pause());
ok('pause stops playback', !(await ev(() => Player.playing)));
// --- live-player geometry & captions text at a time with speech
await ev(() => select(null));
await ev(() => Player.seek(layoutPlan(plan())[0].start + 800)); await sleep(300);
ok('live caption overlay shows words at the playhead', await ev(() => document.getElementById('capLayer').textContent.trim().length > 0), await ev(() => document.getElementById('capLayer').textContent));
ok('title overlay shows at t=0.8s', await ev(() => { Player.seek(800); return document.getElementById('ovLayer').textContent.includes('Pricing') || (Player.paint(), document.getElementById('ovLayer').textContent.includes('Pricing')); }));
await pg.screenshot({ path: '/tmp/br/s9_monitor.png' });

// --- render preview end to end from the UI button
await ev(() => document.getElementById('rPrev').click());
let status = '';
for (let i = 0; i < 80; i++) { await sleep(1000); status = await ev(() => S.job ? S.job.status : 'idle'); if (status === 'idle') break; }
await sleep(800);
ok('Render preview job completes and switches to rendered view', (await ev(() => S.view)) === 'rendered' && !!(await ev(() => latest('preview'))));
await pg.screenshot({ path: '/tmp/br/s10_rendered.png' });

for (const [s, n, x] of results) console.log(s, n, x);
console.log('--- browser errors:', errs.length); errs.forEach((e) => console.log(e));
await b.close();
