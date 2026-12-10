import { DESKTOP_UPDATE_CHECK_TIMEOUT_MS, DESKTOP_UPDATE_PATHS } from "./desktopConfig";
import { createDesktopRequester, type DesktopBridgeCredentials } from "./desktopHttp";
import type { DesktopAppInfo, DesktopUpdateStatus, UpdatePhase } from "../types/update";

const ERROR_PREFIX = "桌面更新服务：";

const VALID_PHASES: readonly UpdatePhase[] = [
  "idle",
  "checking",
  "latest",
  "available",
  "downloading",
  "downloaded",
  "installing",
  "error",
];

export interface DesktopUpdateBridge {
  readonly available: boolean;
  getAppInfo: () => Promise<DesktopAppInfo>;
  getStatus: () => Promise<DesktopUpdateStatus>;
  check: () => Promise<DesktopUpdateStatus>;
  download: () => Promise<DesktopUpdateStatus>;
  install: () => Promise<DesktopUpdateStatus>;
  /** Opens an allow-listed project link in the system browser (WebView has no Wails bindings). */
  openUrl: (url: string) => Promise<void>;
}

export interface CreateDesktopUpdateBridgeOptions {
  credentials: DesktopBridgeCredentials | null;
  fetchFn?: typeof fetch;
}

function str(v: unknown): string {
  return typeof v === "string" ? v : "";
}

function num(v: unknown): number {
  return typeof v === "number" && Number.isFinite(v) ? v : 0;
}

export function parseDesktopUpdateStatus(payload: unknown): DesktopUpdateStatus {
  if (!payload || typeof payload !== "object") {
    throw new Error(`${ERROR_PREFIX}响应格式无效`);
  }
  const o = payload as Record<string, unknown>;
  const phase = VALID_PHASES.includes(o.phase as UpdatePhase) ? (o.phase as UpdatePhase) : "idle";
  return {
    phase,
    current_version: str(o.current_version),
    latest_version: str(o.latest_version),
    release_name: str(o.release_name),
    release_notes: str(o.release_notes),
    release_url: str(o.release_url),
    published_at: str(o.published_at),
    asset_name: str(o.asset_name),
    asset_size: num(o.asset_size),
    can_auto_install: Boolean(o.can_auto_install),
    percent: num(o.percent),
    downloaded_bytes: num(o.downloaded_bytes),
    total_bytes: num(o.total_bytes),
    speed_bps: num(o.speed_bps),
    cached: Boolean(o.cached),
    error: str(o.error),
    checked_at: str(o.checked_at),
  };
}

function parseDesktopAppInfo(payload: unknown): DesktopAppInfo {
  if (!payload || typeof payload !== "object") {
    throw new Error(`${ERROR_PREFIX}版本信息格式无效`);
  }
  const o = payload as Record<string, unknown>;
  return {
    version: str(o.version),
    repo: str(o.repo),
    repo_url: str(o.repo_url),
    releases_url: str(o.releases_url),
    issues_url: str(o.issues_url),
    platform: str(o.platform),
    update_supported: Boolean(o.update_supported),
  };
}

/** Creates the desktop updater bridge; unavailable (rejecting) outside the desktop shell. */
export function createDesktopUpdateBridge(options: CreateDesktopUpdateBridgeOptions): DesktopUpdateBridge {
  const creds = options.credentials;
  if (!creds) {
    const reject = () => Promise.reject(new Error("仅桌面客户端支持应用内更新"));
    return {
      available: false,
      getAppInfo: reject,
      getStatus: reject,
      check: reject,
      download: reject,
      install: reject,
      openUrl: reject,
    };
  }
  const fetchFn = options.fetchFn ?? window.fetch.bind(window);
  const request = createDesktopRequester(creds, fetchFn);
  const post = async (path: string, timeoutMs?: number) =>
    parseDesktopUpdateStatus(await request(path, { method: "POST" }, { errorPrefix: ERROR_PREFIX, timeoutMs }));

  return {
    available: true,
    getAppInfo: async () =>
      parseDesktopAppInfo(
        await request(DESKTOP_UPDATE_PATHS.appInfo, { method: "GET" }, { errorPrefix: ERROR_PREFIX }),
      ),
    getStatus: async () =>
      parseDesktopUpdateStatus(
        await request(DESKTOP_UPDATE_PATHS.status, { method: "GET" }, { errorPrefix: ERROR_PREFIX }),
      ),
    check: () => post(DESKTOP_UPDATE_PATHS.check, DESKTOP_UPDATE_CHECK_TIMEOUT_MS),
    download: () => post(DESKTOP_UPDATE_PATHS.download),
    install: () => post(DESKTOP_UPDATE_PATHS.install),
    openUrl: async (url: string) => {
      await request(
        DESKTOP_UPDATE_PATHS.openUrl,
        { method: "POST", body: JSON.stringify({ url }) },
        { errorPrefix: ERROR_PREFIX },
      );
    },
  };
}
