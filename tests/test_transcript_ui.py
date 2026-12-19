"""Transcript UI slice: per-word confidence + speaker labels in the panel and the timeline confidence strip."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "cutcraft" / "ui" / "js" / "transcript.js"


def _node(script: str) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    r = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr


def test_transcript_view_stats_and_threshold_match_the_transcriber_gate():
    _node(f"""
const assert = require("assert");
const tv = require({json.dumps(str(JS))});
const tr = {{words: [
  {{text: "Pricing", start_ms: 0, end_ms: 300, prob: 0.9, speaker: "S1"}},
  {{text: "hlinglish", start_ms: 350, end_ms: 700, prob: 0.4, speaker: "S1"}},
  {{text: "tip", start_ms: 750, end_ms: 1000, prob: 0.5, speaker: "S2"}},
  {{text: "now", start_ms: 1050, end_ms: 1300, prob: 0.2}},
  {{text: "bare", start_ms: 1350, end_ms: 1500}},
]}};
assert.deepStrictEqual(tv.stats(tr, 0.5, ""), {{words: 5, low: 2, speakers: ["S1", "S2"], matches: 5, query: ""}});
const hit = tv.stats(tr, 0.5, " PRI ");
assert.strictEqual(hit.matches, 1); assert.strictEqual(hit.query, "pri"); assert.strictEqual(hit.low, 2);
assert.strictEqual(tv.stats(tr, 0.5, "zzz").matches, 0);
assert.strictEqual(tv.stats(null, 0.5, "x").words, 0);
assert.strictEqual(tv.isLow({{prob: 0.5}}, 0.5), false);   // strictly below, like the gate and agent impl
assert.strictEqual(tv.isLow({{prob: 0.49}}, 0.5), true);
assert.strictEqual(tv.isLow({{}}, 0.5), false);            // missing prob defaults to 1.0 in the schema
console.log("ok");
""")


def test_confidence_markers_and_seek_mapping_follow_placed_clips():
    _node(f"""
const assert = require("assert");
const tv = require({json.dumps(str(JS))});
const placed = [
  {{clip: {{id: "c1", asset_id: "a", src_in_ms: 1000, src_out_ms: 3000, speed: 1}}, start: 500, end: 2500}},
  {{clip: {{id: "c2", asset_id: "a", src_in_ms: 4000, src_out_ms: 6000, speed: 2}}, start: 2500, end: 3500}},
  {{clip: {{id: "c3", asset_id: "b", src_in_ms: 0, src_out_ms: 1000, speed: 1}}, start: 3500, end: 4500}},
];
const transcripts = {{a: {{words: [
  {{text: "trim", start_ms: 950, end_ms: 1300, prob: 0.25}},
  {{text: "ghost", start_ms: 3400, end_ms: 3600, prob: 0.1}},
  {{text: "fast", start_ms: 4500, end_ms: 5000, prob: 0.4, speaker: "S2"}},
  {{text: "sure", start_ms: 5100, end_ms: 5300, prob: 0.9}},
  {{text: "edge", start_ms: 5900, end_ms: 6400, prob: 0.05}},
  {{text: "mid", start_ms: 2000, end_ms: 2200, prob: 0.3}},
]}}, b: {{is_placeholder: true, words: [{{text: "ph", start_ms: 100, end_ms: 300, prob: 0.01}}]}}}};
const ms = tv.markers(placed, transcripts, 0.5);
assert.deepStrictEqual(ms.map((m) => [m.clip_id, m.word, m.start_ms, m.end_ms, m.src_start_ms, m.speaker]),
  [["c1", "trim", 500, 800, 950, null], ["c1", "mid", 1500, 1700, 2000, null], ["c2", "fast", 2750, 3000, 4500, "S2"]]);
assert.strictEqual(ms[0].prob, 0.25);
assert.deepStrictEqual(tv.markers(placed, transcripts, 0.35).map((m) => m.word), ["trim", "mid"]);
assert.deepStrictEqual(tv.markers(placed, transcripts, 0.2), []);   // 0.25 is not below 0.2; the 0.05/0.1 lows are outside clips
assert.deepStrictEqual(tv.markers([], transcripts, 0.5), []);

