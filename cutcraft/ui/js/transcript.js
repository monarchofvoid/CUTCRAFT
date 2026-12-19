"use strict";
/* Transcript panel + per-word confidence strip.
   TranscriptView.* is pure (no DOM/S) so node can test it; tabTranscript renders the left panel. */
const TranscriptView = {
  isLow(w, threshold) { return (w.prob ?? 1) < threshold; },

  stats(t, threshold, query) {
    const words = t?.words || [], q = String(query || "").trim().toLowerCase();
    let low = 0, matches = 0;
    const speakers = new Set();
    for (const w of words) {
      if (this.isLow(w, threshold)) low++;
      if (w.speaker) speakers.add(w.speaker);
      if (q && String(w.text || "").toLowerCase().includes(q)) matches++;
    }
    return { words: words.length, low, speakers: [...speakers], matches: q ? matches : words.length, query: q };
  },

  /* Low-confidence words of placed clips, mapped to timeline time (trimmed to the clip, speed applied). */
  markers(placed, transcripts, threshold) {
    const out = [];
    for (const it of placed || []) {
      const c = it.clip, t = transcripts?.[c.asset_id];
      if (!t || t.is_placeholder) continue;
      const speed = c.speed || 1;
      for (const w of t.words || []) {
        const mid = (w.start_ms + w.end_ms) / 2;
        if (mid < c.src_in_ms || mid >= c.src_out_ms || !this.isLow(w, threshold)) continue;
        const s = Math.max(w.start_ms, c.src_in_ms), e = Math.min(w.end_ms, c.src_out_ms);
        out.push({ clip_id: c.id, word: w.text, prob: w.prob ?? 1, speaker: w.speaker || null,
                   src_start_ms: w.start_ms, src_end_ms: w.end_ms,
                   start_ms: Math.round(it.start + (s - c.src_in_ms) / speed),
                   end_ms: Math.round(it.start + (e - c.src_in_ms) / speed) });
      }
    }
    return out.sort((a, b) => a.start_ms - b.start_ms);
  },

  /* Timeline position of a source word (for click-to-seek); null when no placed clip holds it. */
  timelineTime(placed, assetId, srcMs) {
    for (const it of placed || []) {
      const c = it.clip;
      if (c.asset_id === assetId && srcMs >= c.src_in_ms && srcMs < c.src_out_ms)
        return { clip_id: c.id, t_ms: Math.round(it.start + (srcMs - c.src_in_ms) / (c.speed || 1)) };
    }
    return null;
  },

  /* Per-word placement in the current edit (same midpoint rule as markers/timelineTime). */
  states(placed, assetId, words) {
    const clips = (placed || []).map((it) => it.clip).filter((c) => c && c.asset_id === assetId);
    return (words || []).map((w) => {
      const mid = (w.start_ms + w.end_ms) / 2;
      const c = clips.find((x) => mid >= x.src_in_ms && mid < x.src_out_ms);
      return c ? { placed: true, clip_id: c.id } : { placed: false, clip_id: null };
    });
  },

  /* What a selected word range can do: cut placed words (one clip) or restore only cut words. */
  selectionInfo(words, states, sel) {
    if (!sel || !words?.length || !states?.length) return { active: false, count: 0, kind: "none", hint: "" };
    const a = Math.max(0, Math.min(words.length - 1, Math.min(sel.anchor, sel.focus)));
    const b = Math.max(0, Math.min(words.length - 1, Math.max(sel.anchor, sel.focus)));
    const picked = words.slice(a, b + 1), st = states.slice(a, b + 1);
    const start_ms = picked[0].start_ms, end_ms = picked[picked.length - 1].end_ms;
    const base = { active: true, a, b, count: picked.length, start_ms, end_ms };
    if (st.every((s) => s.placed)) {
      const ids = [...new Set(st.map((s) => s.clip_id))];
      if (ids.length !== 1) return { ...base, kind: "none", hint: "Selection spans more than one clip; cut one clip at a time." };
      if (end_ms - start_ms < 200) return { ...base, kind: "none", hint: "Select at least 200 ms of words." };
      return { ...base, kind: "cut", clip_id: ids[0], hint: "Cut these words from the edit." };
    }
    if (st.every((s) => !s.placed)) {
      if (end_ms - start_ms < 200) return { ...base, kind: "none", hint: "Select at least 200 ms of words to restore." };
      return { ...base, kind: "restore", hint: "Restore these cut words to the edit." };
    }
    return { ...base, kind: "none", hint: "Selection mixes words in the edit and cut words." };
  },

  /* Can a cut-table selection (placed words in one clip) step earlier or later in the sequence? */
  moveDirections(placed, info) {
    if (!info?.active || info.kind !== "cut" || !info.clip_id) return { earlier: false, later: false };
    const list = placed || [], idx = list.findIndex((it) => it.clip?.id === info.clip_id);
    if (idx < 0) return { earlier: false, later: false };
    const c = list[idx].clip;
    return { earlier: idx > 0 || info.start_ms > c.src_in_ms, later: idx < list.length - 1 || info.end_ms < c.src_out_ms };
  },
};

