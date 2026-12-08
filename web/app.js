const state = {
  currentMeetingId: null,
  isRunning: false,
  isSummarizing: false,
  turns: [],
  speakers: new Map(),
  summaries: { final: null, incremental: null },
  activeSummaryTab: "final",
  summaryViewMode: "rendered",
  streamingSummaryText: "",
  configCache: null,
  ws: null,
};

const el = (id) => document.getElementById(id);

function formatDateTime(iso) {
  if (!iso) return "";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return dt.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function formatMs(ms) {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  return [h, m, s].map((v) => String(v).padStart(2, "0")).join(":");
}

async function apiJson(url, options = {}) {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ detail: resp.statusText }));
    throw new Error(err.detail || resp.statusText);
  }
  return resp.json();
}

function setRunningUi(running) {
  state.isRunning = running;
  el("statusDot").classList.toggle("running", running);
  el("statusText").textContent = running ? "监听中" : "已就绪";
  const btn = el("toggleListenBtn");
  btn.textContent = running ? "停止监听" : "开始监听";
  btn.classList.toggle("btn-danger", running);
  btn.classList.toggle("btn-primary", !running);
  const hasMeeting = Boolean(state.currentMeetingId);
  el("previewArchiveBtn").disabled = !hasMeeting;
  el("exportBtn").disabled = !hasMeeting;
  el("incSummaryBtn").disabled = !hasMeeting || state.isSummarizing;
  el("finalSummaryBtn").disabled = !hasMeeting || state.isSummarizing;
  el("qaSendBtn").disabled = !hasMeeting;
  updateSummaryActionButtons();
  el("audioMonitorBar").classList.toggle("hidden", !running);
  if (!running) {
    updateAudioMeters(0, 0, 0.008);
  }
}

function updateAudioMeters(localRms, remoteRms, threshold) {
  const apply = (fillId, rms) => {
    const node = el(fillId);
    if (!node) return;
    const pct = Math.min(100, Math.round(Math.sqrt(Math.max(0, rms) / 0.05) * 100));
    node.style.width = `${pct}%`;
    node.classList.toggle("voiced", rms >= (threshold || 0.002));
  };
  apply("micMeterFill", localRms || 0);
  apply("loopbackMeterFill", remoteRms || 0);
}

function setAudioDevicesTooltip(devices) {
  const mic = devices?.local_mic;
  const rem = devices?.remote_loopback;
  el("micDeviceLabel").title = mic ? `麦克风：${mic}` : "未打开麦克风";
  el("loopbackDeviceLabel").title = rem ? `远端扬声器：${rem}` : "未打开扬声器 Loopback";
}

function showSaveBanner(message) {
  const bar = el("saveSuccessBar");
  const txt = el("saveSuccessText");
  if (!bar || !txt) return;
  if (!message) {
    bar.classList.add("hidden");
    txt.textContent = "";
    return;
  }
  txt.textContent = message;
  bar.classList.remove("hidden");
}

function getActiveSummaryMarkdown() {
  if (state.isSummarizing && state.activeSummaryTab === "final") {
    return state.streamingSummaryText;
  }
  return state.summaries[state.activeSummaryTab]?.content_markdown || "";
}

function updateSummaryActionButtons() {
  const hasContent = Boolean(getActiveSummaryMarkdown().trim()) && !state.isSummarizing;
  ["copySummaryMdBtn", "copySummaryRichBtn", "exportSummaryBtn"].forEach((id) => {
    const btn = el(id);
    if (btn) btn.disabled = !hasContent;
  });
}

function renderSummaryContent(markdownText, emptyHtml) {
  const box = el("summaryBox");
  if (!box) return;
  if (!markdownText || !markdownText.trim()) {
    box.classList.remove("markdown-body", "markdown-raw");
    box.innerHTML = emptyHtml;
    return;
  }
  window.SummaryActions.renderIntoContainer(
    box,
    markdownText,
    state.summaryViewMode,
    window.MarkdownRenderer
  );
}

