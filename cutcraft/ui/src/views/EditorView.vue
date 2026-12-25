<template>
  <div class="editor-shell h-full flex flex-col">
    <a href="#timeline" class="skip">Skip to timeline</a>
    <!-- Top bar -->
    <header class="glass-bar h-11 flex flex-nowrap items-center gap-3 px-3 border-b border-line flex-shrink-0 relative z-40">
      <!-- Mobile top bar (<720px): back, name, undo/redo, export -->
      <div class="tb-mobile">
        <button class="ghost sm iconbtn" aria-label="Back to projects" @click="goHome"><ChevronLeft :size="20" /></button>
        <span class="tb-name">{{ S.project?.name || 'Project' }}</span>
        <button class="ghost sm iconbtn" :disabled="!canUndo || S.isBusy" aria-label="Undo" @click="store.undo()"><Undo2 :size="16" /></button>
        <button class="ghost sm iconbtn" :disabled="!canRedo || S.isBusy" aria-label="Redo" @click="store.redo()"><Redo2 :size="16" /></button>
        <button class="mark sm seam-btn flex-shrink-0" :disabled="!S.project || S.isBusy || !placedClips.length" title="Export needs a timeline with clips" @click="showExport = true"><span class="sizer" aria-hidden="true">Export</span><span class="half top">Export</span><span class="half bot" aria-hidden="true">Export</span><span class="seamline"></span></button>
      </div>
      <div class="tb-desktop">
      <button class="brandbtn flex items-center gap-2 flex-shrink-0" @click="goHome" title="All projects">
        <CutCraftMark :size="22" />
        <span class="wordmark">CutCraft</span>
      </button>
      <div class="proj flex items-center gap-2 min-w-0">
        <button class="ghost sm flex-shrink-0" title="Projects" @click="goHome">Projects</button>
        <span class="crumb text-mute text-sm">/</span>
        <button v-if="!editingName" id="projName" class="pname-btn text-sm font-medium truncate" :disabled="!S.project" title="Rename project" @click="startRename">
          {{ S.project?.name || 'No project open' }}
        </button>
        <input v-else id="projNameEdit" v-model="renameDraft" type="text" maxlength="80" class="input text-sm w-56" aria-label="Project name"
          @keydown.enter="saveRename" @keydown.esc="editingName = false" @blur="saveRename" />
        <span id="saved" class="small muted whitespace-nowrap hidden min-[1440px]:block" aria-live="polite">{{ savedStatus }}</span>
        <div class="flex items-center gap-1 flex-shrink-0">
          <button id="undoBtn" class="ghost sm px-2" title="Undo (Ctrl+Z)" aria-label="Undo" :disabled="!canUndo || S.isBusy" @click="store.undo()"><Undo2 :size="15" /></button>
          <button id="redoBtn" class="ghost sm px-2" title="Redo (Ctrl+Y)" aria-label="Redo" :disabled="!canRedo || S.isBusy" @click="store.redo()"><Redo2 :size="15" /></button>
        </div>
      </div>
      <div class="grow"></div>
      <div id="sys" class="sys text-xs hidden lg:flex items-center gap-1 flex-shrink-0">
        <template v-if="S.system">
          <span class="chip" :class="S.system.ffmpeg ? 'ok' : 'warn'" :title="S.system.ffmpeg || 'FFmpeg not found'">
            {{ S.system.ffmpeg ? 'FFmpeg' : 'FFmpeg missing' }}
          </span>
          <span class="chip">{{ S.system.runtime }} / {{ S.system.gpu ? S.system.gpu[0] : 'CPU' }}</span>
          <span class="chip" :class="S.system.asr ? 'ok' : 'warn'">{{ S.system.asr || 'no speech model' }}</span>
          <span class="chip" :class="S.system.llm ? 'ok' : 'warn'">{{ S.system.llm || 'rule planner' }}</span>
          <span v-if="S.system.llm_is_mock" class="chip warn" title="No language model connected. Edits use the rule planner.">rule planner only</span>
        </template>
      </div>
      <button class="ghost sm px-2 drawer-toggle" title="Toggle library panel" aria-label="Toggle library panel" @click="toggleDrawer('left')"><PanelLeft :size="16" /></button>
      <button class="ghost sm px-2 drawer-toggle" title="Toggle inspector panel" aria-label="Toggle inspector panel" @click="toggleDrawer('right')"><PanelRight :size="16" /></button>
      <button id="rPrev" class="ghost sm seam-btn whitespace-nowrap flex-shrink-0" :disabled="!S.project || S.isBusy || !placedClips.length" title="Render needs a timeline with clips" @click="startRender('preview')"><span class="sizer" aria-hidden="true">Render preview</span><span class="half top">Render preview</span><span class="half bot" aria-hidden="true">Render preview</span><span class="seamline"></span></button>
      <button id="rFinal" class="mark sm seam-btn whitespace-nowrap flex-shrink-0" :disabled="!S.project || S.isBusy || !placedClips.length" title="Export needs a timeline with clips" @click="showExport = true"><span class="sizer" aria-hidden="true">Export final MP4</span><span class="half top">Export final MP4</span><span class="half bot" aria-hidden="true">Export final MP4</span><span class="seamline"></span></button>
      <a v-if="renderUrl" id="dl" class="ghostbtn" :href="renderUrl" download>Download MP4</a>
      </div>
    </header>
    <div v-if="jobActive" id="jobstrip" class="jobstrip" role="status" aria-label="Job progress">
      <span class="jp-dot" aria-hidden="true"></span>
      <span id="jobStripTxt" class="mono">{{ jobPillText }}</span>
      <div class="bar" style="flex:1"><i id="topjobBar" :style="{ width: jobProgress + '%' }"></i></div>
      <span v-if="jobSteps.length" class="jobchips" aria-hidden="true">
        <span v-for="s in jobSteps" :key="s.label" class="jobchip" :class="s.state">{{ s.label }}</span>
      </span>
      <button v-if="S.job?.id" class="ghost sm danger flex-shrink-0" title="Cancel the running job" @click="cancelCurrentJob">Cancel</button>
    </div>

    <div id="shell" class="flex-1 flex flex-col min-h-0 overflow-hidden" :style="{ '--left-w': leftW + 'px', '--right-w': rightW + 'px' }">
     <div class="flex flex-1 min-h-0 overflow-hidden">
      <!-- Left sidebar -->
      <aside id="left" aria-label="Library" class="glass flex-shrink-0 border-r border-line flex flex-col min-w-0 min-h-0 overflow-hidden" :style="{ width: leftCollapsed ? '40px' : 'var(--left-w)' }">
        <button v-if="leftCollapsed" class="ghost sm mx-auto mt-2 px-2" title="Expand library" aria-label="Expand library" @click="toggleLeft"><PanelLeftOpen :size="16" /></button>
        <template v-if="!leftCollapsed">
          <div id="tabs" role="tablist" class="flex border-b border-line flex-shrink-0" @pointerdown="sheetDragStart($event, 'left')">
            <button v-for="[k, n] of tabs" :key="k" role="tab" :aria-selected="S.tab === k"
              class="flex-1 py-2.5 px-1 text-xs font-medium border-b-2 border-transparent transition-colors whitespace-nowrap"
              :class="{ 'on': S.tab === k, 'text-ink': S.tab === k, 'text-mute': S.tab !== k }"
              @click="S.tab = k">{{ n }}</button>
            <button class="ghost sm px-2 mobile-close" aria-label="Close panel" @click="closeSheets()"><X :size="16" /></button>
            <button class="ghost sm px-1 flex-shrink-0" title="Collapse library" aria-label="Collapse library" @click="toggleLeft"><ChevronLeft :size="15" /></button>
          </div>
          <div id="tabBody" class="flex-1 min-h-0 overflow-y-auto p-3">
            <Transition name="sheetfade" mode="out-in">
              <KeepAlive>
                <component :is="currentTabComponent" :key="S.tab" />
              </KeepAlive>
            </Transition>
          </div>
        </template>
      </aside>
      <div v-if="!leftCollapsed" class="resize-handle" role="separator" aria-label="Resize library panel" @pointerdown="startResize('left', $event)"></div>

      <!-- Center: program monitor -->
      <section id="center" aria-label="Monitor" class="flex-1 flex flex-col min-w-0 min-h-0 bg-dark-0 text-dktx">
        <div id="viewbar" class="flex items-center gap-2 px-2 py-1.5 bg-dark-1 border-b border-dark-3 flex-shrink-0">
          <div class="seg flex" role="group" aria-label="Preview type">
            <span class="seg-pill" aria-hidden="true" :style="{ left: segPill.left + 'px', width: segPill.width + 'px', opacity: segPill.opacity }"></span>
            <button id="vLive" class="ghost sm px-3" :class="{ 'on': S.view === 'live' }" @click="S.view = 'live'">Live preview</button>
            <button id="vRend" class="ghost sm px-3" :class="{ 'on': S.view === 'rendered' }" :disabled="!latestRender" @click="S.view = 'rendered'">Rendered preview</button>
          </div>
          <span id="viewNote" class="small muted ml-2">{{ viewNote }}</span>
        </div>
        <div id="stageWrap" class="relative flex-1 min-h-0 flex items-center justify-center bg-black p-2">
          <div v-if="S.loadingProject" class="absolute inset-0 z-30 flex items-center justify-center" style="background: rgba(5,5,8,0.72); backdrop-filter: blur(3px)" role="status" aria-label="Loading project">
            <LoadingRibbon label="Loading project…" :stages="['Open', 'Timeline', 'Preview']" />
          </div>
          <div id="stage" class="relative bg-black overflow-hidden mx-auto" :style="stageStyle">
            <video id="vA" class="on absolute inset-0 w-full h-full object-cover" playsinline preload="auto"></video>
            <video id="vB" class="absolute inset-0 w-full h-full object-cover" playsinline preload="auto"></video>
            <video id="vR" class="absolute inset-0 w-full h-full object-cover" playsinline preload="auto"></video>
            <div v-if="currentAssetProxyMissing && S.view === 'live'" class="glass-2 absolute bottom-2 left-1/2 -translate-x-1/2 rounded px-3 py-1 text-xs text-[var(--text)] pointer-events-none whitespace-nowrap z-20">
              Proxy not built yet — run analysis to enable preview
            </div>
            <div id="capLayer" class="cap absolute inset-0 z-10" aria-hidden="true"></div>
            <div id="ovLayer" class="absolute inset-0 z-10" aria-hidden="true"></div>
            <div v-if="showSafe" class="absolute inset-0 z-20 pointer-events-none" aria-hidden="true">
              <div class="absolute rounded-sm" style="inset: 5%; border: 1px dashed rgba(245,197,66,0.85)">
                <span style="position: absolute; top: 2px; left: 4px; font-size: 10px; font-weight: 700; color: #f5c542; text-shadow: 0 1px 3px rgba(0,0,0,0.8)">TITLE SAFE</span>
              </div>
              <div class="absolute rounded-sm" style="inset: 10%; border: 1px solid rgba(255,255,255,0.4)">
                <span style="position: absolute; top: 2px; left: 4px; font-size: 10px; font-weight: 700; color: rgba(255,255,255,0.75); text-shadow: 0 1px 3px rgba(0,0,0,0.8)">ACTION SAFE</span>
              </div>
            </div>
            <div v-if="!S.loadingProject && !S.pd?.plan?.clips?.length" id="stageEmpty" class="absolute inset-0 flex flex-col items-center justify-center text-mute px-6 text-center">
              <HeroMark :size="72" class="mb-4 opacity-80" />
              <span class="text-lg font-medium">The timeline is empty</span>
              <span v-if="hasFootage" class="small mt-2">Your footage is ready — generate a first draft on Story, drag a moment here, or drop footage onto the timeline. Output is {{ stageAspectLabel }} unless you change it in Style.</span>
              <span v-else class="small mt-2">Add footage on the Media tab, then generate a first draft on the Story tab. Output is {{ stageAspectLabel }} unless you change it in Style.</span>
            </div>
          </div>
        </div>
        <div id="transport" class="flex flex-wrap items-center gap-2 px-2 py-1.5 bg-dark-1 flex-shrink-0">
          <button id="tStart" class="ghost sm px-2" title="Go to start (Home)" aria-label="Go to start" :disabled="Player.total <= 0" @click="Player.seek(0)"><SkipBack :size="16" /></button>
          <button id="tBack" class="ghost sm px-2" title="Back one frame" aria-label="Back one frame" :disabled="Player.total <= 0" @click="Player.seek(Player.t - 1000 / 30)"><ChevronLeft :size="16" /></button>
          <button id="tPlay" class="play px-4 flex items-center gap-1.5" title="Play / pause (Space)" :disabled="Player.total <= 0" :aria-label="Player.playing ? 'Pause' : 'Play'" @click="togglePlay()"><component :is="Player.playing ? Pause : Play" :size="16" />{{ Player.playing ? 'Pause' : 'Play' }}</button>
          <button id="tFwd" class="ghost sm px-2" title="Forward one frame" aria-label="Forward one frame" :disabled="Player.total <= 0" @click="Player.seek(Player.t + 1000 / 30)"><ChevronRight :size="16" /></button>
          <button id="tEnd" class="ghost sm px-2" title="Go to end" aria-label="Go to end" :disabled="Player.total <= 0" @click="Player.seek(Player.total)"><SkipForward :size="16" /></button>
          <span class="tc mono text-xs whitespace-nowrap"><b id="tcNow" class="text-ink">{{ formatTime(Player.t) }}</b> / <span id="tcTotal">{{ formatTime(Player.total) }}</span></span>
          <span class="flex items-center gap-1 ml-auto">
            <span class="volwrap flex items-center gap-1">
              <Volume2 :size="15" aria-hidden="true" />
              <input id="tVol" type="range" min="0" max="1" step="0.05" :value="Player.volume" aria-label="Preview volume" title="Preview volume" class="w-20" @input="onVolumeInput" />
            </span>
            <button id="tSafe" class="ghost sm px-2 ticon-lbl" :class="{ on: showSafe }" title="Safe-area guides" aria-label="Toggle safe-area guides" :aria-pressed="showSafe" @click="showSafe = !showSafe"><Frame :size="15" /><span class="mplabel">Safe</span></button>
            <button id="tFull" class="ghost sm px-2 ticon-lbl" title="Fullscreen stage" aria-label="Fullscreen stage" @click="toggleFullscreen"><Maximize :size="15" /><span class="mplabel">Full</span></button>
          </span>
        </div>
      </section>

      <div v-if="!rightCollapsed" class="resize-handle" role="separator" aria-label="Resize inspector panel" @pointerdown="startResize('right', $event)"></div>
      <!-- Right sidebar -->
      <aside id="right" aria-label="Inspector and agents" class="glass flex-shrink-0 border-l border-line flex flex-col min-w-0 min-h-0 overflow-hidden" :style="{ width: rightCollapsed ? '40px' : 'var(--right-w)' }">
        <button v-if="rightCollapsed" class="ghost sm mx-auto mt-2 px-2" title="Expand inspector" aria-label="Expand inspector" @click="toggleRight"><PanelRightOpen :size="16" /></button>
        <template v-if="!rightCollapsed">
        <div id="rtabs" role="tablist" class="flex border-b border-line flex-shrink-0 overflow-x-auto" @pointerdown="sheetDragStart($event, 'right')">
          <button v-for="[k, n] of rightTabs" :key="k" role="tab" :aria-selected="S.ui.inspectorTab === k"
            class="flex-1 py-2 px-1 text-xs font-medium border-b-2 border-transparent transition-colors whitespace-nowrap"
            :class="{ 'on': S.ui.inspectorTab === k, 'text-ink': S.ui.inspectorTab === k, 'text-mute': S.ui.inspectorTab !== k }"
            @click="S.ui.inspectorTab = k">{{ n }}</button>
          <button class="ghost sm px-2 mobile-close" aria-label="Close panel" @click="closeSheets()"><X :size="16" /></button>
          <button class="ghost sm px-1 flex-shrink-0" title="Collapse inspector" aria-label="Collapse inspector" @click="toggleRight"><ChevronRight :size="15" /></button>
        </div>
        <div id="inspBody" class="flex-1 min-h-0 overflow-y-auto p-3" v-show="S.ui.inspectorTab === 'inspector'">
          <component :is="currentInspector" />
        </div>
        <div id="directBody" class="flex-1 min-h-0 overflow-y-auto p-3" v-show="S.ui.inspectorTab === 'direct'">
          <DirectView />
        </div>
        <div id="queueBody" class="flex-1 min-h-0 overflow-y-auto p-3" v-show="S.ui.inspectorTab === 'queue'">
          <QueueView />
        </div>
        <div id="treatmentBody" class="flex-1 min-h-0 overflow-y-auto p-3" v-show="S.ui.inspectorTab === 'treatment'">
          <TreatmentPanel />
        </div>
        <div id="versionsBody" class="flex-1 min-h-0 overflow-y-auto p-3" v-show="S.ui.inspectorTab === 'versions'">
          <VersionsPanel />
        </div>
        </template>
      </aside>
     </div>

      <!-- Timeline -->
      <div id="splitter" class="h-1.5 bg-dark-3 cursor-row-resize hover:bg-[var(--danger)] flex-shrink-0"></div>
      <section id="timeline" aria-label="Timeline" class="flex flex-col flex-shrink-0 min-w-0 bg-dark-1 text-dktx" style="height: var(--tlh, 280px)">
        <div v-if="relayRun" class="flex items-center gap-2 px-2 py-1.5 border-b flex-shrink-0 overflow-x-auto whitespace-nowrap" style="border-color: var(--line); background: var(--glass-inset)" aria-label="Agent run progress">
          <span class="chip" style="border-color: var(--agent); color: var(--agent)">{{ relayRun.template || relayRun.mode || 'Run' }} · {{ relayRun.status }}</span>
          <template v-for="(t, i) in relayTasks" :key="t.task_id">
            <span v-if="i > 0" class="relay-line"></span>
            <span class="flex items-center gap-1.5 text-xs"><span class="station" :class="stationClass(t.status)"></span>{{ t.label || t.agent || t.task_id }}<span v-if="t.status === 'running'" style="color: var(--text-mute)">· {{ t.message || '' }} {{ Math.round((t.progress || 0) * 100) }}%</span></span>
          </template>
          <span class="grow"></span>
          <button v-if="['running', 'planning', 'qa'].includes(relayRun.status)" class="ghost sm flex-shrink-0" @click="relayControl('pause')">Pause</button>
          <button v-if="relayRun.status === 'paused'" class="ghost sm flex-shrink-0" @click="relayControl('resume')">Resume</button>
          <button v-if="!['completed', 'failed', 'cancelled'].includes(relayRun.status)" class="ghost sm danger flex-shrink-0" @click="relayControl('cancel')">Cancel</button>
        </div>
        <div class="glass-bar flex flex-wrap items-center gap-2 px-2 py-1.5 border-b flex-shrink-0" style="border-color: var(--line)" aria-label="Timeline tools">
          <button class="ghost sm px-2 flex items-center gap-1" id="bPencil" title="Grease pencil (G)" :aria-pressed="pencilMode" :class="{ mark: pencilMode }" @click="pencilMode = !pencilMode"><Pencil :size="14" /> Mark</button>
          <button class="ghost sm px-2" id="bSplit" title="Split at playhead (S)" :disabled="!placedClips.length || S.isBusy" @click="Cmd.split()">Split</button>
          <button class="ghost sm px-2" id="bDup" title="Duplicate clip (Ctrl+D)" :disabled="S.sel?.type !== 'clip' || S.isBusy" @click="Cmd.duplicate()">Duplicate</button>
          <button class="ghost sm px-2" id="bMute" title="Mute (M)" :disabled="!(S.sel?.type === 'clip' || S.sel?.type === 'sound') || S.isBusy" @click="Cmd.toggleMute()">Mute</button>
          <button class="ghost sm px-2 danger" id="bDel" title="Delete (Delete)" :disabled="!S.sel || S.sel.type === 'captions' || S.isBusy" @click="Cmd.remove()">Delete</button>
          <span class="w-px h-5 mx-1" style="background: var(--line-strong)"></span>
          <label class="chk !m-0 flex items-center gap-1.5"><input type="checkbox" id="snap" :checked="S.snap" @change="S.snap = ($event.target as HTMLInputElement).checked" /> Snap (N)</label>
          <label class="chk !m-0 flex items-center gap-1.5" title="Keep the playhead in view during playback"><input type="checkbox" id="tlFollow" :checked="Player.follow" @change="Player.toggleFollow()" /> Follow playhead</label>
          <span class="grow"></span>
          <button class="ghost sm px-2" id="zOut" title="Zoom out (-)" aria-label="Zoom out" @click="S.setPps(S.pps / 1.25)">−</button>
          <input type="range" id="zoom" style="width: 112px; flex-shrink: 0" min="6" max="260" step="1" :value="S.pps" aria-label="Timeline zoom" @input="S.setPps(Number(($event.target as HTMLInputElement).value))" />
          <button class="ghost sm px-2" id="zIn" title="Zoom in (+)" aria-label="Zoom in" @click="S.setPps(S.pps * 1.25)">+</button>
          <button class="ghost sm px-2" id="zFit" title="Fit whole timeline" @click="fitZoom">Fit</button>
        </div>
        <TimelineCanvas :playing="Player.playing" :pencil-mode="pencilMode" />
      </section>
    </div>

    <div v-if="jobActive" class="mobile-jobpill" role="status">
      <span class="jp-dot" aria-hidden="true"></span>
      <span class="jp-txt">{{ jobPillText }}</span>
      <button v-if="S.job?.id" class="jp-cancel" aria-label="Cancel job" @click="cancelCurrentJob"><X :size="14" /></button>
    </div>
    <div class="sheet-scrim" :class="{ show: !!mobileSheet }" @click="closeSheets()"></div>
    <nav class="mobile-tabbar" aria-label="Editor panels">
      <button class="tabbar-btn" :class="{ on: mobileSheet === 'left' && S.tab === 'media' }" @click="tabAction('media')"><FolderOpen :size="20" /><span>Media</span></button>
      <button class="tabbar-btn" :class="{ on: mobileSheet === 'left' && S.tab === 'transcript' }" @click="tabAction('transcript')"><FileText :size="20" /><span>Transcript</span></button>
      <button class="tabbar-btn" :class="{ on: mobileSheet === 'right' && S.ui.inspectorTab === 'direct' }" @click="tabAction('direct')"><MessageSquare :size="20" /><span>Direct</span></button>
      <button class="tabbar-btn" :class="{ on: mobileSheet === 'right' && S.ui.inspectorTab === 'inspector' }" @click="tabAction('inspector')"><SlidersHorizontal :size="20" /><span>Inspect</span></button>
      <button class="tabbar-btn" :class="{ on: S.job?.kind === 'render' }" :disabled="!S.project || S.isBusy" @click="startRender('preview')"><Clapperboard :size="20" /><span>{{ S.job?.kind === 'render' ? 'Rendering' : 'Render' }}</span></button>
    </nav>

    <div id="dragTip"></div>
    <div id="toast" role="status" aria-live="polite"></div>

    <!-- Export dialog -->
    <div v-if="showExport" class="fixed inset-0 z-50 flex items-center justify-center" style="background: rgba(0,0,0,0.55)" @click.self="showExport = false">
      <div class="glass-2 w-[440px] max-w-[92vw] rounded-[10px] border border-[var(--line-strong)] p-5" role="dialog" aria-modal="true" aria-label="Export">
        <div class="flex items-center justify-between mb-3">
          <h3 class="text-base">Export</h3>
          <button class="ghost sm" @click="showExport = false" aria-label="Close export dialog">Close</button>
        </div>
        <div class="space-y-2 mb-4" role="radiogroup" aria-label="Export preset">
          <label v-for="p in exportPresets" :key="p.id" class="chk !m-0 flex items-start gap-2 rounded-[8px] border border-[var(--line)] p-2.5 cursor-pointer" :class="{ '!border-[var(--accent)]': exportPreset === p.id }">
            <input type="radio" name="export-preset" :value="p.id" v-model="exportPreset" class="mt-0.5" />
            <span>
              <span class="block text-[13px] text-[var(--text)]">{{ p.label }}</span>
              <span class="block text-xs" style="color: var(--text-mute)">{{ p.hint }}</span>
            </span>
          </label>
        </div>
        <div v-if="S.job?.kind === 'render'" class="mb-4">
          <div class="text-xs mb-1" style="color: var(--text-mute)">{{ jobStage }}</div>
          <div class="bar"><i :style="{ width: jobProgress + '%' }"></i></div>
        </div>
        <div v-if="exportResult" class="card mb-4 text-sm">
          <div class="font-medium mb-1">Export ready</div>
          <div class="text-xs" style="color: var(--text-mute)">
            {{ exportResult.kind }}<span v-if="exportResult.width"> · {{ exportResult.width }}×{{ exportResult.height }}</span>
            <span v-if="exportResult.loudnessI != null"> · loudness {{ exportResult.loudnessI }} LUFS</span>
            <span v-if="exportResult.qcStatus"> · QC {{ String(exportResult.qcStatus).replace(/_/g, ' ') }}</span>
          </div>
          <div class="flex gap-2 mt-3">
            <a v-if="exportResult.path" class="mark sm" :href="`/media/${S.pid}/${exportResult.path}`" download>Download MP4</a>
            <a class="ghost sm" :href="`/api/projects/${S.pid}/bundle`" >Project bundle (.zip)</a>
          </div>
        </div>
        <div v-if="pastExports.length" class="mt-4">
          <h4 class="text-xs font-medium mb-2" style="color: var(--text-mute)">Past exports</h4>
          <div class="space-y-1">
            <div v-for="r in pastExports" :key="r.render_id" class="flex items-center gap-2 text-xs">
              <span>{{ r.kind }}</span>
              <span style="color: var(--text-mute)">{{ r.width }}×{{ r.height }} · rev {{ r.plan_revision ?? '—' }} · {{ fmtDate(r.created) }}</span>
              <span class="grow"></span>
              <a class="ghostbtn" :href="`/media/${S.pid}/${r.path}`" download>MP4</a>
            </div>
          </div>
        </div>
        <div class="flex gap-2 justify-end mt-4">
          <button class="ghost sm" @click="showExport = false">Cancel</button>
          <button class="mark sm" :disabled="!S.project || S.isBusy" @click="startExport" v-if="!exportResult">Start export</button>
        </div>
      </div>
    </div>

    <!-- Command palette -->
    <div v-if="showPalette" class="fixed inset-0 z-50 flex items-start justify-center pt-24" style="background: rgba(0,0,0,0.55)" @click.self="showPalette = false">
      <div class="glass-2 w-[520px] max-w-[92vw] rounded-[14px] border border-[var(--line-strong)] p-3" role="dialog" aria-modal="true" aria-label="Command palette">
        <input ref="paletteInput" v-model="paletteQuery" type="text" placeholder="Type a command…" class="input w-full" aria-label="Filter commands"
          @keydown.enter="runPalette(paletteFiltered[paletteIndex] || paletteFiltered[0])"
          @keydown.arrowdown.prevent="paletteIndex = Math.min(paletteFiltered.length - 1, paletteIndex + 1)"
          @keydown.arrowup.prevent="paletteIndex = Math.max(0, paletteIndex - 1)"
          @keydown.esc="showPalette = false" />
        <div class="mt-2 space-y-1 max-h-[320px] overflow-y-auto">
          <button v-for="(c, i) in paletteFiltered" :key="c.label" class="ghost sm w-full flex justify-between" :class="{ '!border-[var(--you)]': i === paletteIndex }" @click="runPalette(c)">
            <span>{{ c.label }}</span><span class="muted">{{ c.hint }}</span>
          </button>
          <div v-if="!paletteFiltered.length" class="empty text-xs">No matching commands</div>
        </div>
      </div>
    </div>

    <!-- Shortcut sheet -->
    <div v-if="showShortcuts" class="fixed inset-0 z-50 flex items-center justify-center" style="background: rgba(0,0,0,0.55)" @click.self="showShortcuts = false">
      <div class="glass-2 w-[440px] max-w-[92vw] rounded-[14px] border border-[var(--line-strong)] p-5" role="dialog" aria-modal="true" aria-label="Keyboard shortcuts">
        <div class="flex items-center justify-between mb-3">
          <h3 class="text-base">Keyboard shortcuts</h3>
          <button class="ghost sm" @click="showShortcuts = false">Close</button>
        </div>
        <table class="w-full text-sm">
          <tbody>
            <tr v-for="row in shortcutRows" :key="row[0]"><td class="mono py-1 pr-3 whitespace-nowrap" style="color: var(--you)">{{ row[0] }}</td><td class="py-1">{{ row[1] }}</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, watch, ref, nextTick } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { useStore } from '../store';
