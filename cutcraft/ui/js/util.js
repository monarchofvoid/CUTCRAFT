"use strict";
/* Shared helpers. Classic scripts share one global scope, so every module can use these directly. */
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const dbToLin = (db) => Math.pow(10, db / 20);
const fmtT = (ms, d = 1) => { ms = Math.max(0, ms); const s = Math.floor(ms / 1000); return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}${d ? "." + String(Math.floor((ms % 1000) / (1000 / 10 ** d))).padStart(d, "0") : ""}`; };
const fmtS = (ms) => (ms / 1000).toFixed(2) + "s";

const bus = { h: {}, on(e, f) { (this.h[e] ||= []).push(f); }, emit(e, d) { (this.h[e] || []).forEach((f) => { try { f(d); } catch (err) { console.error(e, err); } }); } };

let toastTimer;
function toast(msg, err) {
  const t = $("toast");
  t.textContent = msg; t.className = err ? "err" : ""; t.style.display = "block";
  clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.style.display = "none"), err ? 7000 : 2400);
}
async function api(path, opt = {}) {
  const o = { ...opt };
  if (o.json !== undefined) { o.method = o.method || "POST"; o.headers = { "Content-Type": "application/json" }; o.body = JSON.stringify(o.json); delete o.json; }
  const r = await fetch(path, o);
  if (!r.ok) {
    let m = r.statusText;
    try { const d = await r.json(); m = typeof d.detail === "string" ? d.detail : JSON.stringify(d.detail); } catch {}
    throw new Error(m);
  }
  return (r.headers.get("content-type") || "").includes("json") ? r.json() : r;
}
const guard = (fn) => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message, true); } };
const raf = (fn) => { let q = false; return (...a) => { if (q) return; q = true; requestAnimationFrame(() => { q = false; fn(...a); }); }; };

/* tiny form helpers for the inspector: each returns HTML; bindInsp wires them up */
function fSlider(k, label, min, max, step, val, unit = "", dis = false) {
  return `<label for="f_${k}">${label} <output data-o="${k}" data-u="${esc(unit)}">${(+val).toFixed(step < 1 ? (step < 0.1 ? 2 : 1) : 0)}${esc(unit)}</output></label><input type="range" id="f_${k}" data-k="${k}" min="${min}" max="${max}" step="${step}" value="${val}" ${dis ? "disabled" : ""}>`;
}
function fNum(k, label, val, step = 0.05, min = 0, max = "") { return `<label for="f_${k}">${label}</label><input type="number" id="f_${k}" data-k="${k}" step="${step}" min="${min}" ${max !== "" ? `max="${max}"` : ""} value="${val}">`; }
function fSel(k, label, opts, val) { return `<label for="f_${k}">${label}</label><select id="f_${k}" data-k="${k}">${opts.map((o) => { const [v, n] = Array.isArray(o) ? o : [o, o]; return `<option value="${esc(v)}" ${String(v) === String(val) ? "selected" : ""}>${esc(n)}</option>`; }).join("")}</select>`; }
function fChk(k, label, val) { return `<label class="chk"><input type="checkbox" data-k="${k}" ${val ? "checked" : ""}> ${label}</label>`; }
function fText(k, label, val) { return `<label for="f_${k}">${label}</label><input type="text" id="f_${k}" data-k="${k}" value="${esc(val)}" maxlength="120">`; }
function bindInsp(root, map) {
  root.querySelectorAll("[data-k]").forEach((el) => {
    const k = el.dataset.k;
    if (!map[k]) return;
    el.addEventListener("change", guard(() => map[k](el.type === "checkbox" ? el.checked : el.type === "range" || el.type === "number" ? parseFloat(el.value) : el.value)));
    if (el.type === "range") el.addEventListener("input", () => { const o = root.querySelector(`[data-o="${k}"]`); if (o) o.textContent = parseFloat(el.value).toFixed(el.step < 0.1 ? 2 : el.step < 1 ? 1 : 0) + o.dataset.u; });
  });
  root.querySelectorAll("[data-act]").forEach((b) => { const f = map[b.dataset.act]; if (f) b.onclick = guard(() => f(b)); });
}
