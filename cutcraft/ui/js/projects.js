"use strict";
/* Projects home: every project saved on this machine, with rename / duplicate / backup / free space / permanent delete. */
const fmtB = (b) => (b < 1024 ? `${b} B` : b < 1048576 ? `${(b / 1024).toFixed(0)} KB` : b < 1073741824 ? `${(b / 1048576).toFixed(b < 1.05e7 ? 1 : 0)} MB` : `${(b / 1073741824).toFixed(2)} GB`);
const ago = (ts) => { const s = Date.now() / 1000 - ts; return s < 60 ? "just now" : s < 3600 ? `${Math.floor(s / 60)} min ago` : s < 86400 ? `${Math.floor(s / 3600)} h ago` : s < 7 * 86400 ? `${Math.floor(s / 86400)} d ago` : new Date(ts * 1000).toLocaleDateString(); };
const STATUS = { empty: ["Empty", ""], footage: ["Footage added", ""], analysed: ["Analysed", "ok"], draft: ["Draft ready", "ok"], exported: ["Exported", "done"], damaged: ["Needs attention", "bad"] };

/* ---------------------------------------------------------------- dialogs (native <dialog>: focus trap + Esc for free) */
const Dlg = {
  text(title, label, value, okLabel = "Save") {
    return new Promise((resolve) => {
      const d = $("dlg"); d.returnValue = "";
      d.innerHTML = `<form method="dialog"><h3>${esc(title)}</h3><label for="dlgIn">${esc(label)}</label><input id="dlgIn" type="text" maxlength="80" value="${esc(value)}" autocomplete="off">
        <div class="dlg-actions"><button value="ok" class="mark">${esc(okLabel)}</button><button value="cancel" class="ghost" formnovalidate>Cancel</button></div></form>`;
      d.onclose = () => resolve(d.returnValue === "ok" ? $("dlgIn").value.trim() : null);
      d.showModal(); $("dlgIn").select();
    });
  },
  async del(sm) {
    const u = await api(`/api/projects/${sm.id}/usage`);
    const rows = [["Original footage", u.originals, `${sm.footage} video${sm.footage === 1 ? "" : "s"}`, false], ["Music and sounds", u.music, "", false], ["Proxies, thumbnails, audio", u.proxies, "rebuildable", true], ["Analysis (transcript, moments)", u.analysis, "rebuildable", true], ["Preview renders", u.previews, "rebuildable", true], ["Exported final files", u.finals, `${sm.finals} file${sm.finals === 1 ? "" : "s"}`, false], ["Edit history and project data", u.other, `${sm.revision} step${sm.revision === 1 ? "" : "s"}`, false]].filter((r) => r[1] > 0);
    return new Promise((resolve) => {
      const d = $("dlg"); d.returnValue = "";
      d.innerHTML = `<form method="dialog" class="del"><h3>Delete "${esc(sm.name)}" permanently?</h3>
        <p class="small">Everything below is erased from this computer. This cannot be undone.</p>
        <table class="usage">${rows.map(([n, b, note, rb]) => `<tr><td>${n}${note ? ` <span class="muted small">${esc(note)}</span>` : ""}</td><td class="mono">${fmtB(b)}</td></tr>`).join("")}${u.shared ? `<tr><td>Shared with another project <span class="muted small">stays on disk</span></td><td class="mono">-${fmtB(u.shared)}</td></tr>` : ""}<tr class="tot"><td>Total freed</td><td class="mono">${fmtB(u.total - u.shared)}</td></tr></table>
        <p class="small">${sm.finals ? "You have exported files in this project. " : ""}<a href="/api/projects/${sm.id}/archive" download>Download a backup first</a> (a .zip you can import again later).</p>
        <label for="dlgConfirm">Type the project name to confirm</label><input id="dlgConfirm" type="text" autocomplete="off" placeholder="${esc(sm.name)}">
        <div class="dlg-actions"><button value="cancel" class="ghost" formnovalidate>Cancel</button><button type="button" id="dlgGo" class="mark danger-fill" disabled>Delete permanently</button></div></form>`;
      const inp = $("dlgConfirm"), go = $("dlgGo");
      inp.oninput = () => { go.disabled = inp.value.trim().toLowerCase() !== sm.name.trim().toLowerCase(); };
      inp.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); if (!go.disabled) go.click(); } };
      go.onclick = () => d.close("delete");
      d.onclose = () => resolve(d.returnValue === "delete");
      d.showModal(); inp.focus();
    });
  },
};