import { apiSystem } from '../api';
import { Player } from '../player';
import { bus } from '../bus';
import { fmtT as formatTime, toast, layoutPlan, placedAt, captionGroupsFor, jobStageSteps } from '../utils';
import { Play, Pause, SkipBack, SkipForward, ChevronLeft, ChevronRight, Undo2, Redo2, PanelLeft, PanelRight, PanelLeftOpen, PanelRightOpen, Pencil, Volume2, Maximize, Frame, X, FolderOpen, FileText, MessageSquare, SlidersHorizontal, Clapperboard } from '@lucide/vue';
import { previewAudioUnlock, previewAudioSchedule, previewAudioStopAll, previewAudioSetVolume } from '../previewAudio';

import { Cmd } from '../commands';
import CutCraftMark from '../components/brand/CutCraftMark.vue';
import MediaPanel from '../components/MediaPanel.vue';
import StoryPanel from '../components/StoryPanel.vue';
import SoundsPanel from '../components/SoundsPanel.vue';
import TranscriptPanel from '../components/TranscriptPanel.vue';
import InspectorClip from '../components/InspectorClip.vue';
import InspectorSound from '../components/InspectorSound.vue';
import InspectorOverlay from '../components/InspectorOverlay.vue';
import InspectorCaptions from '../components/InspectorCaptions.vue';
import InspectorProject from '../components/InspectorProject.vue';
import TreatmentPanel from '../components/TreatmentPanel.vue';
import VersionsPanel from '../components/VersionsPanel.vue';
import TimelineCanvas from '../components/TimelineCanvas.vue';
import LoadingRibbon from '../components/LoadingRibbon.vue';
import HeroMark from '../components/HeroMark.vue';
import DirectView from './DirectView.vue';
import QueueView from './QueueView.vue';

