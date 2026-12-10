import {
  DESKTOP_BRIDGE_HASH_KEYS,
  DESKTOP_BRIDGE_STORAGE_KEY,
  DESKTOP_CONTROL_URL_PREFIX,
  DESKTOP_WINDOW_PATHS,
} from "./desktopConfig";
import { createDesktopRequester, type DesktopBridgeCredentials } from "./desktopHttp";

export type { DesktopBridgeCredentials } from "./desktopHttp";

export type DesktopWindowMode = "normal" | "floating";

export interface DesktopWindowState {
  mode: DesktopWindowMode;
  capture_excluded: boolean;
  capture_supported: boolean;
}

export interface DesktopWindowBridge {
  readonly available: boolean;
  getState: () => Promise<DesktopWindowState>;
  setMode: (mode: DesktopWindowMode) => Promise<DesktopWindowState>;
}

export interface CreateDesktopBridgeOptions {
  location?: Pick<Location, "hash" | "pathname" | "search">;
  storage?: Storage;
  history?: Pick<History, "replaceState">;
  fetchFn?: typeof fetch;
  /**
   * Pre-resolved credentials shared across desktop bridges (window + update).
   * When provided (including null) the URL hash / sessionStorage are not consumed again.
   */
  credentials?: DesktopBridgeCredentials | null;
}

/** Resolve credentials from explicit options or by consuming URL hash / sessionStorage. */
export function resolveDesktopBridgeCredentials(
  options: CreateDesktopBridgeOptions = {},
): DesktopBridgeCredentials | null {
  if (options.credentials !== undefined) return options.credentials;
  const loc = options.location ?? window.location;
  const storage = options.storage ?? window.sessionStorage;
  const hist = options.history ?? window.history;
  return consumeDesktopBridgeCredentials(loc, storage, hist);
}

function isValidCredentials(controlUrl: unknown, token: unknown): boolean {
  return (
    typeof controlUrl === "string" &&
    controlUrl.startsWith(DESKTOP_CONTROL_URL_PREFIX) &&
    typeof token === "string" &&
    token.trim().length > 0
  );
}

function parseDesktopWindowState(payload: unknown): DesktopWindowState {
  if (!payload || typeof payload !== "object") {
    throw new Error("桌面窗口控制响应格式无效");
  }
  const obj = payload as Record<string, unknown>;
  if (obj.mode !== "normal" && obj.mode !== "floating") {
    throw new Error("桌面窗口状态 mode 字段无效");
  }
  return {
    mode: obj.mode,
    capture_excluded: Boolean(obj.capture_excluded),
    capture_supported: Boolean(obj.capture_supported),
  };
}

export function consumeDesktopBridgeCredentials(
  loc: Pick<Location, "hash" | "pathname" | "search">,
  storage: Storage,
  history: Pick<History, "replaceState">,
): DesktopBridgeCredentials | null {
  const rawHash = loc.hash.startsWith("#") ? loc.hash.slice(1) : loc.hash;
  if (rawHash) {
    const params = new URLSearchParams(rawHash);
    const controlUrl = params.get(DESKTOP_BRIDGE_HASH_KEYS.controlUrl);
    const token = params.get(DESKTOP_BRIDGE_HASH_KEYS.token);
    if (isValidCredentials(controlUrl, token) && controlUrl && token) {
      const creds: DesktopBridgeCredentials = {
        controlUrl: controlUrl.replace(/\/+$/, ""),
        token,
      };
      try {
        storage.setItem(DESKTOP_BRIDGE_STORAGE_KEY, JSON.stringify(creds));
      } catch {
        // Ignore storage write errors (e.g. restricted webview contexts)
      }
      params.delete(DESKTOP_BRIDGE_HASH_KEYS.controlUrl);
      params.delete(DESKTOP_BRIDGE_HASH_KEYS.token);
      const rest = params.toString();
      const nextUrl = `${loc.pathname}${loc.search}${rest ? `#${rest}` : ""}`;
      try {
        history.replaceState(null, "", nextUrl);
      } catch {
        // Ignore history errors
      }
      return creds;
    }
  }

  try {
    const saved = storage.getItem(DESKTOP_BRIDGE_STORAGE_KEY);
    if (!saved) return null;
    const parsed = JSON.parse(saved) as Partial<DesktopBridgeCredentials>;
    if (isValidCredentials(parsed.controlUrl, parsed.token) && parsed.controlUrl && parsed.token) {
      return {
        controlUrl: parsed.controlUrl.replace(/\/+$/, ""),
        token: parsed.token,
      };
    }
  } catch {
    return null;
  }
  return null;
}

export function createDesktopWindowBridge(
  options: CreateDesktopBridgeOptions = {},
): DesktopWindowBridge {
  const fetchFn = options.fetchFn ?? window.fetch.bind(window);

  const creds = resolveDesktopBridgeCredentials(options);
  if (!creds) {
    const rejectUnsupported = () => Promise.reject(new Error("仅桌面客户端支持浮窗模式"));
    return {
      available: false,
      getState: rejectUnsupported,
      setMode: rejectUnsupported,
    };
  }

  const requester = createDesktopRequester(creds, fetchFn);
  const request = async (path: string, init?: RequestInit): Promise<DesktopWindowState> =>
    parseDesktopWindowState(await requester(path, init, { errorPrefix: "桌面窗口控制失败：" }));

  return {
    available: true,
    getState: () => request(DESKTOP_WINDOW_PATHS.state, { method: "GET" }),
    setMode: (mode: DesktopWindowMode) =>
      request(DESKTOP_WINDOW_PATHS.mode, {
        method: "POST",
        body: JSON.stringify({ mode }),
      }),
  };
}