/* ---------------------------------------------------------------- home screen */
const Projects = {
  q: "", sort: "updated",
  async refresh() { S.projects = await api("/api/projects"); this.render(); renderTop(); },
  show() { Player.pause(); document.body.classList.add("home-open"); $("home").hidden = false; $("toast").style.display = "none"; this.refresh().catch((e) => toast(e.message, true)); },
  hide() { document.body.classList.remove("home-open"); $("home").hidden = true; },
  isOpen: () => document.body.classList.contains("home-open"),

  render() {
    const all = S.projects, total = all.reduce((a, p) => a + p.size_bytes, 0);
    const cmp = { updated: (a, b) => b.updated - a.updated, created: (a, b) => b.created - a.created, name: (a, b) => a.name.localeCompare(b.name), size: (a, b) => b.size_bytes - a.size_bytes }[this.sort];
    const list = all.filter((p) => p.name.toLowerCase().includes(this.q.toLowerCase())).sort(cmp);
    const where = S.system?.home || "";
    $("homeMeta").textContent = all.length ? `${all.length} project${all.length === 1 ? "" : "s"} - ${fmtB(total)} - saved automatically in the workspace folder` : "";
    $("homeMeta").title = where ? `Stored in ${where}` : "";
    $("homeTools").hidden = !all.length;
    if (!all.length) {
      $("homeGrid").innerHTML = `<div class="home-empty"><h2>Start your first project</h2><ol><li><b>Add footage</b> - a talking-head, podcast or vlog clip.</li><li><b>Analyse</b> - CUTCRAFT transcribes it and finds the strongest moments.</li><li><b>Generate a draft</b> - then refine it on the timeline or by asking the assistant.</li></ol><button class="mark" id="emptyNew">New project</button></div>`;
      $("emptyNew").onclick = () => this.create();
      return;
    }
    $("homeGrid").innerHTML = (list.length ? list.map((p, i) => this.card(p, i === 0 && this.sort === "updated" && !this.q)).join("") + `<button class="pnew" id="gridNew"><span>+</span>New project</button>` : `<div class="empty" style="grid-column:1/-1">No project matches "${esc(this.q)}".</div>`);
    if ($("gridNew")) $("gridNew").onclick = guard(() => this.create());
  },

  card(p, latest) {
    const [label, tone] = STATUS[p.status] || ["", ""];
    const thumb = p.thumb ? `<img alt="" loading="lazy" src="/media/${p.id}/${p.thumb}">` : `<div class="ph"><i></i><i></i><i></i><i></i></div>`;
    const meta = [p.footage ? `${fmtT(p.footage_ms, 0)} footage` : "no footage yet", p.clips ? `${p.clips} clip${p.clips === 1 ? "" : "s"}, ${fmtT(p.plan_ms, 0)} edit` : ""].filter(Boolean).join(" - ");
    return `<article class="pcard ${p.id === S.pid ? "cur" : ""}" data-id="${p.id}">
      <button class="pthumb" data-act="open" aria-label="Open ${esc(p.name)}"${latest ? ' title="Your most recent project"' : ""}>${thumb}<span class="pstat ${tone}">${label}</span>${p.aspect ? `<span class="pasp">${esc(p.aspect)}</span>` : ""}</button>
      <div class="pbody"><h3 class="pname" title="${esc(p.name)}">${esc(p.name)}</h3><div class="small muted">${esc(meta)}</div><div class="small muted">Edited ${ago(p.updated)} - ${fmtB(p.size_bytes)}</div>
        <div class="pact"><button class="${p.id === S.pid ? "mark" : "ghost"} sm" data-act="open">${p.id === S.pid ? "Continue" : "Open"}</button>
          <details class="menu"><summary class="ghost-btn" aria-label="More actions for ${esc(p.name)}">More</summary><div class="menu-list">
            <button data-act="rename">Rename</button><button data-act="dup">Duplicate (safe copy)</button><a href="/api/projects/${p.id}/archive" download>Download backup (.zip)</a>
            <button data-act="clean" ${p.previews ? "" : "disabled"}>Free up space (remove previews)</button><hr><button data-act="del" class="danger">Delete permanently…</button></div></details></div></div></article>`;
  },

  async create() {
    const name = await Dlg.text("New project", "Project name", "Untitled project", "Create");
    if (!name) return;
    const sm = await api("/api/projects", { json: { name } });
    S.tab = "media"; await openProject(sm.id);
  },
  async importZip(file) {
    toast(`Importing ${file.name}…`);
    const fd = new FormData(); fd.append("file", file);
    const sm = await api("/api/projects/import", { method: "POST", body: fd });
    toast(`Imported "${sm.name}"`); await this.refresh();
  },
  async act(id, act) {
    const sm = S.projects.find((p) => p.id === id); if (!sm) return;
    if (act === "open") return openProject(id);
    if (act === "rename") { const n = await Dlg.text("Rename project", "Project name", sm.name); if (n && n !== sm.name) { await api(`/api/projects/${id}`, { method: "PATCH", json: { name: n } }); await this.refresh(); } return; }
    if (act === "dup") { await api(`/api/projects/${id}/duplicate`, { json: {} }); toast("Copy created - edit it freely, the original is untouched"); return this.refresh(); }
    if (act === "clean") { const r = await api(`/api/projects/${id}/cleanup`, { method: "POST" }); toast(`Freed ${fmtB(r.freed_bytes)} (previews can be re-rendered any time)`); return this.refresh(); }
    if (act === "del") {
      if (!(await Dlg.del(sm))) return;
      const r = await api(`/api/projects/${id}?confirm=${id}`, { method: "DELETE" });
      if (S.pid === id) { Player.pause(); S.pid = null; S.project = S.analysis = S.pd = null; try { localStorage.removeItem("cc_last"); } catch {} renderAll(); }
      toast(`Deleted "${sm.name}" - ${fmtB(r.freed_bytes)} freed`);
      return this.refresh();
    }
  },
  init() {
    $("homeBtn").onclick = () => this.show(); $("homeBtn2").onclick = () => this.show();
    $("homeNew").onclick = guard(() => this.create());
    $("homeImport").onclick = () => $("homeFile").click();
    $("homeFile").onchange = guard(async (e) => { const f = e.target.files[0]; e.target.value = ""; if (f) await this.importZip(f); });
    $("homeSearch").oninput = (e) => { this.q = e.target.value; this.render(); };
    $("homeSort").onchange = (e) => { this.sort = e.target.value; this.render(); };
    $("homeGrid").addEventListener("click", guard(async (e) => {
      const b = e.target.closest("[data-act]"); if (!b || b.disabled) return;
      const det = b.closest("details"); if (det) det.open = false;
      await this.act(b.closest(".pcard").dataset.id, b.dataset.act);
    }));
    document.addEventListener("click", (e) => document.querySelectorAll(".menu[open]").forEach((m) => { if (!m.contains(e.target)) m.open = false; }));
    $("projName").onclick = guard(async () => { const sm = S.project; if (!sm) return; const n = await Dlg.text("Rename project", "Project name", sm.name); if (n && n !== sm.name) { await api(`/api/projects/${sm.id}`, { method: "PATCH", json: { name: n } }); S.project.name = n; renderTop(); } });
  },
};
async function openProject(id) {
  Player.pause(); S.pid = id;
  try { localStorage.setItem("cc_last", id); } catch {}
  await loadProject(true);
  Projects.hide();
}
