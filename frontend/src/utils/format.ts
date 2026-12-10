const STATIC_DEFAULT_TITLES = new Set([
  "会议记录",
  "AI 会议纪要",
  "腾讯会议纪要",
  "未命名会议",
]);

const DEFAULT_DATED_TITLE_RE = /^会议\s+(?:\d{4}-)?\d{2}-\d{2}\s+\d{2}:\d{2}$/;

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

export function formatDefaultMeetingTitle(date: Date = new Date()): string {
  const y = date.getFullYear();
  const m = pad2(date.getMonth() + 1);
  const d = pad2(date.getDate());
  const hh = pad2(date.getHours());
  const mm = pad2(date.getMinutes());
  return `会议 ${y}-${m}-${d} ${hh}:${mm}`;
}

export function isDefaultMeetingTitle(title?: string | null): boolean {
  const cleaned = (title || "").trim();
  if (!cleaned) return true;
  if (STATIC_DEFAULT_TITLES.has(cleaned)) return true;
  return DEFAULT_DATED_TITLE_RE.test(cleaned);
}

export function formatDateTime(iso?: string | null): string {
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

export function formatTimeOnly(iso?: string | null): string {
  if (!iso) return "";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return `${pad2(dt.getHours())}:${pad2(dt.getMinutes())}:${pad2(dt.getSeconds())}`;
}

export function formatMeetingTimeRange(
  startedAt?: string | null,
  endedAt?: string | null,
): string {
  if (!startedAt) return "";
  if (!endedAt) return `开始于 ${formatDateTime(startedAt)}`;
  const startDt = new Date(startedAt);
  const endDt = new Date(endedAt);
  if (Number.isNaN(startDt.getTime()) || Number.isNaN(endDt.getTime())) {
    return `${formatDateTime(startedAt)} ~ ${formatDateTime(endedAt)}`;
  }
  const sameDay =
    startDt.getFullYear() === endDt.getFullYear() &&
    startDt.getMonth() === endDt.getMonth() &&
    startDt.getDate() === endDt.getDate();
  if (sameDay) {
    return `${formatDateTime(startedAt)} ~ ${formatTimeOnly(endedAt)}`;
  }
  return `${formatDateTime(startedAt)} ~ ${formatDateTime(endedAt)}`;
}

export function formatDurationLabel(
  startedAt?: string | null,
  endedAt?: string | null,
): string {
  if (!startedAt || !endedAt) return "";
  const startMs = new Date(startedAt).getTime();
  const endMs = new Date(endedAt).getTime();
  if (Number.isNaN(startMs) || Number.isNaN(endMs) || endMs < startMs) return "";
  const totalSec = Math.round((endMs - startMs) / 1000);
  if (totalSec < 60) return "< 1 分钟";
  const totalMin = Math.round(totalSec / 60);
  if (totalMin < 60) return `${totalMin} 分钟`;
  const hours = Math.floor(totalMin / 60);
  const mins = totalMin % 60;
  return mins > 0 ? `${hours} 小时 ${mins} 分` : `${hours} 小时`;
}

export interface MeetingDateGroup<T> {
  dateKey: string;
  label: string;
  items: T[];
}

function toLocalDateKey(dt: Date): string {
  return `${dt.getFullYear()}-${pad2(dt.getMonth() + 1)}-${pad2(dt.getDate())}`;
}

export function groupMeetingsByDate<T extends { started_at: string }>(
  items: T[],
  now: Date = new Date(),
): MeetingDateGroup<T>[] {
  const todayKey = toLocalDateKey(now);
  const yesterdayDt = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
  const yesterdayKey = toLocalDateKey(yesterdayDt);

  const groups: MeetingDateGroup<T>[] = [];
  const indexMap = new Map<string, number>();

  for (const item of items) {
    const dt = new Date(item.started_at);
    const valid = !Number.isNaN(dt.getTime());
    const dateKey = valid ? toLocalDateKey(dt) : "unknown";
    let label = "未知日期";
    if (valid) {
      if (dateKey === todayKey) {
        label = `${dateKey} · 今天`;
      } else if (dateKey === yesterdayKey) {
        label = `${dateKey} · 昨天`;
      } else {
        label = dateKey;
      }
    }
    const existingIdx = indexMap.get(dateKey);
    if (existingIdx !== undefined) {
      groups[existingIdx].items.push(item);
    } else {
      indexMap.set(dateKey, groups.length);
      groups.push({ dateKey, label, items: [item] });
    }
  }
  return groups;
}

export function formatMs(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  return [h, m, s].map((v) => String(v).padStart(2, "0")).join(":");
}

export function computeRmsPercent(rms: number): number {
  return Math.min(100, Math.round(Math.sqrt(Math.max(0, rms) / 0.05) * 100));
}

export function formatBytes(bytes?: number | null): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes <= 0) {
    return "0 B";
  }
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unitIdx = 0;
  while (value >= 1024 && unitIdx < units.length - 1) {
    value /= 1024;
    unitIdx += 1;
  }
  if (unitIdx === 0) return `${Math.round(value)} B`;
  const decimals = unitIdx >= 3 ? 2 : 1;
  return `${value.toFixed(decimals)} ${units[unitIdx]}`;
}

export function formatSpeed(bytesPerSec?: number | null): string {
  if (!bytesPerSec || !Number.isFinite(bytesPerSec) || bytesPerSec <= 0) return "";
  return `${formatBytes(bytesPerSec)}/s`;
}

export function formatEta(seconds?: number | null): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) {
    return "";
  }
  const rounded = Math.ceil(seconds);
  if (rounded <= 0) return "";
  if (rounded < 60) return `剩余 ${rounded} 秒`;
  const mins = Math.floor(rounded / 60);
  const secs = rounded % 60;
  if (mins < 60) {
    return secs > 0 ? `剩余 ${mins} 分 ${secs} 秒` : `剩余 ${mins} 分钟`;
  }
  const hours = Math.floor(mins / 60);
  const remMins = mins % 60;
  return remMins > 0 ? `剩余 ${hours} 小时 ${remMins} 分` : `剩余 ${hours} 小时`;
}
