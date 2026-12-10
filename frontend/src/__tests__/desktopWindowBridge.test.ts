import { afterEach, describe, expect, it, vi } from "vitest";
import { DESKTOP_BRIDGE_STORAGE_KEY, DESKTOP_TOKEN_HEADER } from "../desktop/desktopConfig";
import { createDesktopWindowBridge } from "../desktop/desktopWindowBridge";

function createMemoryStorage(): Storage {
  const store = new Map<string, string>();
  return {
    get length() {
      return store.size;
    },
    clear() {
      store.clear();
    },
    getItem(key: string) {
      return store.get(key) ?? null;
    },
    key(index: number) {
      return Array.from(store.keys())[index] ?? null;
    },
    removeItem(key: string) {
      store.delete(key);
    },
    setItem(key: string, value: string) {
      store.set(key, value);
    },
  };
}

describe("desktopWindowBridge", () => {
  afterEach(() => {
    sessionStorage.clear();
    vi.restoreAllMocks();
    window.history.replaceState(null, "", "/");
  });

  it("consumes hash credentials, stores them, and strips bridge keys from URL", () => {
    const storage = createMemoryStorage();
    const replaceState = vi.fn();
    const bridge = createDesktopWindowBridge({
      location: {
        pathname: "/",
        search: "?tab=qa",
        hash: "#txhy_ctl=http%3A%2F%2F127.0.0.1%3A54321&txhy_token=sec123&other=1",
      },
      storage,
      history: { replaceState },
      fetchFn: vi.fn(),
    });

    expect(bridge.available).toBe(true);
    expect(storage.getItem(DESKTOP_BRIDGE_STORAGE_KEY)).toBe(
      JSON.stringify({ controlUrl: "http://127.0.0.1:54321", token: "sec123" }),
    );
    expect(replaceState).toHaveBeenCalledWith(null, "", "/?tab=qa#other=1");
  });

  it("returns unavailable bridge when hash and storage both lack credentials", async () => {
    const storage = createMemoryStorage();
    const bridge = createDesktopWindowBridge({
      location: { pathname: "/", search: "", hash: "" },
      storage,
      history: { replaceState: vi.fn() },
      fetchFn: vi.fn(),
    });

    expect(bridge.available).toBe(false);
    await expect(bridge.setMode("floating")).rejects.toThrow("仅桌面客户端支持浮窗模式");
  });

  it("restores credentials from sessionStorage when URL hash is absent", () => {
    const storage = createMemoryStorage();
    storage.setItem(
      DESKTOP_BRIDGE_STORAGE_KEY,
      JSON.stringify({ controlUrl: "http://127.0.0.1:55555", token: "tok-abc" }),
    );

    const bridge = createDesktopWindowBridge({
      location: { pathname: "/", search: "", hash: "" },
      storage,
      history: { replaceState: vi.fn() },
      fetchFn: vi.fn(),
    });

    expect(bridge.available).toBe(true);
  });

  it("rejects non-loopback controlUrl in hash", () => {
    const storage = createMemoryStorage();
    const replaceState = vi.fn();
    const bridge = createDesktopWindowBridge({
      location: {
        pathname: "/",
        search: "",
        hash: "#txhy_ctl=https%3A%2F%2Fevil.example%3A54321&txhy_token=sec123",
      },
      storage,
      history: { replaceState },
      fetchFn: vi.fn(),
    });

    expect(bridge.available).toBe(false);
    expect(storage.getItem(DESKTOP_BRIDGE_STORAGE_KEY)).toBeNull();
    expect(replaceState).not.toHaveBeenCalled();
  });

  it("sends expected headers and body for setMode and surfaces 401 server errors", async () => {
    const storage = createMemoryStorage();
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ mode: "floating", capture_excluded: true, capture_supported: true }),
          { status: 200 },
        ),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ error: "无效或缺失桌面控制令牌" }), { status: 401 }),
      );

    const bridge = createDesktopWindowBridge({
      location: {
        pathname: "/",
        search: "",
        hash: "#txhy_ctl=http%3A%2F%2F127.0.0.1%3A54321&txhy_token=tok-xyz",
      },
      storage,
      history: { replaceState: vi.fn() },
      fetchFn: fetchMock as unknown as typeof fetch,
    });

    const state = await bridge.setMode("floating");
    expect(state).toEqual({
      mode: "floating",
      capture_excluded: true,
      capture_supported: true,
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "http://127.0.0.1:54321/api/window/mode",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ mode: "floating" }),
        headers: expect.objectContaining({
          "Content-Type": "application/json",
          [DESKTOP_TOKEN_HEADER]: "tok-xyz",
        }),
      }),
    );

    await expect(bridge.getState()).rejects.toThrow("桌面窗口控制失败：无效或缺失桌面控制令牌");
  });
});
