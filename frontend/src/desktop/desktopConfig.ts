export const DESKTOP_BRIDGE_HASH_KEYS = {
  controlUrl: "txhy_ctl",
  token: "txhy_token",
} as const;

export const DESKTOP_BRIDGE_STORAGE_KEY = "txhy.desktopBridge";
export const DESKTOP_TOKEN_HEADER = "X-Desktop-Token";

export const DESKTOP_WINDOW_PATHS = {
  state: "/api/window/state",
  mode: "/api/window/mode",
} as const;

export const DESKTOP_REQUEST_TIMEOUT_MS = 5000;
export const DESKTOP_CONTROL_URL_PREFIX = "http://127.0.0.1:";

/** Desktop shell (Go) app-info & in-app update routes, mounted on the same token-protected control server. */
export const DESKTOP_UPDATE_PATHS = {
  appInfo: "/api/app/info",
  status: "/api/update/status",
  check: "/api/update/check",
  download: "/api/update/download",
  install: "/api/update/install",
  openUrl: "/api/app/open-url",
} as const;

/** GitHub release lookups can be slow behind proxies; allow longer than window-control calls. */
export const DESKTOP_UPDATE_CHECK_TIMEOUT_MS = 25000;