const store = useStore();
const S = store;

const panels = {
  media: MediaPanel,
  transcript: TranscriptPanel,
  story: StoryPanel,
  sounds: SoundsPanel,
};
const tabs: [('media' | 'transcript' | 'story' | 'sounds'), string][] = [
  ['media', 'Media'],
  ['transcript', 'Transcript'],
  ['story', 'Story'],
  ['sounds', 'Sounds'],
];
const inspectors = {
  clip: InspectorClip,
  sound: InspectorSound,
  overlay: InspectorOverlay,
  captions: InspectorCaptions,
  project: InspectorProject,
  treatment: TreatmentPanel,
  versions: VersionsPanel,
};

const currentTabComponent = computed(() => panels[S.tab] || MediaPanel);
const currentInspector = computed(() => {
  const sel = S.sel;
  if (!sel) return InspectorProject;
  switch (sel.type) {
    case 'clip': return InspectorClip;
    case 'sound': return InspectorSound;
    case 'overlay': return InspectorOverlay;
    case 'captions': return InspectorCaptions;
    default: return InspectorProject;
  }
});

const rightTabs: [('inspector' | 'direct' | 'queue' | 'treatment' | 'versions'), string][] = [
  ['inspector', 'Inspect'],
  ['direct', 'Direct'],
  ['queue', 'Run'],
  ['treatment', 'Style'],
  ['versions', 'History'],
];

