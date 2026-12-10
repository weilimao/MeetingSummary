import { DESKTOP_REQUEST_TIMEOUT_MS, DESKTOP_TOKEN_HEADER } from "./desktopConfig";

export interface DesktopBridgeCredentials {
  controlUrl: string;
  token: string;
}

export interface DesktopRequestOptions {
  /** Prefix prepended to server/HTTP error messages, e.g. "桌面窗口控制失败：". */
  errorPrefix: string;
  timeoutMs?: number;
}

export type DesktopRequester = (
  path: string,
  init: RequestInit | undefined,
  options: DesktopRequestOptions,
) => Promise<unknown>;

/**
 * Builds a JSON requester bound to the desktop control server credentials.
 * Adds the X-Desktop-Token header, enforces a timeout, and maps `{ error }` payloads to Error messages.
 */
export function createDesktopRequester(
  creds: DesktopBridgeCredentials,
  fetchFn: typeof fetch,
): DesktopRequester {
  return async (path, init, options) => {
    const controller = new AbortController();
    const timer = globalThis.setTimeout(
      () => controller.abort(),
      options.timeoutMs ?? DESKTOP_REQUEST_TIMEOUT_MS,
    );
    try {
      const res = await fetchFn(`${creds.controlUrl}${path}`, {
        ...init,
        signal: controller.signal,
        headers: {
          "Content-Type": "application/json",
          [DESKTOP_TOKEN_HEADER]: creds.token,
          ...(init?.headers || {}),
        },
      });
      const text = await res.text();
      let data: unknown = null;
      if (text) {
        try {
          data = JSON.parse(text);
        } catch {
          data = null;
        }
      }
      if (!res.ok) {
        const msg =
          data && typeof data === "object" && typeof (data as { error?: unknown }).error === "string"
            ? (data as { error: string }).error
            : `HTTP ${res.status}`;
        throw new Error(`${options.errorPrefix}${msg}`);
      }
      return data;
    } catch (err) {
      if ((err as Error)?.name === "AbortError") {
        throw new Error(`${options.errorPrefix}请求超时`);
      }
      throw err;
    } finally {
      globalThis.clearTimeout(timer);
    }
  };
}