function renderSummarySubtabs() {
  document.querySelectorAll(".summary-subtab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.summaryKind === state.activeSummaryTab);
  });
  document.querySelectorAll("[data-view-mode]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.viewMode === state.summaryViewMode);
  });
  const finalBadge = el("finalSummaryBadge");
  const incBadge = el("incSummaryBadge");
  if (finalBadge) {
    const ready = Boolean(state.summaries.final?.content_markdown);
    finalBadge.textContent = ready ? "已生成" : "未生成";
    finalBadge.classList.toggle("ready", ready);
  }
  if (incBadge) {
    const ready = Boolean(state.summaries.incremental?.content_markdown);
    incBadge.textContent = ready ? "已生成" : "未生成";
    incBadge.classList.toggle("ready", ready);
  }

  const activeObj = state.summaries[state.activeSummaryTab];
  const metaBar = el("summaryMetaBar");
  if (metaBar) {
    if (activeObj && activeObj.content_markdown) {
      const kindLabel = state.activeSummaryTab === "incremental" ? "实时增量纪要" : "完整会议纪要";
      metaBar.textContent = `${kindLabel} ｜ 模型: ${activeObj.model_used || "-"} ｜ 覆盖 ${activeObj.turn_count_covered || 0} 条发言 ｜ 生成于 ${formatDateTime(activeObj.created_at)}`;
      metaBar.classList.remove("hidden");
    } else {
      metaBar.classList.add("hidden");
      metaBar.textContent = "";
    }
  }

  if (!state.isSummarizing || state.activeSummaryTab !== "final") {
    const emptyHtml = state.activeSummaryTab === "incremental"
      ? `<div class="empty-state">暂无实时增量纪要。可在开会过程中点击上方「生成实时增量纪要」随时查看阶段性进展。</div>`
      : `<div class="empty-state">暂无完整会议纪要。可点击上方「生成完整会议纪要」按章节输出详尽细节。</div>`;
    renderSummaryContent(activeObj?.content_markdown || "", emptyHtml);
  }
  updateSummaryActionButtons();
}

function switchSummaryTab(kind) {
  state.activeSummaryTab = kind === "incremental" ? "incremental" : "final";
  renderSummarySubtabs();
}

function showPipelineError(message) {
  const bar = el("pipelineErrorBar");
  if (!message) {
    bar.classList.add("hidden");
    bar.textContent = "";
    return;
  }
  bar.textContent = message;
  bar.classList.remove("hidden");
}

function renderSpeakers() {
  const strip = el("speakerStrip");
  if (state.speakers.size === 0) {
    strip.innerHTML = `<span class="hint">开始监听后将自动识别「我」与远端发言人声纹角色</span>`;
    return;
  }
  strip.innerHTML = "";
  for (const sp of state.speakers.values()) {
    const chip = document.createElement("button");
    const isLocal = sp.is_local_user || sp.speaker_id === "local_me" || sp.speaker_id.startsWith("local_");
    chip.className = `speaker-chip ${isLocal ? "me" : ""}`;
    const roleTxt = sp.role ? ` (${sp.role})` : "";
    chip.textContent = `${sp.display_name}${roleTxt}`;
    chip.title = "点击修改姓名或角色";
    chip.onclick = () => openRenameModal(sp);
    strip.appendChild(chip);
  }
}

function renderTurns() {
  const list = el("transcriptList");
  if (state.turns.length === 0) {
    list.innerHTML = `<div class="empty-state">暂无发言记录，等待语音输入...</div>`;
    return;
  }
  list.innerHTML = "";
  for (const t of state.turns) {
    const isMe = t.channel === "local_mic" || t.speaker_id === "local_me";
    const card = document.createElement("div");
    card.className = `turn-card ${isMe ? "me" : ""}`;

    const meta = document.createElement("div");
    meta.className = "turn-meta";

    const spBtn = document.createElement("span");
    spBtn.className = "turn-speaker";
    spBtn.textContent = t.speaker_name;
    if (t.speaker_role) {
      const roleSpan = document.createElement("span");
      roleSpan.className = "turn-role";
      roleSpan.textContent = `(${t.speaker_role})`;
      spBtn.appendChild(roleSpan);
    }
    spBtn.onclick = () => openRenameModal({
      speaker_id: t.speaker_id,
      display_name: t.speaker_name,
      role: t.speaker_role || "",
    });

    const tm = document.createElement("span");
    tm.className = "turn-time";
    tm.textContent = formatMs(t.start_ms);

    meta.append(spBtn, tm);

    const body = document.createElement("div");
    body.className = "turn-text";
    body.textContent = t.text;

    card.append(meta, body);
    list.appendChild(card);
  }
  list.scrollTop = list.scrollHeight;
}

function openRenameModal(sp) {
  el("renameSpeakerId").value = sp.speaker_id;
  el("renameDisplayName").value = sp.display_name || "";
  el("renameRole").value = sp.role || "";
  el("renamePersistVp").checked = sp.speaker_id !== "local_me";
  el("renamePersistVp").disabled = sp.speaker_id === "local_me";
  el("renameModal").classList.remove("hidden");
}