// Computed
const latestRender = computed(() => {
  const previews = (S.project?.renders || []).filter((r: any) => r.kind === 'preview');
  if (!previews.length) return null;
  return [...previews].sort((a: any, b: any) => (b.plan_revision ?? 0) - (a.plan_revision ?? 0))[0];
});

const renderUrl = computed(() => {
  const r = latestRender.value;
  return r ? `/media/${S.pid}/${r.path}` : '';
});

const jobActive = computed(() => !!S.job && ['render', 'analyze', 'generate', 'revise', 'instruct'].includes(S.job.kind));
const jobStage = computed(() => S.job ? `${S.job.kind}: ${S.job.stage || 'queued'}` : '');
const jobProgress = computed(() => S.job ? Math.round((S.job.progress || 0) * 100) : 0);
const jobSteps = computed(() => (S.job ? jobStageSteps(S.job.kind || '', S.job.stage || '') : []));
const jobPillText = computed(() => {
  const cur = jobSteps.value.find((s) => s.state === 'on');
  const byKind: Record<string, string> = { render: 'Rendering', analyze: 'Analyzing', generate: 'Generating', revise: 'Revising', instruct: 'Interpreting' };
  const label = cur ? cur.label : byKind[S.job?.kind || ''] || 'Working';
  return `${label}…${jobElapsedLabel.value}`;
});
async function cancelCurrentJob() {
  const jid = (S.job as any)?.id;
  if (!jid) return;
  try {
    await store.cancelJob(jid);
    toast('Cancelling job…');
  } catch (e: any) {
    toast(e?.message || 'Cancel failed', true);
  }
}

/* sliding pill for the Live/Rendered segment (Motion Lab 04) */
const segPill = ref({ left: 0, width: 0, opacity: 0 });
function placeSegPill() {
  const btn = document.getElementById(S.view === 'live' ? 'vLive' : 'vRend') as HTMLElement | null;
  if (!btn || !btn.offsetWidth) return;
  segPill.value = { left: btn.offsetLeft, width: btn.offsetWidth, opacity: 1 };
}
watch(() => S.view, () => nextTick(placeSegPill));