assert.deepStrictEqual(tv.timelineTime(placed, "a", 1500), {{clip_id: "c1", t_ms: 1000}});
assert.deepStrictEqual(tv.timelineTime(placed, "a", 5000), {{clip_id: "c2", t_ms: 3000}});
assert.deepStrictEqual(tv.timelineTime(placed, "b", 100), {{clip_id: "c3", t_ms: 3600}});
assert.strictEqual(tv.timelineTime(placed, "a", 6000), null);   // clip out is exclusive
assert.strictEqual(tv.timelineTime(placed, "a", 3500), null);   // gap between clips
assert.strictEqual(tv.timelineTime(placed, "zz", 1500), null);
console.log("ok");
""")


def test_transcript_panel_renders_speakers_low_confidence_search_and_click_to_seek():
    _node(f"""
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");
const els = {{}};
const el = (id) => (els[id] ||= {{id, innerHTML: "", textContent: "", value: "", oninput: null, onchange: null, onclick: null, onkeydown: null}});
const sought = [];
const ctx = {{
  S: {{analysis: {{low_confidence: 0.5, transcripts: {{a: {{language: "en", model: "stub", words: [
    {{text: "Pricing", start_ms: 100, end_ms: 300, prob: 0.9, speaker: "S1"}},
    {{text: "hlinglish", start_ms: 350, end_ms: 700, prob: 0.4, speaker: "S1"}},
    {{text: "tip", start_ms: 750, end_ms: 1000, prob: 0.5, speaker: "S2"}},
    {{text: "now", start_ms: 1050, end_ms: 1300, prob: 0.2}},
  ]}}}}}}, project: {{assets: [{{asset_id: "a", role: "footage", original_filename: "talk.mp4"}}]}}, trAsset: null, trQuery: ""}},
  esc: (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({{"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}}[c])),
  fmtT: (ms) => ms + "ms",
  $: el,
  plan: () => ({{clips: [{{id: "c1", asset_id: "a", src_in_ms: 0, src_out_ms: 2000, speed: 1}}]}}),
  layoutPlan: () => [{{clip: {{id: "c1", asset_id: "a", src_in_ms: 0, src_out_ms: 2000, speed: 1}}, start: 0, end: 2000}}],
  Player: {{seek: (t) => sought.push(t)}}, select: () => {{}}, toast: (m, err) => {{ throw new Error(m); }}, renderLeft: () => {{}},
}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync({json.dumps(str(JS))}, "utf8"), ctx);
const body = {{innerHTML: ""}};
ctx.tabTranscript(body);
const html = body.innerHTML;
assert(html.includes('<span class="trspk">S1</span>') && html.includes('<span class="trspk">S2</span>'));
assert(html.includes('class="trw low"') && html.includes('title="350ms - confidence 0.40 - speaker S1"'));
assert(html.includes('2 low-confidence - 2 speakers'));
assert(html.includes('Dotted underline</span> = confidence below 0.50'));
assert(!html.includes("Placeholder transcript"));
el("trSearch").value = "now"; el("trSearch").oninput({{target: el("trSearch")}});
assert(el("trList").innerHTML.includes('class="trw low hit"') && el("trList").innerHTML.includes('class="trw dim"'));
assert.strictEqual(el("trCount").textContent, "1 of 4 match");
el("trList").onclick({{target: {{closest: () => ({{dataset: {{wi: "2"}}}})}}}});
assert.deepStrictEqual(sought, [875]);   // mid of 'tip' (750..1000) maps to clip src time (speed 1, start 0)
console.log("ok");
""")


def test_transcript_word_states_and_selection_rules():
    _node(f"""
const assert = require("assert");
const tv = require({json.dumps(str(JS))});
const placed = [
  {{clip: {{id: "c1", asset_id: "a", src_in_ms: 0, src_out_ms: 2000, speed: 1}}, start: 0, end: 2000}},
  {{clip: {{id: "c2", asset_id: "a", src_in_ms: 4000, src_out_ms: 6000, speed: 1}}, start: 2000, end: 4000}},
  {{clip: {{id: "c3", asset_id: "b", src_in_ms: 4200, src_out_ms: 5000, speed: 1}}, start: 4000, end: 5000}},
];
const words = [
  {{text: "one", start_ms: 0, end_ms: 300}},
  {{text: "two", start_ms: 500, end_ms: 800}},
  {{text: "cut", start_ms: 2500, end_ms: 2900}},
  {{text: "cut2", start_ms: 3200, end_ms: 3500}},
  {{text: "back", start_ms: 4500, end_ms: 4800}},
];
const states = tv.states(placed, "a", words);
assert.deepStrictEqual(states.map((s) => s.placed), [true, true, false, false, true]);
assert.strictEqual(states[0].clip_id, "c1");
assert.deepStrictEqual(tv.states(placed, "b", words).map((s) => s.placed), [false, false, false, false, true]);

const cut = tv.selectionInfo(words, states, {{anchor: 0, focus: 1}});
assert.strictEqual(cut.kind, "cut"); assert.strictEqual(cut.clip_id, "c1");
assert.strictEqual(cut.count, 2); assert.strictEqual(cut.start_ms, 0); assert.strictEqual(cut.end_ms, 800);
const restore = tv.selectionInfo(words, states, {{anchor: 3, focus: 2}});
assert.strictEqual(restore.kind, "restore"); assert.strictEqual(restore.start_ms, 2500); assert.strictEqual(restore.end_ms, 3500);
assert.strictEqual(tv.selectionInfo(words, states, {{anchor: 1, focus: 2}}).kind, "none"); // mixed placed + cut
assert.strictEqual(tv.selectionInfo(words, states, null).active, false);

const short = [{{text: "a", start_ms: 0, end_ms: 100}}];
assert.strictEqual(tv.selectionInfo(short, [{{placed: true, clip_id: "c1"}}], {{anchor: 0, focus: 0}}).kind, "none");
assert.strictEqual(tv.selectionInfo(short, [{{placed: false, clip_id: null}}], {{anchor: 0, focus: 0}}).kind, "none");
const w2 = [{{text: "a", start_ms: 0, end_ms: 300}}, {{text: "b", start_ms: 500, end_ms: 800}}];
assert.strictEqual(tv.selectionInfo(w2, [{{placed: true, clip_id: "c1"}}, {{placed: true, clip_id: "c2"}}], {{anchor: 0, focus: 1}}).kind, "none");

assert.deepStrictEqual(tv.moveDirections(placed, cut), {{earlier: false, later: true}});
assert.deepStrictEqual(tv.moveDirections(placed, tv.selectionInfo(words, states, {{anchor: 1, focus: 1}})), {{earlier: true, later: true}});
assert.deepStrictEqual(tv.moveDirections(placed, restore), {{earlier: false, later: false}});
assert.deepStrictEqual(tv.moveDirections(placed, null), {{earlier: false, later: false}});
assert.deepStrictEqual(tv.moveDirections([placed[0]], {{active: true, kind: "cut", clip_id: "c1", start_ms: 0, end_ms: 2000}}), {{earlier: false, later: false}});
console.log("ok");
""")


def test_transcript_panel_selects_words_and_calls_cut_or_restore_ops():
    _node(f"""
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");
const els = {{}};
const el = (id) => (els[id] ||= {{id, innerHTML: "", textContent: "", value: "", oninput: null, onchange: null, onclick: null, onkeydown: null}});
const calls = [], sought = [];
const ctx = {{
  S: {{analysis: {{low_confidence: 0.5, transcripts: {{a: {{language: "en", model: "stub", words: [
    {{text: "Keep", start_ms: 0, end_ms: 400, prob: 1}},
    {{text: "this", start_ms: 500, end_ms: 900, prob: 1}},
    {{text: "cut", start_ms: 2500, end_ms: 2900, prob: 1}},
    {{text: "this", start_ms: 3000, end_ms: 3400, prob: 1}},
  ]}}}}}}, project: {{assets: [{{asset_id: "a", role: "footage", original_filename: "talk.mp4"}}]}}, trAsset: null, trQuery: ""}},
  esc: (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({{"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}}[c])),
  fmtT: (ms) => ms + "ms", $: el, plan: () => ({{clips: [{{id: "c1", asset_id: "a", src_in_ms: 0, src_out_ms: 2000, speed: 1}}]}}),
  layoutPlan: (p) => p ? [{{clip: p.clips[0], start: 0, end: 2000}}] : [],
  Player: {{seek: (t) => sought.push(t)}}, select: () => {{}}, toast: (m) => {{ throw new Error(m); }},
  renderLeft: () => {{}}, op: async (tool, params) => {{ calls.push({{tool, params}}); return {{}}; }},
}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync({json.dumps(str(JS))}, "utf8"), ctx);
const TV = vm.runInContext("TranscriptView", ctx);
const body = {{innerHTML: ""}};
ctx.tabTranscript(body);
assert(body.innerHTML.includes('class="trw cut"') && body.innerHTML.includes(" - cut"));
assert(body.innerHTML.includes('id="trCut" disabled') && body.innerHTML.includes('id="trRestore" disabled'));
assert(body.innerHTML.includes("Click a word, Shift+click another to select a range."));

el("trList").onclick({{target: {{closest: () => ({{dataset: {{wi: "0"}}}})}}}});
assert.deepStrictEqual(JSON.parse(JSON.stringify(ctx.S.trSel)), {{assetId: "a", anchor: 0, focus: 0}});
const info = TV.selectionInfo(ctx.S.analysis.transcripts.a.words,
  TV.states(ctx.layoutPlan(ctx.plan()), "a", ctx.S.analysis.transcripts.a.words), ctx.S.trSel);
assert.strictEqual(info.kind, "cut");
el("trCut").onclick().then(async () => {{
  assert.deepStrictEqual(JSON.parse(JSON.stringify(calls[0])), {{tool: "edit_transcript_range", params: {{clip_id: "c1", src_start_ms: 0, src_end_ms: 400}}}});
  assert.strictEqual(ctx.S.trSel, null);
  ctx.S.trSel = {{assetId: "a", anchor: 2, focus: 3}};
  ctx.tabTranscript(body);
  assert(body.innerHTML.includes("2 words selected: Restore these cut words to the edit."));
  assert(!body.innerHTML.includes('id="trRestore" disabled') && body.innerHTML.includes('id="trCut" disabled'));
  assert(body.innerHTML.includes('id="trEarlier" disabled') && body.innerHTML.includes('id="trLater" disabled'));
  await el("trRestore").onclick();
  assert.deepStrictEqual(JSON.parse(JSON.stringify(calls[1])), {{tool: "restore_transcript_range", params: {{asset_id: "a", src_start_ms: 2500, src_end_ms: 3400}}}});
  assert.strictEqual(ctx.S.trSel, null);

  ctx.S.trSel = {{assetId: "a", anchor: 0, focus: 1}};
  ctx.tabTranscript(body);
  assert(body.innerHTML.includes('id="trEarlier" disabled') && !body.innerHTML.includes('id="trLater" disabled'));
  await el("trLater").onclick();
  assert.deepStrictEqual(JSON.parse(JSON.stringify(calls[2])), {{tool: "move_transcript_range", params: {{clip_id: "c1", src_start_ms: 0, src_end_ms: 900, direction: "later"}}}});
  assert.deepStrictEqual(JSON.parse(JSON.stringify(ctx.S.trSel)), {{assetId: "a", anchor: 0, focus: 1}});
  ctx.S.trSel = {{assetId: "a", anchor: 1, focus: 1}};
  ctx.tabTranscript(body);
  assert(!body.innerHTML.includes('id="trEarlier" disabled') && !body.innerHTML.includes('id="trLater" disabled'));
  await el("trEarlier").onclick();
  assert.deepStrictEqual(JSON.parse(JSON.stringify(calls[3])), {{tool: "move_transcript_range", params: {{clip_id: "c1", src_start_ms: 500, src_end_ms: 900, direction: "earlier"}}}});

  ctx.S.trSel = {{assetId: "a", anchor: 0, focus: 0}};
  const before = sought.length;
  el("trList").onclick({{shiftKey: true, target: {{closest: () => ({{dataset: {{wi: "1"}}}})}}}});
  assert.deepStrictEqual(JSON.parse(JSON.stringify(ctx.S.trSel)), {{assetId: "a", anchor: 0, focus: 1}});
  assert.strictEqual(sought.length, before);   // shift+click extends the selection without seeking
  assert.strictEqual(sought[0], 200);            // plain click still seeks (mid of first word)

  ctx.plan = () => null;
  ctx.tabTranscript(body);
  assert(body.innerHTML.includes("Generate a draft before editing words."));
  assert(body.innerHTML.includes('id="trCut" disabled') && body.innerHTML.includes('id="trEarlier" disabled'));
  console.log("ok");
}}).catch((e) => {{ console.error(e); process.exit(1); }});
""")


def test_all_ui_scripts_parse():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    files = sorted((ROOT / "cutcraft" / "ui").rglob("*.js"))
    assert files
    for f in files:
        r = subprocess.run([node, "--check", str(f)], capture_output=True, text=True, timeout=30)
        assert r.returncode == 0, f"{f.name}: {r.stderr}"


def test_analysis_payload_surfaces_the_low_confidence_threshold_and_word_fields(env):
    from fastapi.testclient import TestClient

    from cutcraft.agents.registry import get_registry
    from cutcraft.api.app import create_app

    c = TestClient(create_app(env["settings"]), base_url="http://127.0.0.1")
    an = c.get(f"/api/projects/{env['project'].id}/analysis").json()
    low = get_registry().get("transcriber").rules["low_confidence"]
    assert an["low_confidence"] == low == 0.5
    t = an["transcripts"][env["asset"].asset_id]
    assert t["words"]
    assert all({"text", "start_ms", "end_ms", "prob", "speaker"} <= set(w) for w in t["words"])
    assert any(w["speaker"] for w in t["words"])  # speaker labels are persisted on words for the UI
