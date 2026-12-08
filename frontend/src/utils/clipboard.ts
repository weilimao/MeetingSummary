import { markdownToPlainText, renderMarkdownToHtml } from "./markdown";

export async function copyText(text: string): Promise<boolean> {
  const content = String(text ?? "");
  if (!content) return false;
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(content);
      return true;
    } catch {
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

export async function copyRichMarkdown(markdownText: string): Promise<boolean> {
  const raw = String(markdownText ?? "").trim();
  if (!raw) return false;
  const plain = markdownToPlainText(raw);
  const htmlBody = renderMarkdownToHtml(raw);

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
    } catch {
      // Fallback to plain text copy below.
    }
  }
  return copyText(plain);
}

export function sanitizeFilenamePart(text: string, fallback = "会议记录"): string {
  const cleaned = String(text ?? "")
    .replace(/[\\/:*?"<>|\r\n\s]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 48);
  return cleaned || fallback;
}

export function downloadMarkdownBlob(filename: string, content: string): void {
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
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function parseFilenameFromDisposition(headerValue: string | null): string | null {
  if (!headerValue) return null;
  const utf8Match = headerValue.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8Match) {
    try {
      return decodeURIComponent(utf8Match[1].trim());
    } catch {
      // Ignore malformed percent encoding.
    }
  }
  const basicMatch = headerValue.match(/filename="([^"]+)"/i);
  return basicMatch ? basicMatch[1].trim() : null;
}

export async function downloadMeetingArchive(
  meetingId: string,
  fallbackTitle = "会议纪要",
): Promise<void> {
  if (!meetingId) return;
  const resp = await fetch(`/api/meetings/${encodeURIComponent(meetingId)}/export?download=1`);
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ detail: resp.statusText }));
    throw new Error(typeof err.detail === "string" && err.detail ? err.detail : resp.statusText);
  }
  const markdownText = await resp.text();
  const headerName = parseFilenameFromDisposition(resp.headers.get("Content-Disposition"));
  const filename = headerName || `${sanitizeFilenamePart(fallbackTitle)}_${meetingId}.md`;
  downloadMarkdownBlob(filename, markdownText);
}

export async function fetchMeetingArchiveMarkdown(meetingId: string): Promise<string> {
  if (!meetingId) return "";
  const resp = await fetch(`/api/meetings/${encodeURIComponent(meetingId)}/export`);
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ detail: resp.statusText }));
    throw new Error(typeof err.detail === "string" && err.detail ? err.detail : resp.statusText);
  }
  return resp.text();
}