function _trWordsHtml(t, low, query, states, sel) {
  const words = t.words || [], q = String(query || "").trim().toLowerCase();
  if (!words.length) return `<div class="empty">No words in this transcript.</div>`;
  let html = "", lastSpk = null;
  const a0 = sel ? Math.min(sel.anchor, sel.focus) : -1, b0 = sel ? Math.max(sel.anchor, sel.focus) : -2;
  words.forEach((w, i) => {
    const spk = w.speaker || null;
    if (spk !== lastSpk) {
      if (spk) html += `<span class="trspk">${esc(spk)}</span>`;
      lastSpk = spk;
    }
    const hit = !!q && String(w.text || "").toLowerCase().includes(q);
    const cut = !!states?.[i] && !states[i].placed;
    const cls = ["trw", TranscriptView.isLow(w, low) ? "low" : "", hit ? "hit" : "", q && !hit ? "dim" : "",
      cut ? "cut" : "", i >= a0 && i <= b0 ? "sel" : ""].filter(Boolean).join(" ");
    const title = [fmtT(w.start_ms, 2), `confidence ${(w.prob ?? 1).toFixed(2)}`, spk ? `speaker ${spk}` : "", cut ? "cut" : ""].filter(Boolean).join(" - ");
    html += `<button type="button" class="${cls}" data-wi="${i}" title="${esc(title)}">${esc(w.text)}</button> `;
  });
  return html;
}

function _trEditHtml(t, info, editable, move) {
  const note = t.is_placeholder ? "Placeholder transcripts cannot be edited."
    : !editable ? "Generate a draft before editing words."
    : !info.active ? "Click a word, Shift+click another to select a range."
    : `${info.count} word${info.count === 1 ? "" : "s"} selected: ${info.hint}`;
  const canCut = editable && info.kind === "cut", canRestore = editable && info.kind === "restore";
  const canE = canCut && move?.earlier, canL = canCut && move?.later;
  return `<div class="tredit" id="trEdit">
    <span class="small muted" id="trSelInfo" aria-live="polite">${esc(note)}</span>
    <button type="button" id="trCut" ${canCut ? "" : "disabled"}>Cut</button>
    <button type="button" id="trRestore" ${canRestore ? "" : "disabled"}>Restore</button>
    <button type="button" id="trEarlier" ${canE ? "" : "disabled"} title="Move selected words one step earlier">Move earlier</button>
    <button type="button" id="trLater" ${canL ? "" : "disabled"} title="Move selected words one step later">Move later</button>
  </div>`;
}

function _trCount(st) {
  if (st.query) return `${st.matches} of ${st.words} match`;
  return `${st.low} low-confidence${st.speakers.length ? " - " + st.speakers.length + " speaker" + (st.speakers.length === 1 ? "" : "s") : ""}`;
}