function connectWebSocket() {
  if (state.ws) state.ws.close();
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${location.host}/ws/events`);
  ws.onmessage = (evt) => {
    const msg = JSON.parse(evt.data);
    if (msg.topic === "transcript.turn" && msg.payload.meeting_id === state.currentMeetingId) {
      const t = msg.payload;
      state.turns.push(t);
      state.speakers.set(t.speaker_id, {
        speaker_id: t.speaker_id,
        display_name: t.speaker_name,
        role: t.speaker_role || "",
        is_local_user: t.channel === "local_mic" || t.speaker_id.startsWith("local_"),
      });
      renderSpeakers();
      renderTurns();
    } else if (msg.topic === "speaker.renamed" && msg.payload.meeting_id === state.currentMeetingId) {
      const p = msg.payload;
      const sourceId = p.source_speaker_id || p.speaker_id;
      if (sourceId !== p.speaker_id) {
        state.speakers.delete(sourceId);
      }
      state.speakers.set(p.speaker_id, {
        speaker_id: p.speaker_id,
        display_name: p.display_name,
        role: p.role || "",
        is_local_user: p.speaker_id === "local_me" || p.speaker_id.startsWith("local_"),
      });
      state.turns = state.turns.map((t) =>
        t.speaker_id === sourceId || t.speaker_id === p.speaker_id
          ? { ...t, speaker_id: p.speaker_id, speaker_name: p.display_name, speaker_role: p.role || "" }
          : t
      );
      renderSpeakers();
      renderTurns();
    } else if (msg.topic === "summary.updated" && msg.payload.meeting_id === state.currentMeetingId) {
      const kind = msg.payload.is_incremental ? "incremental" : "final";
      state.summaries[kind] = msg.payload;
      renderSummarySubtabs();
      refreshHistoryList();
    } else if (msg.topic === "meeting.status" && msg.payload.meeting_id === state.currentMeetingId) {
      setRunningUi(msg.payload.status === "running");
    } else if (msg.topic === "audio.level" && msg.payload.meeting_id === state.currentMeetingId) {
      updateAudioMeters(msg.payload.local_rms, msg.payload.remote_rms, msg.payload.threshold);
    } else if (msg.topic === "pipeline.error" && msg.payload.meeting_id === state.currentMeetingId) {
      showPipelineError(msg.payload.message);
    }
  };
  ws.onclose = () => setTimeout(connectWebSocket, 3000);
  state.ws = ws;
}

async function loadMeeting(meetingId, options = {}) {
  const data = await apiJson(`/api/meetings/${meetingId}`);
  state.currentMeetingId = meetingId;
  state.turns = data.turns || [];
  state.speakers.clear();
  for (const t of state.turns) {
    state.speakers.set(t.speaker_id, {
      speaker_id: t.speaker_id,
      display_name: t.speaker_name,
      role: t.speaker_role || "",
      is_local_user: t.channel === "local_mic" || t.speaker_id.startsWith("local_"),
    });
  }

  const summaries = data.summaries || [];
  const latestFinal = data.latest_final_summary || summaries.find((s) => !s.is_incremental) || null;
  const latestInc = data.latest_incremental_summary || summaries.find((s) => s.is_incremental) || null;
  state.summaries = { final: latestFinal, incremental: latestInc };

  if (options.summaryKind) {
    state.activeSummaryTab = options.summaryKind;
  } else if (latestFinal) {
    state.activeSummaryTab = "final";
  } else if (latestInc) {
    state.activeSummaryTab = "incremental";
  } else {
    state.activeSummaryTab = "final";
  }

  el("meetingTitleInput").value = data.meeting.title;
  const isLive = data.is_actually_running !== undefined
    ? Boolean(data.is_actually_running)
    : data.meeting.status === "running";
  setRunningUi(isLive);
  renderSpeakers();
  renderTurns();
  renderSummarySubtabs();
  renderHistoryListHighlight();
}

function renderHistoryListHighlight() {
  document.querySelectorAll(".history-item").forEach((node) => {
    node.classList.toggle("active", node.dataset.meetingId === state.currentMeetingId);
  });
}

async function refreshHistoryList() {
  const mtgData = await apiJson("/api/meetings?limit=30");
  const histBox = el("historyList");
  if (!histBox) return;
  const meetings = mtgData.meetings || [];
  histBox.innerHTML = meetings.length ? "" : `<p class="hint">暂无历史会议记录。</p>`;

  for (const m of meetings) {
    const item = document.createElement("div");
    item.className = `history-item${m.meeting_id === state.currentMeetingId ? " active" : ""}`;
    item.dataset.meetingId = m.meeting_id;

    const top = document.createElement("div");
    top.className = "history-item-top";
    const titleSpan = document.createElement("span");
    titleSpan.className = "history-title";
    titleSpan.textContent = m.title || "未命名会议";
    const statusBadge = document.createElement("span");
    statusBadge.className = "status-badge";
    const isLive = m.is_actually_running !== undefined ? Boolean(m.is_actually_running) : m.status === "running";
    statusBadge.textContent = isLive ? "监听中" : "已保存";
    top.append(titleSpan, statusBadge);

    const meta = document.createElement("div");
    meta.className = "history-meta";
    const timeText = m.ended_at
      ? `${formatDateTime(m.started_at)} ~ ${formatDateTime(m.ended_at)}`
      : `开始于 ${formatDateTime(m.started_at)}`;
    meta.textContent = timeText;

    const bottom = document.createElement("div");
    bottom.className = "history-item-bottom";

    const badges = document.createElement("div");
    badges.className = "history-badges";
    const turnPill = document.createElement("span");
    turnPill.className = "pill-badge";
    turnPill.textContent = `${m.turn_count ?? 0} 条发言`;
    badges.appendChild(turnPill);

    if (m.has_final_summary) {
      const fPill = document.createElement("span");
      fPill.className = "pill-badge final";
      fPill.textContent = "含完整纪要";
      badges.appendChild(fPill);
    }
    if (m.has_incremental_summary) {
      const iPill = document.createElement("span");
      iPill.className = "pill-badge inc";
      iPill.textContent = `增量纪要(${m.incremental_summary_count ?? 1})`;
      badges.appendChild(iPill);
    }

    const actions = document.createElement("div");
    actions.className = "history-actions";

    const sumBtn = document.createElement("button");
    sumBtn.className = "btn btn-secondary";
    sumBtn.textContent = "总结详情";
    sumBtn.onclick = async () => {
      await loadMeeting(m.meeting_id);
      switchTab("summary");
    };

    const trBtn = document.createElement("button");
    trBtn.className = "btn btn-ghost";
    trBtn.textContent = "逐字稿";
    trBtn.onclick = async () => {
      await loadMeeting(m.meeting_id);
      switchTab("transcript");
    };

    const expBtn = document.createElement("button");
    expBtn.className = "btn btn-ghost";
    expBtn.textContent = "导出";
    expBtn.onclick = () => {
      window.SummaryActions.downloadMeetingArchive(m.meeting_id, m.title).catch((err) => alert(err.message));
    };

    actions.append(sumBtn, trBtn, expBtn);
    bottom.append(badges, actions);
    item.append(top, meta, bottom);
    histBox.appendChild(item);
  }
}

async function refreshConfigAndLists() {
  const cfg = await apiJson("/api/config");
  state.configCache = cfg;
  el("llmProfileSelect").value = cfg.llm.active_profile in cfg.llm.profiles
    ? cfg.llm.active_profile
    : "openai_default";
  if (cfg.llm.summary_detail_level) {
    el("summaryDetailSelect").value = cfg.llm.summary_detail_level;
  }
  syncProfileFields();

  el("asrProviderSelect").value = cfg.asr.provider;
  el("asrDeviceSelect").value = cfg.asr.device;
  el("asrHotwords").value = cfg.asr.hotwords || "";
  el("enableSpeechGateCheckbox").checked = cfg.asr.enable_speech_gate !== false;
  if (el("cpuPowerSelect")) {
    const tVal = String(cfg.asr.sherpa_num_threads ?? 1);
    el("cpuPowerSelect").value = ["1", "2", "4"].includes(tVal) ? tVal : "1";
  }
  el("localMultiSpeakerCheckbox").checked = cfg.speaker?.local_multi_speaker !== false;
  el("speakerSplitCheckbox").checked = cfg.speaker?.enable_speaker_split !== false;
  const thVal = String((cfg.speaker?.cluster_match_threshold ?? 0.54).toFixed(2));
  if ([...el("clusterThresholdSelect").options].some((o) => o.value === thVal)) {
    el("clusterThresholdSelect").value = thVal;
  }
  renderLanguageOptions(cfg.asr.language_presets || [], cfg.asr.language || "zh_en");
  renderRuntimeModeUi(cfg.runtime_mode, cfg.capabilities, cfg.models);

  const vpData = await apiJson("/api/config/voiceprints");
  const vpBox = el("voiceprintList");
  vpBox.innerHTML = vpData.voiceprints.length ? "" : `<p class="hint">暂无已注册声纹。</p>`;
  for (const vp of vpData.voiceprints) {
    const row = document.createElement("div");
    row.className = "list-item";
    row.innerHTML = `<span>${vp.display_name}${vp.role ? ` (${vp.role})` : ""}</span>`;
    const del = document.createElement("button");
    del.className = "btn btn-ghost";
    del.textContent = "删除";
    del.onclick = async () => {
      await apiJson(`/api/config/voiceprints/${vp.speaker_id}`, { method: "DELETE" });
      refreshConfigAndLists();
    };
    row.appendChild(del);
    vpBox.appendChild(row);
  }

  await refreshHistoryList();
}

function renderRuntimeModeUi(mode, caps, models) {
  document.querySelectorAll("[data-mode]").forEach((node) => {
    node.classList.toggle("active", node.dataset.mode === mode);
  });

  if (caps) {
    const gpuInfo = caps.cuda_available
      ? `检测到独立显卡：${caps.gpu_name}（CUDA 可用）`
      : "当前未检测到可用 CUDA 独显或未安装 GPU 依赖（通用无独显模式可直接运行）";
    el("modeStatusText").textContent = `当前模式：${mode === "gpu_large" ? "独立显卡大模型模式" : "通用无独显模式"} ｜ ${gpuInfo}`;
  }

  if (models) {
    const missing = !models.asr_ready || !models.speaker_ready || !models.vad_ready;
    el("modelAlertBar").classList.toggle("hidden", mode !== "light_cpu" || !missing);
    const asrState = models.asr_ready ? "ASR模型已就绪" : "ASR模型未下载";
    const spkState = models.speaker_ready ? "声纹模型已就绪" : "声纹模型未下载";
    const vadState = models.vad_ready ? "防提示音人声检测已就绪" : "防提示音模型未下载";
    el("modelsStatusText").textContent = `离线 ONNX 状态：${asrState} ｜ ${spkState} ｜ ${vadState}`;
  }
}

function renderLanguageOptions(presets, activeCode) {
  const sel = el("asrLanguageSelect");
  if (!sel || !presets.length) return;
  const mixedGroup = document.createElement("optgroup");
  mixedGroup.label = "混搭语言模式";
  const singleGroup = document.createElement("optgroup");
  singleGroup.label = "单语言模式";

  sel.innerHTML = "";
  for (const p of presets) {
    const opt = document.createElement("option");
    opt.value = p.code;
    opt.textContent = p.label;
    if (p.mode === "single") {
      singleGroup.appendChild(opt);
    } else {
      mixedGroup.appendChild(opt);
    }
  }
  if (mixedGroup.children.length) sel.appendChild(mixedGroup);
  if (singleGroup.children.length) sel.appendChild(singleGroup);
  sel.value = activeCode || "zh_en";
}

async function switchRuntimeMode(mode) {
  try {
    const res = await apiJson("/api/config/runtime-mode", {
      method: "PUT",
      body: JSON.stringify({ mode }),
    });
    await refreshConfigAndLists();
    el("asrFeedback").textContent = `已切换为：${res.runtime_mode === "gpu_large" ? "独立显卡大模型模式 (FunASR)" : "通用无独显模式 (sherpa-onnx)"}`;
  } catch (err) {
    alert(err.message);
  }
}

async function triggerModelDownload() {
  try {
    const res = await apiJson("/api/config/models/download", { method: "POST" });
    el("modelsStatusText").textContent = res.message;
    el("modelAlertText").textContent = "正在后台下载离线模型（约 256MB），请稍候...";
    const timer = setInterval(async () => {
      const st = await apiJson("/api/config/models/status");
      if (!st.downloading) {
        clearInterval(timer);
        if (st.last_error) {
          el("modelsStatusText").textContent = `下载失败：${st.last_error}`;
          el("modelAlertText").textContent = `下载失败：${st.last_error}`;
        } else {
          await refreshConfigAndLists();
        }
      }
    }, 3000);
  } catch (err) {
    alert(err.message);
  }
}

function syncProfileFields() {
  const key = el("llmProfileSelect").value;
  const profile = state.configCache?.llm?.profiles?.[key];
  if (!profile) return;
  el("llmProviderSelect").value = profile.provider;
  el("llmBaseUrl").value = profile.base_url;
  el("llmModel").value = profile.model;
  el("llmMaxTokens").value = profile.max_tokens ?? 4096;
  el("llmApiKey").value = "";
  el("llmApiKey").placeholder = profile.has_api_key ? `已配置 (${profile.api_key_masked})` : "请输入 API Key";
}

function switchTab(tabName) {
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
  document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === `panel-${tabName}`));
}

function bindEvents() {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.onclick = () => switchTab(btn.dataset.tab);
  });

  document.querySelectorAll(".summary-subtab").forEach((btn) => {
    btn.onclick = () => switchSummaryTab(btn.dataset.summaryKind);
  });

  el("goSummaryDetailBtn").onclick = () => switchTab("summary");
  el("goHistoryBtn").onclick = () => {
    refreshHistoryList();
    switchTab("history");
  };
  el("refreshHistoryBtn").onclick = refreshHistoryList;

  el("meetingTitleInput").onchange = async () => {
    if (!state.currentMeetingId) return;
    const title = el("meetingTitleInput").value.trim();
    if (!title) return;
    try {
      await apiJson(`/api/meetings/${state.currentMeetingId}/title`, {
        method: "PUT",
        body: JSON.stringify({ title }),
      });
      refreshHistoryList();
    } catch (err) {
      showPipelineError(`标题保存失败：${err.message}`);
    }
  };

  document.querySelectorAll("[data-mode]").forEach((btn) => {
    btn.onclick = () => switchRuntimeMode(btn.dataset.mode);
  });
  el("quickDownloadModelsBtn").onclick = triggerModelDownload;
  el("downloadModelsBtn").onclick = triggerModelDownload;

  el("toggleListenBtn").onclick = async () => {
    try {
      if (!state.isRunning) {
        const res = await apiJson("/api/meetings/start", {
          method: "POST",
          body: JSON.stringify({ title: el("meetingTitleInput").value }),
        });
        state.currentMeetingId = res.meeting.meeting_id;
        state.turns = [];
        state.speakers.clear();
        state.summaries = { final: null, incremental: null };
        state.activeSummaryTab = "final";
        showPipelineError("");
        showSaveBanner("");
        setAudioDevicesTooltip(res.audio_devices);
        setRunningUi(true);
        renderSpeakers();
        renderTurns();
        renderSummarySubtabs();
        refreshHistoryList();
      } else {
        let stopRes;
        try {
          stopRes = await apiJson("/api/meetings/stop", {
            method: "POST",
            body: JSON.stringify({
              title: el("meetingTitleInput").value,
              meeting_id: state.currentMeetingId,
            }),
          });
        } catch (stopErr) {
          setRunningUi(false);
          await refreshHistoryList();
          throw stopErr;
        }
        setRunningUi(false);
        await loadMeeting(stopRes.meeting.meeting_id);
        await refreshHistoryList();
        const incCnt = stopRes.incremental_summary_count ?? 0;
        const finCnt = stopRes.final_summary_count ?? 0;
        const turnCnt = stopRes.turn_count ?? state.turns.length;
        showSaveBanner(
          `已保存「${stopRes.meeting.title}」（${turnCnt} 条发言 · 增量纪要 ${incCnt} 次 · 完整纪要 ${finCnt} 次）`
        );
      }
    } catch (err) {
      alert(err.message);
    }
  };

  window.SummaryActions.bindSummaryToolbarActions({
    renderer: window.MarkdownRenderer,
    getActiveMarkdown: getActiveSummaryMarkdown,
    getMeetingId: () => state.currentMeetingId,
    getMeetingTitle: () => el("meetingTitleInput").value,
    getSummaryKind: () => state.activeSummaryTab,
    onViewModeChange: (mode) => {
      state.summaryViewMode = mode;
      if (state.isSummarizing && state.activeSummaryTab === "final") {
        document.querySelectorAll("[data-view-mode]").forEach((b) => {
          b.classList.toggle("active", b.dataset.viewMode === state.summaryViewMode);
        });
        renderSummaryContent(state.streamingSummaryText, "");
      } else {
        renderSummarySubtabs();
      }
    },
  });

  el("incSummaryBtn").onclick = () => runSummary(true);
  el("finalSummaryBtn").onclick = () => runSummary(false);

  el("summaryDetailSelect").onchange = async () => {
    const level = el("summaryDetailSelect").value;
    try {
      await apiJson("/api/config/summary", {
        method: "PUT",
        body: JSON.stringify({ summary_detail_level: level }),
      });
      setSummaryProgress(`已更新纪要输出篇幅档位：${el("summaryDetailSelect").selectedOptions[0]?.textContent || level}`);
      setTimeout(() => {
        if (!state.isSummarizing) setSummaryProgress("");
      }, 2500);
    } catch (err) {
      setSummaryProgress(`篇幅设置保存失败：${err.message}`);
    }
  };

  function setSummaryProgress(message) {
    const bar = el("summaryProgress");
    if (!bar) return;
    if (!message) {
      bar.classList.add("hidden");
      bar.textContent = "";
      return;
    }
    bar.textContent = message;
    bar.classList.remove("hidden");
  }

  async function runSummary(incremental) {
    if (!state.currentMeetingId || state.isSummarizing) return;
    const detailLevel = el("summaryDetailSelect").value;
    if (incremental) {
      switchSummaryTab("incremental");
      renderSummaryContent("", '<div class="empty-state">正在调用 AI 生成实时增量纪要，请稍候...</div>');
      try {
        const res = await apiJson(`/api/meetings/${state.currentMeetingId}/summarize`, {
          method: "POST",
          body: JSON.stringify({ incremental: true, detail_level: detailLevel }),
        });
        state.summaries.incremental = res.summary;
        renderSummarySubtabs();
        refreshHistoryList();
      } catch (err) {
        renderSummaryContent("", `<div class="empty-state">生成失败：${window.MarkdownRenderer.escapeHtml(err.message)}</div>`);
      }
      return;
    }

    switchSummaryTab("final");
    state.isSummarizing = true;
    state.streamingSummaryText = "";
    setRunningUi(state.isRunning);
    const box = el("summaryBox");
    renderSummaryContent("", "");
    setSummaryProgress("正在准备分章节深度纪要，按章节流式输出中...");

    let streamRenderPending = false;
    const scheduleStreamRender = () => {
      if (streamRenderPending) return;
      streamRenderPending = true;
      requestAnimationFrame(() => {
        streamRenderPending = false;
        if (state.activeSummaryTab !== "final") return;
        const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
        renderSummaryContent(state.streamingSummaryText, "");
        if (nearBottom) box.scrollTop = box.scrollHeight;
      });
    };

    try {
      await window.SummaryActions.streamSseEvents(
        `/api/meetings/${state.currentMeetingId}/summarize/stream`,
        { incremental: false, detail_level: detailLevel },
        (payload) => {
          if (payload.event === "status") {
            setSummaryProgress(payload.message);
          } else if (payload.event === "section_start") {
            setSummaryProgress(`正在分步生成 [${payload.index}/${payload.total}]：${payload.title}...`);
          } else if (payload.event === "delta" && payload.delta) {
            state.streamingSummaryText += payload.delta;
            scheduleStreamRender();
          } else if (payload.event === "done" && payload.summary) {
            state.summaries.final = payload.summary;
            state.streamingSummaryText = payload.summary.content_markdown;
            setSummaryProgress(`分章节会议纪要生成完成（共覆盖 ${payload.summary.turn_count_covered} 条发言，已保存）。`);
          } else if (payload.event === "error") {
            throw new Error(payload.error || "未知流式生成错误");
          }
        }
      );
    } catch (err) {
      const errNotice = state.streamingSummaryText
        ? `${state.streamingSummaryText}\n\n[生成中断：${err.message}]`
        : `生成失败：${err.message}`;
      state.streamingSummaryText = errNotice;
      if (!state.summaries.final) {
        state.summaries.final = { content_markdown: errNotice, model_used: "-", turn_count_covered: 0 };
      }
      setSummaryProgress(`生成失败：${err.message}`);
    } finally {
      state.isSummarizing = false;
      state.streamingSummaryText = "";
      setRunningUi(state.isRunning);
      renderSummarySubtabs();
      refreshHistoryList();
    }
  }

  el("qaSendBtn").onclick = async () => {
    const q = el("qaInput").value.trim();
    if (!q || !state.currentMeetingId) return;
    const qaEl = el("qaAnswer");
    qaEl.classList.remove("markdown-body", "markdown-raw");
    qaEl.textContent = "思考中...";
    let text = "";
    try {
      await window.SummaryActions.streamSseEvents(
        `/api/meetings/${state.currentMeetingId}/qa/stream`,
        { question: q },
        (payload) => {
          if (payload.delta) {
            text += payload.delta;
            window.SummaryActions.renderIntoContainer(qaEl, text, "rendered", window.MarkdownRenderer);
          } else if (payload.error) {
            qaEl.classList.remove("markdown-body", "markdown-raw");
            qaEl.textContent = `追问失败: ${payload.error}`;
          }
        }
      );
    } catch (err) {
      qaEl.classList.remove("markdown-body", "markdown-raw");
      qaEl.textContent = `追问失败: ${err.message}`;
    }
  };

  el("renameCancelBtn").onclick = () => el("renameModal").classList.add("hidden");
  el("renameSaveBtn").onclick = async () => {
    if (!state.currentMeetingId) return;
    try {
      await apiJson(`/api/meetings/${state.currentMeetingId}/speakers/rename`, {
        method: "POST",
        body: JSON.stringify({
          speaker_id: el("renameSpeakerId").value,
          display_name: el("renameDisplayName").value,
          role: el("renameRole").value,
          persist_voiceprint: el("renamePersistVp").checked,
        }),
      });
      el("renameModal").classList.add("hidden");
      refreshConfigAndLists();
    } catch (err) {
      alert(err.message);
    }
  };

  el("llmProfileSelect").onchange = syncProfileFields;
  el("saveLlmBtn").onclick = async () => {
    const rawTokens = parseInt(el("llmMaxTokens").value, 10);
    const maxTokens = Number.isFinite(rawTokens)
      ? Math.min(32768, Math.max(512, rawTokens))
      : 4096;
    el("llmMaxTokens").value = maxTokens;
    try {
      await apiJson("/api/config/llm", {
        method: "PUT",
        body: JSON.stringify({
          profile_name: el("llmProfileSelect").value,
          provider: el("llmProviderSelect").value,
          base_url: el("llmBaseUrl").value,
          api_key: el("llmApiKey").value,
          model: el("llmModel").value,
          max_tokens: maxTokens,
          summary_detail_level: el("summaryDetailSelect").value,
          set_active: true,
        }),
      });
      el("llmFeedback").textContent = `已保存并启用当前 AI 接口配置（Max Tokens=${maxTokens}）。`;
      refreshConfigAndLists();
    } catch (err) {
      el("llmFeedback").textContent = `保存失败：${err.message}`;
    }
  };

  el("testLlmBtn").onclick = async () => {
    el("llmFeedback").textContent = "正在测试 API 连通性...";
    try {
      const res = await apiJson("/api/config/llm/test", { method: "POST" });
      el("llmFeedback").textContent = `连接成功 (${res.provider} / ${res.model}): ${res.reply}`;
    } catch (err) {
      el("llmFeedback").textContent = err.message;
    }
  };

  el("asrLanguageSelect").onchange = async () => {
    const lang = el("asrLanguageSelect").value;
    try {
      await apiJson("/api/config/asr", {
        method: "PUT",
        body: JSON.stringify({ language: lang }),
      });
      el("asrFeedback").textContent = `已切换识别语言：${el("asrLanguageSelect").selectedOptions[0]?.textContent || lang}`;
    } catch (err) {
      alert(err.message);
    }
  };

  async function saveSpeakerSettings(notice) {
    try {
      await apiJson("/api/config/speaker", {
        method: "PUT",
        body: JSON.stringify({
          local_multi_speaker: el("localMultiSpeakerCheckbox").checked,
          enable_speaker_split: el("speakerSplitCheckbox").checked,
          cluster_match_threshold: parseFloat(el("clusterThresholdSelect").value),
        }),
      });
      el("speakerModeFeedback").textContent = notice;
    } catch (err) {
      el("speakerModeFeedback").textContent = `切换失败：${err.message}`;
    }
  }

  el("localMultiSpeakerCheckbox").onchange = () =>
    saveSpeakerSettings(
      el("localMultiSpeakerCheckbox").checked
        ? "已开启共用电脑多人声纹区分。"
        : "已切换为单人专属模式（本地麦克风统一标为「我」）。"
    );
  el("speakerSplitCheckbox").onchange = () =>
    saveSpeakerSettings("已更新快衔接/抢话自动切分设置。");
  el("clusterThresholdSelect").onchange = () =>
    saveSpeakerSettings(`已更新多人声纹区分灵敏度为 ${el("clusterThresholdSelect").value}。`);

  if (el("cpuPowerSelect")) {
    el("cpuPowerSelect").onchange = async () => {
      const threads = parseInt(el("cpuPowerSelect").value, 10) || 1;
      try {
        await apiJson("/api/config/power", {
          method: "PUT",
          body: JSON.stringify({ cpu_threads: threads }),
        });
        el("powerFeedback").textContent = `已切换为 ${threads} 线程推理模式（立即生效）。`;
      } catch (err) {
        el("powerFeedback").textContent = `切换失败：${err.message}`;
      }
    };
  }

  el("enrollVoiceprintBtn").onclick = async () => {
    const name = el("enrollNameInput").value.trim();
    const role = el("enrollRoleInput").value.trim();
    if (!name) {
      el("enrollFeedback").textContent = "请先输入姓名再录制声纹。";
      return;
    }
    const btn = el("enrollVoiceprintBtn");
    btn.disabled = true;
    el("enrollFeedback").textContent = "请对着麦克风正常说话 3 秒钟...";
    try {
      const res = await apiJson("/api/config/voiceprints/enroll", {
        method: "POST",
        body: JSON.stringify({ display_name: name, role: role || "团队成员", duration_seconds: 3.0 }),
      });
      el("enrollFeedback").textContent = `录入成功：${res.voiceprint.display_name} (${res.voiceprint.role})`;
      el("enrollNameInput").value = "";
      refreshConfigAndLists();
    } catch (err) {
      el("enrollFeedback").textContent = `录入失败：${err.message}`;
    } finally {
      btn.disabled = false;
    }
  };

  el("saveAsrBtn").onclick = async () => {
    try {
      await apiJson("/api/config/asr", {
        method: "PUT",
        body: JSON.stringify({
          provider: el("asrProviderSelect").value,
          device: el("asrDeviceSelect").value,
          language: el("asrLanguageSelect").value,
          enable_speech_gate: el("enableSpeechGateCheckbox").checked,
          hotwords: el("asrHotwords").value,
        }),
      });
      el("asrFeedback").textContent = "ASR 与防提示音设置已更新。";
    } catch (err) {
      el("asrFeedback").textContent = `保存失败：${err.message}`;
    }
  };
}

async function init() {
  bindEvents();
  connectWebSocket();
  const active = await apiJson("/api/meetings/active");
  if (active.active) {
    setAudioDevicesTooltip(active.audio_devices);
    await loadMeeting(active.active.meeting_id);
  } else {
    setRunningUi(false);
    renderSummarySubtabs();
  }
  await refreshConfigAndLists();
}

init();
