(function (root) {
  "use strict";

  async function copyText(text) {
    const content = String(text ?? "");
    if (!content) return false;
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(content);
        return true;
      } catch (_err) {
        // Fallback to execCommand below for restricted WebViews.
      }
    }
    const ta = document.createElement("textarea");
    ta.value = content;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-9999px";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } finally {
      document.body.removeChild(ta);
    }
    return ok;
  }

  async function copyRichMarkdown(markdownText, renderer) {
    const raw = String(markdownText ?? "").trim();
    if (!raw) return false;
    const plain = renderer ? renderer.markdownToPlainText(raw) : raw;
    const htmlBody = renderer ? renderer.renderMarkdownToHtml(raw) : raw;

    if (
      navigator.clipboard &&
      typeof ClipboardItem !== "undefined" &&
      window.isSecureContext &&
      navigator.clipboard.write
    ) {
      try {
        const htmlDoc = `<div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','Microsoft YaHei',sans-serif;font-size:14px;line-height:1.65;color:#182033;">${htmlBody}</div>`;
        const item = new ClipboardItem({
          "text/html": new Blob([htmlDoc], { type: "text/html" }),
          "text/plain": new Blob([plain], { type: "text/plain" }),
        });
        await navigator.clipboard.write([item]);
        return true;
      } catch (_err) {
        // Fallback to plain text copy below.
      }
    }
    return copyText(plain);
  }

  function sanitizeFilenamePart(text, fallback = "会议记录") {
    const cleaned = String(text ?? "")
      .replace(/[\\/:*?"<>|\r\n\s]+/g, "_")
      .replace(/^_+|_+$/g, "")
      .slice(0, 48);
    return cleaned || fallback;
  }

  function downloadMarkdownBlob(filename, content) {
    const safeName = filename.endsWith(".md") ? filename : `${filename}.md`;
    const blob = new Blob([String(content ?? "")], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = safeName;
    link.style.display = "none";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function parseFilenameFromDisposition(headerValue) {
    if (!headerValue) return null;
    const utf8Match = headerValue.match(/filename\*=UTF-8''([^;]+)/i);
    if (utf8Match) {
      try {
        return decodeURIComponent(utf8Match[1].trim());
      } catch (_err) {
        // Ignore malformed percent encoding
      }
    }
    const basicMatch = headerValue.match(/filename="([^"]+)"/i);
    return basicMatch ? basicMatch[1].trim() : null;
  }

  async function downloadMeetingArchive(meetingId, fallbackTitle = "会议纪要") {
    if (!meetingId) return;
    const resp = await fetch(`/api/meetings/${meetingId}/export?download=1`);
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({ detail: resp.statusText }));
      throw new Error(err.detail || resp.statusText);
    }
    const markdownText = await resp.text();
    const headerName = parseFilenameFromDisposition(resp.headers.get("Content-Disposition"));
    const filename = headerName || `${sanitizeFilenamePart(fallbackTitle)}_${meetingId}.md`;
    downloadMarkdownBlob(filename, markdownText);
  }

  async function fetchMeetingArchiveMarkdown(meetingId) {
    if (!meetingId) return "";
    const resp = await fetch(`/api/meetings/${meetingId}/export`);
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({ detail: resp.statusText }));
      throw new Error(err.detail || resp.statusText);
    }
    return resp.text();
  }

  function flashButtonFeedback(button, tempLabel, durationMs = 1600) {
    if (!button) return;
    if (!button.dataset.origText) {
      button.dataset.origText = button.textContent;
    }
    if (button._flashTimer) {
      clearTimeout(button._flashTimer);
    }
    button.textContent = tempLabel;
    button.classList.add("btn-success-flash");
    button._flashTimer = setTimeout(() => {
      button.textContent = button.dataset.origText || button.textContent;
      button.classList.remove("btn-success-flash");
      button._flashTimer = null;
    }, durationMs);
  }

  function renderIntoContainer(container, markdownText, viewMode, renderer) {
    if (!container) return;
    const text = String(markdownText ?? "");
    if (!text.trim()) {
      container.classList.remove("markdown-body", "markdown-raw");
      container.textContent = "";
      return;
    }
    if (viewMode === "raw" || !renderer) {
      container.classList.remove("markdown-body");
      container.classList.add("markdown-raw");
      container.textContent = text;
      return;
    }
    container.classList.remove("markdown-raw");
    container.classList.add("markdown-body");
    container.innerHTML = renderer.renderMarkdownToHtml(text);
  }

  function createArchivePreviewController(renderer) {
    let currentMarkdown = "";
    let currentMeetingId = null;
    let currentTitle = "会议记录";
    let viewMode = "rendered";

    const getEl = (id) => document.getElementById(id);

    function renderPreviewBody() {
      const body = getEl("mdPreviewBody");
      if (!body) return;
      document.querySelectorAll("[data-preview-view]").forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.previewView === viewMode);
      });
      if (!currentMarkdown.trim()) {
        body.classList.remove("markdown-body", "markdown-raw");
        body.innerHTML = '<div class="empty-state">暂无可预览内容。</div>';
        return;
      }
      renderIntoContainer(body, currentMarkdown, viewMode, renderer);
    }

    async function open(meetingId, title) {
      if (!meetingId) return;
      currentMeetingId = meetingId;
      currentTitle = title || "会议记录";
      const modal = getEl("mdPreviewModal");
      const titleEl = getEl("mdPreviewTitle");
      const body = getEl("mdPreviewBody");
      if (!modal || !body) return;

      if (titleEl) titleEl.textContent = `${currentTitle} — 完整 Markdown 预览`;
      body.classList.remove("markdown-body", "markdown-raw");
      body.innerHTML = '<div class="empty-state">正在加载完整会议文档...</div>';
      modal.classList.remove("hidden");

      try {
        currentMarkdown = await fetchMeetingArchiveMarkdown(meetingId);
        renderPreviewBody();
      } catch (err) {
        currentMarkdown = "";
        body.innerHTML = `<div class="empty-state">加载失败：${renderer ? renderer.escapeHtml(err.message) : err.message}</div>`;
      }
    }

    function bind() {
      const modal = getEl("mdPreviewModal");
      if (!modal) return;
      const closeBtn = getEl("mdPreviewCloseBtn");
      if (closeBtn) closeBtn.onclick = () => modal.classList.add("hidden");
      modal.onclick = (evt) => {
        if (evt.target === modal) modal.classList.add("hidden");
      };

      document.querySelectorAll("[data-preview-view]").forEach((btn) => {
        btn.onclick = () => {
          viewMode = btn.dataset.previewView === "raw" ? "raw" : "rendered";
          renderPreviewBody();
        };
      });

      const copyMdBtn = getEl("mdPreviewCopyMdBtn");
      if (copyMdBtn) {
        copyMdBtn.onclick = async () => {
          if (await copyText(currentMarkdown)) {
            flashButtonFeedback(copyMdBtn, "已复制 ✓");
          }
        };
      }

      const copyRichBtn = getEl("mdPreviewCopyRichBtn");
      if (copyRichBtn) {
        copyRichBtn.onclick = async () => {
          if (await copyRichMarkdown(currentMarkdown, renderer)) {
            flashButtonFeedback(copyRichBtn, "已复制 ✓");
          }
        };
      }

      const exportBtn = getEl("mdPreviewExportBtn");
      if (exportBtn) {
        exportBtn.onclick = async () => {
          if (!currentMeetingId) return;
          try {
            await downloadMeetingArchive(currentMeetingId, currentTitle);
            flashButtonFeedback(exportBtn, "已导出 ✓");
          } catch (err) {
            alert(`导出失败：${err.message}`);
          }
        };
      }
    }

    return { open, bind };
  }

  async function streamSseEvents(url, body, onEvent) {
    const resp = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({ detail: resp.statusText }));
      throw new Error(err.detail || resp.statusText);
    }
    const reader = resp.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";
      for (const rawLine of lines) {
        const line = rawLine.trim();
        if (!line.startsWith("data:")) continue;
        onEvent(JSON.parse(line.slice(5).trim()));
      }
    }
    if (buffer.trim().startsWith("data:")) {
      onEvent(JSON.parse(buffer.trim().slice(5).trim()));
    }
  }

  function bindSummaryToolbarActions(deps) {
    const previewCtrl = createArchivePreviewController(deps.renderer);
    previewCtrl.bind();

    document.querySelectorAll("[data-view-mode]").forEach((btn) => {
      btn.onclick = () => {
        deps.onViewModeChange(btn.dataset.viewMode === "raw" ? "raw" : "rendered");
      };
    });

    const copyMdBtn = document.getElementById("copySummaryMdBtn");
    if (copyMdBtn) {
      copyMdBtn.onclick = async () => {
        if (await copyText(deps.getActiveMarkdown())) {
          flashButtonFeedback(copyMdBtn, "已复制 ✓");
        }
      };
    }

    const copyRichBtn = document.getElementById("copySummaryRichBtn");
    if (copyRichBtn) {
      copyRichBtn.onclick = async () => {
        if (await copyRichMarkdown(deps.getActiveMarkdown(), deps.renderer)) {
          flashButtonFeedback(copyRichBtn, "已复制 ✓");
        }
      };
    }

    const exportSummaryBtn = document.getElementById("exportSummaryBtn");
    if (exportSummaryBtn) {
      exportSummaryBtn.onclick = () => {
        const md = deps.getActiveMarkdown();
        if (!md.trim()) return;
        const title = sanitizeFilenamePart(deps.getMeetingTitle(), "会议纪要");
        const kind = deps.getSummaryKind() === "incremental" ? "实时增量纪要" : "完整会议纪要";
        downloadMarkdownBlob(`${title}_${kind}.md`, md);
        flashButtonFeedback(exportSummaryBtn, "已导出 ✓");
      };
    }

    const previewBtn = document.getElementById("previewArchiveBtn");
    if (previewBtn) {
      previewBtn.onclick = () => {
        const id = deps.getMeetingId();
        if (id) previewCtrl.open(id, deps.getMeetingTitle());
      };
    }

    const exportBtn = document.getElementById("exportBtn");
    if (exportBtn) {
      exportBtn.onclick = () => {
        const id = deps.getMeetingId();
        if (id) {
          downloadMeetingArchive(id, deps.getMeetingTitle()).catch((err) =>
            alert(`导出失败：${err.message}`)
          );
        }
      };
    }
  }

  root.SummaryActions = {
    copyText,
    copyRichMarkdown,
    sanitizeFilenamePart,
    downloadMarkdownBlob,
    downloadMeetingArchive,
    fetchMeetingArchiveMarkdown,
    flashButtonFeedback,
    renderIntoContainer,
    createArchivePreviewController,
    streamSseEvents,
    bindSummaryToolbarActions,
  };
})(typeof window !== "undefined" ? window : globalThis);