// Elapsed time on the current job (#12): long stages (ASR, colour, the LLM
// story call) legitimately hold one fraction for minutes — say so instead of
// looking hung. Reset per job id; ticks once a second while a job is active.
const jobElapsed = ref(0);
let jobElapsedTimer: ReturnType<typeof setInterval> | undefined;
watch(() => S.job?.id, (id) => {
  if (jobElapsedTimer) { clearInterval(jobElapsedTimer); jobElapsedTimer = undefined; }
  jobElapsed.value = 0;
  if (id) jobElapsedTimer = setInterval(() => { jobElapsed.value += 1; }, 1000);
});
onUnmounted(() => { if (jobElapsedTimer) clearInterval(jobElapsedTimer); });
const jobElapsedLabel = computed(() => {
  const s = jobElapsed.value;
  if (s < 5) return '';
  return s < 60 ? ` · ${s}s` : ` · ${Math.floor(s / 60)}m ${String(s % 60).padStart(2, '0')}s`;
});

const aspect = computed(() => {
  const p = S.pd?.plan?.profile || S.project?.profile;
  return p?.width && p?.height ? p.width / p.height : 9 / 16;
});

const stageStyle = computed(() => {
  const p = S.pd?.plan?.profile || S.project?.profile;
  const w = p?.width || 9;
  const h = p?.height || 16;
  const ar = `${w} / ${h}`;
  // Container-relative in both orientations: height-driven for portrait,
  // width-driven for landscape; the other axis clamps to the wrap (phones included).
  return w < h
    ? { aspectRatio: ar, height: '100%', maxWidth: '100%', maxHeight: '100%' }
    : { aspectRatio: ar, width: '100%', maxWidth: '100%', maxHeight: '100%' };
});

const hasFootage = computed(() => (S.project?.assets || []).some((a: any) => a.role === 'footage'));
const stageAspectLabel = computed(() => {
  const p = S.pd?.plan?.profile || S.project?.profile;
  if (p?.width && p?.height) {
    const g = (a: number, b: number): number => (b === 0 ? a : g(b, a % b));
    const d = g(p.width, p.height);
    return `${p.width / d}:${p.height / d}`;
  }
  return '9:16 (vertical short)';
});

const viewNote = computed(() => {
  const p = S.pd?.plan || null;
  const r = latestRender.value;
  if (S.view === 'live') return 'Instant, approximate: no transitions, voice effects or blurred backdrop.';
  if (!r) return '';
  if (p && r.plan_revision !== p.revision) return 'Out of date - render the preview again to see your latest changes.';
  return 'Exact render (same engine as the final file).';
});