function tabTranscript(el) {
  const trs = S.analysis?.transcripts || {};
  const foot = (S.project?.assets || []).filter((a) => a.role === "footage" && trs[a.asset_id]);
  if (!foot.length) {
    el.innerHTML = `<h3>Transcript</h3><div class="empty">Analyse your footage on the Media tab to see its transcript, speaker labels and word confidence.</div>`;
    return;
  }
  if (!foot.some((a) => a.asset_id === S.trAsset)) S.trAsset = foot[0].asset_id;
  const a = foot.find((x) => x.asset_id === S.trAsset), t = trs[a.asset_id];
  const low = typeof S.analysis?.low_confidence === "number" ? S.analysis.low_confidence : 0.5;
  const q = S.trQuery || "", st = TranscriptView.stats(t, low, q);
  const editable = !t.is_placeholder && !!plan();
  const placed = layoutPlan(plan());
  const states = TranscriptView.states(placed, a.asset_id, t.words);
  const sel = S.trSel && S.trSel.assetId === a.asset_id ? S.trSel : null;
  const info = TranscriptView.selectionInfo(t.words, states, sel);
  const move = TranscriptView.moveDirections(placed, info);
  el.innerHTML = `<h3>Transcript <span class="muted small">${st.words} word${st.words === 1 ? "" : "s"}${t.language && t.language !== "und" ? " - " + esc(t.language) : ""}</span></h3>
    ${foot.length > 1 ? `<label for="trAsset">Footage</label><select id="trAsset">${foot.map((x) => `<option value="${x.asset_id}" ${x.asset_id === a.asset_id ? "selected" : ""}>${esc(x.original_filename)}</option>`).join("")}</select>` : ""}
    ${t.is_placeholder ? `<p class="small warn">Placeholder transcript: no real speech recognition ran, so these words, confidences and speaker labels are placeholders.</p>` : ""}
    <div class="trtools"><input type="search" id="trSearch" placeholder="Search words" aria-label="Search transcript" value="${esc(q)}"><span class="small muted" id="trCount" aria-live="polite">${esc(_trCount(st))}</span></div>
    <p class="small muted">Click a word to jump to it in the edit; Shift+click selects a range. <span class="trlow">Dotted underline</span> = confidence below ${low.toFixed(2)}.</p>
    <div id="trEditWrap">${_trEditHtml(t, info, editable, move)}</div>
    <div class="trlist" id="trList">${_trWordsHtml(t, low, q, states, sel)}</div>`;
  if ($("trAsset")) $("trAsset").onchange = (e) => { S.trAsset = e.target.value; S.trSel = null; renderLeft(); };
  const currentInfo = () => TranscriptView.selectionInfo(t.words, states, S.trSel && S.trSel.assetId === a.asset_id ? S.trSel : null);
  const currentMove = () => TranscriptView.moveDirections(layoutPlan(plan()), currentInfo());
  const bindEdit = () => {
    if ($("trCut")) $("trCut").onclick = async () => {
      const i = currentInfo(); if (!(editable && i.kind === "cut")) return;
      try { await op("edit_transcript_range", { clip_id: i.clip_id, src_start_ms: i.start_ms, src_end_ms: i.end_ms }); S.trSel = null; renderLeft(); }
      catch { /* op() already reported and reloaded the plan */ }
    };
    if ($("trRestore")) $("trRestore").onclick = async () => {
      const i = currentInfo(); if (!(editable && i.kind === "restore")) return;
      try { await op("restore_transcript_range", { asset_id: a.asset_id, src_start_ms: i.start_ms, src_end_ms: i.end_ms }); S.trSel = null; renderLeft(); }
      catch { /* op() already reported and reloaded the plan */ }
    };
    const moveSel = async (direction) => {
      const i = currentInfo(); if (!(editable && i.kind === "cut") || !currentMove()[direction]) return;
      try { await op("move_transcript_range", { clip_id: i.clip_id, src_start_ms: i.start_ms, src_end_ms: i.end_ms, direction }); }
      catch { /* op() already reported and reloaded the plan */ }
    };
    if ($("trEarlier")) $("trEarlier").onclick = () => moveSel("earlier");
    if ($("trLater")) $("trLater").onclick = () => moveSel("later");
  };
  bindEdit();
  const refresh = () => {
    const query = $("trSearch")?.value || "", s2 = TranscriptView.stats(t, low, query);
    $("trList").innerHTML = _trWordsHtml(t, low, query, states, S.trSel && S.trSel.assetId === a.asset_id ? S.trSel : null);
    $("trCount").textContent = _trCount(s2);
    $("trEditWrap").innerHTML = _trEditHtml(t, currentInfo(), editable, currentMove());
    bindEdit();
  };
  $("trSearch").oninput = (e) => { S.trQuery = e.target.value; refresh(); };
  $("trSearch").onkeydown = (e) => {
    if (e.key !== "Enter") return;
    const q2 = e.target.value.trim().toLowerCase(); if (!q2) return;
    const hit = (t.words || []).find((w) => String(w.text || "").toLowerCase().includes(q2));
    if (hit) _trSeek(a.asset_id, hit);
  };
  $("trList").onclick = (e) => {
    const b = e.target.closest(".trw"); if (!b) return;
    const i = +b.dataset.wi, w = t.words[i]; if (!w) return;
    if (e.shiftKey && S.trSel && S.trSel.assetId === a.asset_id) S.trSel = { assetId: a.asset_id, anchor: S.trSel.anchor, focus: i };
    else S.trSel = { assetId: a.asset_id, anchor: i, focus: i };
    renderLeft();
    if (!e.shiftKey) _trSeek(a.asset_id, w);
  };
}

function _trSeek(assetId, w) {
  const mid = Math.round((w.start_ms + w.end_ms) / 2);
  const hit = TranscriptView.timelineTime(layoutPlan(plan()), assetId, mid);
  if (!hit) { toast("That word is not in the current edit", true); return; }
  select({ type: "clip", id: hit.clip_id });
  Player.seek(hit.t_ms);
}

if (typeof module !== "undefined") module.exports = TranscriptView;