const savedStatus = computed(() => {
  const h = S.pd?.history;
  if (!h || !(h as any).entries) return S.project ? 'Saved automatically' : '';
  const ent = (h as any).entries[(h as any).cursor];
  if (ent) return `All changes saved ${new Date(ent.ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
  return 'Saved automatically';
});

// Actions
function goHome() {
  router.push('/');
}

const editingName = ref(false);
const renameDraft = ref('');

function startRename() {
  renameDraft.value = S.project?.name || '';
  editingName.value = true;
}

async function saveRename() {
  if (!editingName.value) return;
  editingName.value = false;
  const name = renameDraft.value.trim();
  if (!name || name === S.project?.name) return;
  try {
    await store.renameProject(name);
    toast('Project renamed');
  } catch (e: any) {
    toast(e?.message || 'Rename failed', true);
  }
}

const canUndo = computed(() => {
  const h: any = S.pd?.history;
  return !!h?.entries?.length && (h.cursor ?? 0) > 0;
});
const canRedo = computed(() => {
  const h: any = S.pd?.history;
  return !!h?.entries?.length && (h.cursor ?? 0) < h.entries.length - 1;
});

function fitZoom() {
  const sc = document.getElementById('tlScroll');
  if (!sc) return;
  const tot = Player.total || 1;
  S.setPps(((sc.clientWidth - 98 - 40) * 1000) / (tot + 1500));
  sc.scrollLeft = 0;
}

const pencilMode = ref(false);
const rangeStart = ref<number | null>(null);
const rangeEnd = ref<number | null>(null);
const showPalette = ref(false);
const showShortcuts = ref(false);
const paletteQuery = ref('');
const paletteIndex = ref(0);
const paletteInput = ref<HTMLInputElement | null>(null);

const showExport = ref(false);
const exportPreset = ref('final');
const exportPresets = computed(() => {
  const prof = (S.pd?.plan?.profile || S.project?.profile) as any;
  const dims = prof?.width && prof?.height ? `${prof.width}×${prof.height}` : 'project size';
  return [
    { id: 'final', label: 'Final — project spec', hint: `Matched to your project profile (${dims})` },
    { id: 'shorts', label: 'Vertical 9:16 — Shorts · Reels · TikTok', hint: `${dims} · high quality, same master for all three` },
    { id: 'long_form', label: 'Long form (16:9)', hint: 'Horizontal, high quality' },
  ];
});
const exportResult = ref<any>(null);

const pastExports = computed(() =>
  [...(S.project?.renders || [])].sort((a: any, b: any) => (b.created || 0) - (a.created || 0)).slice(0, 5),
);
function fmtDate(ts: number | null | undefined) {
  if (!ts) return '';
  const d = new Date(ts * 1000);
  return `${d.toLocaleDateString([], { month: 'short', day: 'numeric' })} · ${d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
}

const shortcutRows: [string, string][] = [
  ['Space / K', 'Play / pause'],
  ['← → (Shift: ±1s)', 'Step one frame'],
  ['J / L', 'Back / forward 1 second'],
  ['Home / End', 'Start / end'],
  ['I / O / Enter', 'Set range in/out, add grease-pencil mark'],
  ['G', 'Grease pencil on/off'],
  ['S / D / M / Delete', 'Split · Duplicate (Ctrl+D) · Mute · Delete'],
  ['Ctrl/⌘+Z, Ctrl+Y', 'Undo / redo'],
  ['+ / − / N', 'Zoom in / out · Snap'],
  ['Ctrl/⌘+K', 'Command palette'],
  ['?', 'This shortcut sheet'],
  ['Esc', 'Cancel drag · close dialog · clear selection'],
];

const paletteActions = computed(() => [
  { label: Player.playing ? 'Pause' : 'Play', hint: 'Space', run: () => togglePlay() },
  { label: 'Split at playhead', hint: 'S', run: () => Cmd.split() },
  { label: 'Duplicate clip', hint: 'Ctrl+D', run: () => Cmd.duplicate() },
  { label: 'Mute selection', hint: 'M', run: () => Cmd.toggleMute() },
  { label: 'Delete selection', hint: 'Del', run: () => Cmd.remove() },
  { label: 'Undo', hint: 'Ctrl+Z', run: () => store.undo() },
  { label: 'Redo', hint: 'Ctrl+Y', run: () => store.redo() },
  { label: 'Toggle grease pencil', hint: 'G', run: () => { pencilMode.value = !pencilMode.value; } },
  { label: 'Toggle snap', hint: 'N', run: () => { S.snap = !S.snap; } },
  { label: 'Fit timeline', hint: '', run: () => fitZoom() },
  { label: 'Export…', hint: '', run: () => { showExport.value = true; } },
  { label: 'Go to Media tab', hint: '', run: () => { S.tab = 'media'; } },
  { label: 'Go to Transcript tab', hint: '', run: () => { S.tab = 'transcript'; } },
  { label: 'Go to Story tab', hint: '', run: () => { S.tab = 'story'; } },
  { label: 'Go to Sounds tab', hint: '', run: () => { S.tab = 'sounds'; } },
  { label: 'Open Direct tab', hint: '', run: () => { S.ui.inspectorTab = 'direct'; } },
  { label: 'Open Run tab', hint: '', run: () => { S.ui.inspectorTab = 'queue'; } },
  { label: 'Open Style tab', hint: '', run: () => { S.ui.inspectorTab = 'treatment'; } },
  { label: 'Open History tab', hint: '', run: () => { S.ui.inspectorTab = 'versions'; } },
  { label: 'Show keyboard shortcuts', hint: '?', run: () => { showShortcuts.value = true; } },
]);
const paletteFiltered = computed(() => {
  const q = paletteQuery.value.trim().toLowerCase();
  if (!q) return paletteActions.value;
  return paletteActions.value.filter((a) => a.label.toLowerCase().includes(q));
});
function runPalette(a: any) {
  showPalette.value = false;
  paletteQuery.value = '';
  paletteIndex.value = 0;
  a?.run?.();
}
watch(showPalette, (v) => {
  if (v) {
    paletteQuery.value = '';
    paletteIndex.value = 0;
    nextTick(() => paletteInput.value?.focus());
  }
});

async function startRender(kind: 'preview' | 'final', platform?: string | null) {
  if (!S.pid) return;
  try {
    const r = (await store.startRender(kind, undefined, undefined, platform ?? null)) as any;
    if (!r?.job) return;
    pollJob(r.job);
  } catch (e: any) {
    toast(e.message, true);
  }
}

// --- Relay strip: live agent run above the timeline (spec §6.2) ---
const relayRun = ref<any>(null);
const relayTasks = ref<any[]>([]);
let relayTimer: ReturnType<typeof setInterval> | undefined;
const RUN_TERMINAL = ['completed', 'failed', 'cancelled'];

function stationClass(status: string) {
  if (status === 'done' || status === 'completed') return 'done';
  if (status === 'failed' || status === 'cancelled') return 'failed';
  if (status === 'running' || status === 'planning' || status === 'qa') return 'running';
  return 'skipped';
}

async function refreshRelay() {
  if (!S.pid) { relayRun.value = null; relayTasks.value = []; return; }
  try {
    const runs: any[] = await S.getProjectRuns();
    const active = (runs || []).find((r: any) => !RUN_TERMINAL.includes(r.status));
    if (!active) { relayRun.value = null; relayTasks.value = []; return; }
    const snap: any = await S.getRun(active.id);
    relayRun.value = snap?.run || active;
    relayTasks.value = snap?.tasks || [];
  } catch { /* run system unavailable (no engine) — strip stays hidden */ }
}

async function relayControl(action: 'pause' | 'resume' | 'cancel') {
  const rid = relayRun.value?.id;
  if (!rid) return;
  try {
    await store.runControl(rid, action);
    await refreshRelay();
  } catch (e: any) {
    toast(e?.message || 'Run control failed', true);
  }
}

function startExport() {
  exportResult.value = null;
  startRender('final', exportPreset.value === 'final' ? null : exportPreset.value);
}

async function pollJob(id: string) {
  try {
    const j: any = await store.trackJob({ id });
    if (!j) return;
    if (j.status !== 'done' && j.status !== 'completed') {
      toast(j.message || 'Job stopped', true);
      return;
    }
    if (j.kind === 'render') {
      const q = j.result?.qc;
      const man = j.result?.render;
      const kindR = man?.kind;
      if (kindR === 'preview') S.view = 'rendered';
      if (man) {
        exportResult.value = {
          path: man.path || man.formats?.mp4?.path || null,
          kind: man.kind,
          width: man.width,
          height: man.height,
          qcStatus: q?.status || null,
          loudnessI: man.loudness?.measured?.input_i ?? null,
        };
      }
      toast(`${kindR === 'preview' ? 'Preview ready' : 'Final file ready'} - quality check: ${(q?.status || '').replace(/_/g, ' ')}`);
    }
  } catch (e: any) {
    toast(e?.message || 'Job failed', true);
  }
}

let splitterReady = false;
function initSplitter() {
  if (splitterReady) return;
  splitterReady = true;
  try {
    const saved = localStorage.getItem('cc_tlh');
    if (saved) document.documentElement.style.setProperty('--tlh', saved + 'px');
  } catch { /* storage unavailable */ }
  const sp = document.getElementById('splitter');
  if (!sp) return;
  sp.addEventListener('pointerdown', (e) => {
    const y0 = e.clientY;
    const tl = document.getElementById('timeline');
    const h0 = tl ? tl.getBoundingClientRect().height : 200;
    const onMove = (ev: PointerEvent) => {
      const h = Math.max(190, Math.min(h0 - (ev.clientY - y0), window.innerHeight * 0.7));
      document.documentElement.style.setProperty('--tlh', h + 'px');
    };
    const onUp = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      if (tl) { try { localStorage.setItem('cc_tlh', String(Math.round(tl.getBoundingClientRect().height))); } catch {} }
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
  });
}

// --- Panel sizes / collapse (persisted; spec §9) ---
const loadNum = (k: string, d: number) => {
  try { const v = Number(localStorage.getItem(k)); return Number.isFinite(v) && v > 0 ? Math.max(240, Math.min(420, v)) : d; } catch { return d; }
};
const loadBool = (k: string) => { try { return localStorage.getItem(k) === '1'; } catch { return false; } };
const leftW = ref(loadNum('cc_left_w', 300));
const rightW = ref(loadNum('cc_right_w', 340));
const leftCollapsed = ref(loadBool('cc_left_c'));
const rightCollapsed = ref(loadBool('cc_right_c'));

function persistPanels() {
  try {
    localStorage.setItem('cc_left_w', String(leftW.value));
    localStorage.setItem('cc_right_w', String(rightW.value));
    localStorage.setItem('cc_left_c', leftCollapsed.value ? '1' : '0');
    localStorage.setItem('cc_right_c', rightCollapsed.value ? '1' : '0');
  } catch { /* storage unavailable */ }
}
function toggleLeft() { leftCollapsed.value = !leftCollapsed.value; persistPanels(); }
function toggleRight() { rightCollapsed.value = !rightCollapsed.value; persistPanels(); }
const mobileSheet = ref<'left' | 'right' | null>(null);
function openSheet(side: 'left' | 'right') {
  document.body.classList.remove('ui-left-open', 'ui-right-open');
  document.body.classList.add(side === 'left' ? 'ui-left-open' : 'ui-right-open');
  mobileSheet.value = side;
}
function closeSheets() {
  document.body.classList.remove('ui-left-open', 'ui-right-open');
  mobileSheet.value = null;
}
function toggleDrawer(side: 'left' | 'right') {
  const cls = side === 'left' ? 'ui-left-open' : 'ui-right-open';
  const open = document.body.classList.toggle(cls);
  if (open) {
    document.body.classList.remove(side === 'left' ? 'ui-right-open' : 'ui-left-open');
    mobileSheet.value = side;
  } else if (mobileSheet.value === side) {
    mobileSheet.value = null;
  }
}
/* Phone sheets: drag the tab header down to dismiss (threshold 90px, else snap back). */
function sheetDragStart(e: PointerEvent, side: 'left' | 'right') {
  if (window.innerWidth >= 720) return;
  const el = document.getElementById(side);
  if (!el) return;
  const y0 = e.clientY;
  let dy = 0;
  let dragging = false;
  const move = (ev: PointerEvent) => {
    dy = Math.max(0, ev.clientY - y0);
    if (dy > 8) {
      dragging = true;
      el.style.transform = `translateY(${dy}px)`;
    }
  };
  const up = () => {
    removeEventListener('pointermove', move);
    el.style.transform = '';
    if (dragging && dy > 90) closeSheets();
  };
  addEventListener('pointermove', move);
  addEventListener('pointerup', up, { once: true });
}

function tabAction(which: string) {
  if (which === 'media' || which === 'transcript') {
    const wasActive = mobileSheet.value === 'left' && S.tab === which;
    S.tab = which as any;
    if (wasActive) { closeSheets(); return; }
    openSheet('left');
  } else {
    const wasActive = mobileSheet.value === 'right' && S.ui.inspectorTab === which;
    S.ui.inspectorTab = which as any;
    if (wasActive) { closeSheets(); return; }
    openSheet('right');
  }
}

function startResize(side: 'left' | 'right', downEv: PointerEvent) {
  const x0 = downEv.clientX;
  const w0 = side === 'left' ? leftW.value : rightW.value;
  const onMove = (ev: PointerEvent) => {
    const d = ev.clientX - x0;
    const v = Math.max(240, Math.min(420, side === 'left' ? w0 + d : w0 - d));
    if (side === 'left') leftW.value = v; else rightW.value = v;
  };
  const onUp = () => {
    window.removeEventListener('pointermove', onMove);
    window.removeEventListener('pointerup', onUp);
    persistPanels();
  };
  window.addEventListener('pointermove', onMove);
  window.addEventListener('pointerup', onUp);
}

function onKeyDown(e: KeyboardEvent) {
    const target = e.target as HTMLElement;
    const typing = ['TEXTAREA', 'SELECT'].includes(target.tagName) || (target.tagName === 'INPUT' && !['range', 'checkbox'].includes((target as HTMLInputElement).type));
    if (typing) return;
    const k = e.key.toLowerCase();
    const ctrl = e.ctrlKey || e.metaKey;
    if (ctrl && k === 'k') { e.preventDefault(); showPalette.value = !showPalette.value; return; }
    // Dialogs open: single-key shortcuts are suspended; Esc closes.
    if (showExport.value || showShortcuts.value || showPalette.value) {
      if (k === 'escape') { e.preventDefault(); showExport.value = false; showShortcuts.value = false; showPalette.value = false; }
      return;
    }
    if (k === ' ' || k === 'k') { e.preventDefault(); togglePlay(); }
    else if (ctrl && k === 'z' && !e.shiftKey) { e.preventDefault(); store.undo(); }
    else if (ctrl && (k === 'y' || (k === 'z' && e.shiftKey))) { e.preventDefault(); store.redo(); }
    else if (ctrl && k === 'd') { e.preventDefault(); Cmd.duplicate(); }
    else if (k === 'arrowleft') { e.preventDefault(); Player.seek(Player.t - (e.shiftKey ? 1000 : 1000 / (S.pd?.plan?.profile?.fps || 30))); }
    else if (k === 'arrowright') { e.preventDefault(); Player.seek(Player.t + (e.shiftKey ? 1000 : 1000 / (S.pd?.plan?.profile?.fps || 30))); }
    else if (k === 'home') { e.preventDefault(); Player.seek(0); }
    else if (k === 'end') { e.preventDefault(); Player.seek(Player.total); }
    else if (k === 'j') { e.preventDefault(); Player.seek(Player.t - 1000); }
    else if (k === 'l') { e.preventDefault(); Player.seek(Player.t + 1000); }
    else if (k === 's' && !ctrl) { e.preventDefault(); Cmd.split(); }
    else if (k === 'm' && !ctrl) { e.preventDefault(); Cmd.toggleMute(); }
    else if (k === 'delete' || k === 'backspace') { e.preventDefault(); Cmd.remove(); }
    else if (k === 'g') { e.preventDefault(); pencilMode.value = !pencilMode.value; }
    else if (k === 'i') { e.preventDefault(); rangeStart.value = Player.t; if (rangeEnd.value == null || rangeEnd.value < rangeStart.value) rangeEnd.value = Player.t; }
    else if (k === 'o') { e.preventDefault(); rangeEnd.value = Player.t; if (rangeStart.value == null || rangeStart.value > rangeEnd.value) rangeStart.value = Player.t; }
    else if (k === 'enter') {
      if (rangeStart.value != null && rangeEnd.value != null && rangeEnd.value > rangeStart.value) {
        e.preventDefault();
        const s = Math.min(rangeStart.value, rangeEnd.value);
        const en = Math.max(rangeStart.value, rangeEnd.value);
        S.addMark({ kind: 'time_range', start_ms: s, end_ms: en, label: `${S.marks.length + 1} · ${formatTime(s)}–${formatTime(en)}` });
        rangeStart.value = null;
        rangeEnd.value = null;
      }
    }
    else if (k === 'n') { e.preventDefault(); S.snap = !S.snap; }
    else if (k === '=' || k === '+') { e.preventDefault(); S.setPps(S.pps * 1.25); }
    else if (k === '-' || k === '_') { e.preventDefault(); S.setPps(S.pps / 1.25); }
    else if (k === '?') { e.preventDefault(); showShortcuts.value = true; }
    else if (k === 'escape') { e.preventDefault(); if (pencilMode.value) pencilMode.value = false; else S.setSel(null); }
}

function initKeys() {
  window.addEventListener('keydown', onKeyDown);
}

// --- Monitor playback (Phase 3) ---
// Drives the stacked <video> elements from Player time: the live view follows
// the laid-out clips (src + speed), the rendered view follows the preview file.
// Caption/overlay layers are rebuilt per frame from plan data (DOM API only, no innerHTML of user text).
const placedClips = computed(() => {
  const p = S.pd?.plan;
  return p?.clips?.length ? layoutPlan(p) : [];
});
const assetById = computed(() => Object.fromEntries((S.project?.assets || []).map((a: any) => [a.asset_id, a])));

const captionGroups = computed(() =>
  captionGroupsFor(placedClips.value, S.analysis?.transcripts, S.pd?.plan?.captions?.max_words || 4),
);
watch(captionGroups, (g) => Player.setGroups(g), { immediate: true });

const currentAssetProxyMissing = computed(() => {
  if (!placedClips.value.length) return false;
  const it = placedAt(placedClips.value, Player.t);
  const a = it ? assetById.value[it.clip.asset_id] : null;
  return !!a && !a.proxy_path;
});

const vid = (id: string) => document.getElementById(id) as HTMLVideoElement | null;
const mediaUrl = (rel?: string | null) => (rel && S.pid ? `/media/${S.pid}/${rel}` : '');

function clipSrc(it: any): string {
  const a = assetById.value[it.clip.asset_id];
  // Only proxies are servable (assets/originals/ is deliberately not in the backend
  // SERVED whitelist); without a proxy the stage shows the build-preview note instead.
  // av_offset_ms (separate-track extraction offset) is ignored for the same reason.
  return a?.proxy_path ? mediaUrl(a.proxy_path) : '';
}

let lastSeekAt = 0;
function syncVideo(v: HTMLVideoElement, srcMs: number, rate: number) {
  const target = srcMs / 1000;
  if (Math.abs(v.playbackRate - rate) > 0.01) v.playbackRate = rate;
  const drift = Math.abs(v.currentTime - target);
  const now = performance.now();
  // While playing, the element is the master clock (see playbackLoop): only
  // hard-resync on large drift, throttled, and never while a seek is in flight.
  // Seeking on small drift every frame caused 2-3 seeks/sec and a frozen picture.
  const shouldSeek = Player.playing
    ? drift > 1.5 && now - lastSeekAt > 800
    : drift > 0.08;
  if (shouldSeek && !v.seeking) {
    lastSeekAt = now;
    try { v.currentTime = target; } catch { /* seek before metadata loads */ }
  }
  if (Player.playing && v.paused && !v.seeking) v.play().catch(() => { /* autoplay policy / no src yet */ });
  if (!Player.playing && !v.paused) v.pause();
}

function pauseAllVideos() {
  for (const id of ['vA', 'vB', 'vR']) {
    const v = vid(id);
    if (v && !v.paused) v.pause();
  }
}

let lastAppliedVolume = -1;
function syncMonitor() {
  const vA = vid('vA');
  const vB = vid('vB');
  const vR = vid('vR');
  if (Player.volume !== lastAppliedVolume) {
    lastAppliedVolume = Player.volume;
    for (const v of [vA, vB, vR]) if (v) v.volume = Player.volume;
    previewAudioSetVolume(Player.volume);
  }
  if (S.view === 'rendered' && latestRender.value && vR) {
    const src = mediaUrl(latestRender.value.path);
    if (src) {
      if (vR.dataset.src !== src) { vR.dataset.src = src; vR.src = src; }
      vR.classList.add('on'); vA?.classList.remove('on'); vB?.classList.remove('on');
      if (vA && !vA.paused) vA.pause();
      if (vB && !vB.paused) vB.pause();
      syncVideo(vR, Player.t, 1);
    }
  } else if ((vA || vB) && placedClips.value.length) {
    const it = placedAt(placedClips.value, Player.t);
    const src = it ? clipSrc(it) : '';
    if (it && src) {
      // Two-video buffering: alternate elements per clip index; preload the next
      // clip into the hidden element so cuts do not flash black.
      const target = it.i % 2 === 0 ? vA : vB;
      const other = it.i % 2 === 0 ? vB : vA;
      if (target) {
        const expectedMs = it.clip.src_in_ms + (Player.t - it.start) * it.clip.speed;
        if (target.dataset.src !== src) {
          target.dataset.src = src; target.src = src;
          try { target.currentTime = expectedMs / 1000; } catch { /* applies once metadata loads */ }
        }
        target.classList.add('on'); other?.classList.remove('on'); vR?.classList.remove('on');
        if (other && !other.paused) other.pause();
        if (vR && !vR.paused) vR.pause();
        syncVideo(target, expectedMs, it.clip.speed);
      }
      const next = placedClips.value[it.i + 1];
      if (next && other) {
        const nsrc = clipSrc(next);
        if (nsrc && other.dataset.src !== nsrc) { other.dataset.src = nsrc; other.src = nsrc; }
      }
    }
  }

  const capLayer = document.getElementById('capLayer');
  if (capLayer) {
    const cfg = S.pd?.plan?.captions;
    // Rendered previews already have captions burned in — don't double-render the live layer on top.
    const g = S.view !== 'rendered' && cfg?.enabled !== false ? captionGroups.value.find((x: any) => Player.t >= x.s && Player.t < x.e) : null;
    const activeIdx = g ? g.words.findIndex((w: any) => Player.t >= w.s && Player.t < w.e) : -1;
    const capKey = g ? `${g.s}:${g.e}:${activeIdx}:${Math.round(capLayer.clientWidth / 120)}` : '';
    if (capKey !== lastCapKey) {
      lastCapKey = capKey;
      capLayer.replaceChildren();
      if (g) {
        const scale = Math.max(0.2, capLayer.clientWidth / 1080);
        const box = document.createElement('div');
        box.style.cssText = 'position:absolute;left:50%;transform:translateX(-50%);bottom:8%;text-align:center;max-width:86%';
        for (const w of g.words) {
          const span = document.createElement('span');
          span.textContent = w.text + ' ';
          const active = Player.t >= w.s && Player.t < w.e;
          span.style.cssText = `font-family:var(--font-ui);font-weight:${w.emphasis ? '800' : '700'};font-size:${Math.max(11, Math.round((cfg?.size || 84) * scale))}px;color:${active ? (cfg?.highlight || 'var(--you)') : (cfg?.color || 'var(--text)')};text-shadow:0 2px 8px rgba(0,0,0,.85)`;
          box.appendChild(span);
        }
        capLayer.appendChild(box);
      }
    }
  }

  const ovLayer = document.getElementById('ovLayer');
  if (ovLayer) {
    const o = (S.pd?.plan?.overlays || []).find((x: any) => Player.t >= x.start_ms && Player.t < x.end_ms);
    const ovKey = o?.id || '';
    if (ovKey !== lastOvKey) {
      lastOvKey = ovKey;
      ovLayer.replaceChildren();
      if (o?.text) {
        const d = document.createElement('div');
        d.textContent = o.text;
        d.style.cssText = 'position:absolute;left:50%;transform:translateX(-50%);top:7%;font-weight:700;font-size:22px;color:var(--text);text-shadow:0 2px 8px rgba(0,0,0,.85);max-width:86%';
        ovLayer.appendChild(d);
      }
    }
  }
}

let lastCapKey = '';
let lastOvKey = '';

// --- live-preview bed/SFX mixing (#17) ---
// Reschedule only on play-start, playhead jumps (seek/scrub/swap), or mix changes;
// during steady playback the WebAudio sources run on their own clocks.
let audioWasPlaying = false;
let audioLastT = 0;
let audioLastWall = 0;
let audioSig = '';

function previewMixSig(): string {
  const plan = S.pd?.plan;
  if (!plan) return '';
  const au = plan.audio || {};
  const sounds = (plan.sounds || []).map((s: any) => [s.id, s.asset_id, s.start_ms, s.src_in_ms, s.duration_ms, s.gain_db, s.muted ? 1 : 0, s.loop ? 1 : 0].join(':'));
  return [au.music_asset_id || '', au.music_gain_db ?? '', au.music_src_in_ms ?? '', ...sounds].join('|');
}

function buildPreviewMix() {
  const plan = S.pd?.plan;
  if (!plan) return null;
  const au = plan.audio || {};
  const urlOf = (aid?: string | null) => {
    const a = aid ? assetById.value[aid] : null;
    return a?.relative_path ? mediaUrl(a.relative_path) : null;
  };
  const sounds = (plan.sounds || [])
    .filter((s: any) => !s.muted && urlOf(s.asset_id))
    .map((s: any) => ({ url: urlOf(s.asset_id) as string, startMs: s.start_ms, srcInMs: s.src_in_ms, durationMs: s.duration_ms, gainDb: s.gain_db, muted: s.muted, loop: s.loop }));
  return { musicUrl: urlOf(au.music_asset_id), musicGainDb: au.music_gain_db, musicSrcInMs: au.music_src_in_ms, sounds };
}

function syncPreviewAudio(ts: number) {
  const playing = Player.playing && S.view !== 'rendered';
  if (!playing) {
    if (audioWasPlaying) previewAudioStopAll();
    audioWasPlaying = false;
    audioSig = '';
    return;
  }
  const sig = previewMixSig();
  const expected = audioWasPlaying ? audioLastT + (ts - audioLastWall) : Player.t;
  const jumped = Math.abs(Player.t - expected) > 350;
  if (!audioWasPlaying || jumped || sig !== audioSig) {
    const mix = buildPreviewMix();
    if (mix) previewAudioSchedule(mix, Player.t, Player.total);
    audioSig = sig;
  }
  audioWasPlaying = true;
  audioLastT = Player.t;
  audioLastWall = ts;
}

function togglePlay() {
  previewAudioUnlock();
  Player.toggle();
}

const showSafe = ref(false);
function onVolumeInput(e: Event) {
  Player.setVolume(Number((e.target as HTMLInputElement).value));
}
function toggleFullscreen() {
  const el = document.getElementById('stageWrap');
  if (!el) return;
  if (document.fullscreenElement) void document.exitFullscreen().catch(() => { /* noop */ });
  else void el.requestFullscreen?.().catch(() => { /* unsupported */ });
}

let rafId = 0;
function playbackLoop(ts: number) {
  rafId = requestAnimationFrame(playbackLoop);
  if (Player.playing) {
    // The active <video> element is the master clock while playing: Player.t
    // follows the element, never the other way round. Advancing Player.t by
    // rAF dt fought the element clock and caused constant corrective seeks
    // (2-3/sec), which froze the picture while audio/timecode marched on.
    let nt: number | null = null;
    if (S.view === 'rendered' && latestRender.value) {
      const vR = vid('vR');
      if (vR && !vR.paused && vR.readyState >= 2) nt = vR.currentTime * 1000;
    } else if (placedClips.value.length) {
      const it = placedAt(placedClips.value, Player.t);
      const el = it ? vid(it.i % 2 === 0 ? 'vA' : 'vB') : null;
      if (it && el && !el.paused && el.readyState >= 2) {
        nt = it.start + (el.currentTime * 1000 - it.clip.src_in_ms) / it.clip.speed;
      }
    }
    if (nt != null && Number.isFinite(nt)) {
      if (Player.total > 0 && nt >= Player.total) {
        Player.setTime(Player.total);
        Player.toggle();
        pauseAllVideos();
      } else {
        Player.setTime(Math.max(0, Math.min(nt, Player.total || nt)));
      }
    }
  }
  syncPreviewAudio(ts);
  syncMonitor();
}

const route = useRoute();
const router = useRouter();
let unsubTreatment: (() => void) | undefined;

onMounted(async () => {
  initSplitter();
  initKeys();
  rafId = requestAnimationFrame(playbackLoop);
  unsubTreatment = bus.on('open:treatment', () => { S.ui.inspectorTab = 'treatment'; });
  const pid = route?.params?.pid as string | undefined;
  if (pid && pid !== S.pid) S.pid = pid;
  if (pid) {
    try {
      await S.loadProject(pid);
    } catch (e: any) {
      toast(e?.message || 'Failed to load project', true);
    }
  }
  if (!S.system) {
    try {
      S.system = await apiSystem();
    } catch {
      // system chips stay hidden if the endpoint is unavailable
    }
  }
  // Phones start fitted to the whole timeline (U6: 36px/s default shows ~11s on a phone).
  if (window.innerWidth < 720) fitZoom();
  refreshRelay();
  relayTimer = setInterval(refreshRelay, 2000);
  placeSegPill();
  addEventListener('resize', placeSegPill);
  // Resume tracking an unfinished job from before a refresh/navigation.
  try {
    const jobs: any[] = await S.getProjectJobs();
    const active = (jobs || []).find((j: any) => ['queued', 'running'].includes(j.status));
    if (active?.id) pollJob(active.id);
  } catch { /* no job to resume */ }
});

onUnmounted(() => {
  window.removeEventListener('keydown', onKeyDown);
  removeEventListener('resize', placeSegPill);
  if (relayTimer) clearInterval(relayTimer);
  unsubTreatment?.();
  cancelAnimationFrame(rafId);
  pauseAllVideos();
});
</script>

<style scoped>
.station { width: 9px; height: 9px; border-radius: 999px; background: var(--line-strong); flex-shrink: 0; display: inline-block; }
.station.running { background: var(--agent); box-shadow: 0 0 0 3px rgba(98, 199, 217, 0.25); }
.station.done { background: var(--ok); }
.station.failed { background: var(--danger); }
.station.skipped { background: var(--text-faint); }
.relay-line { width: 18px; height: 2px; background: var(--line-strong); flex-shrink: 0; }

.brandbtn svg { animation: splice-in var(--dur-3) var(--ease) 1 both; }
@keyframes splice-in {
  from { clip-path: inset(0 100% 0 0); opacity: 0.3; }
  to { clip-path: inset(0 0 0 0); opacity: 1; }
}
@media (prefers-reduced-motion: reduce) { .brandbtn svg { animation: none; } }

.resize-handle { width: 6px; flex-shrink: 0; cursor: col-resize; background: transparent; }
.resize-handle:hover { background: var(--line-strong); }
@media (max-width: 1099px) { .resize-handle { display: none; } }

.wordmark {
  font-family: var(--font-ui);
  font-weight: 700;
  font-stretch: 112%;
  letter-spacing: -0.01em;
  font-size: var(--t-15);
  color: var(--text);
  white-space: nowrap;
  line-height: 1;
}
</style>