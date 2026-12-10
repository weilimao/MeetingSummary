import { afterEach, describe, expect, it, vi } from "vitest";
import { DESKTOP_TOKEN_HEADER, DESKTOP_UPDATE_PATHS } from "../desktop/desktopConfig";
import { createDesktopUpdateBridge, parseDesktopUpdateStatus } from "../desktop/desktopUpdateBridge";
import { createDesktopWindowBridge } from "../desktop/desktopWindowBridge";

const creds = { controlUrl: "http://127.0.0.1:54321", token: "tok-upd" };

const statusPayload = {
  phase: "available",
  current_version: "0.1.0",
  latest_version: "0.2.0",
  release_name: "v0.2.0",
  release_notes: "### v0.2.0",
  release_url: "https://github.com/weilimao/MeetingSummary/releases/tag/v0.2.0",
  published_at: "2026-12-10T00:00:00Z",
  asset_name: "TXHYMeetingSummary-v0.2.0-windows-amd64-installer.exe",
  asset_size: 1024,
  can_auto_install: true,
  percent: 0,
  downloaded_bytes: 0,
  total_bytes: 1024,
  speed_bps: 0,
  cached: false,
  error: "",
  checked_at: "2026-12-10T00:00:01Z",
};

describe("desktopUpdateBridge", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("is unavailable and rejects every call without desktop credentials", async () => {
    const bridge = createDesktopUpdateBridge({ credentials: null, fetchFn: vi.fn() });
    expect(bridge.available).toBe(false);
    await expect(bridge.check()).rejects.toThrow("仅桌面客户端支持应用内更新");
    await expect(bridge.openUrl("https://github.com")).rejects.toThrow("仅桌面客户端支持应用内更新");
  });

  it("posts check/download/install with the desktop token and parses status", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(statusPayload), { status: 200 }));
    const bridge = createDesktopUpdateBridge({ credentials: creds, fetchFn: fetchMock as unknown as typeof fetch });

    const st = await bridge.check();
    expect(st.phase).toBe("available");
    expect(st.latest_version).toBe("0.2.0");
    expect(st.can_auto_install).toBe(true);
    expect(fetchMock).toHaveBeenCalledWith(
      `${creds.controlUrl}${DESKTOP_UPDATE_PATHS.check}`,
      expect.objectContaining({
        method: "POST",
        headers: expect.objectContaining({ [DESKTOP_TOKEN_HEADER]: "tok-upd" }),
      }),
    );

    await bridge.download();
    await bridge.install();
    const paths = fetchMock.mock.calls.map((c) => String((c as unknown[])[0]));
    expect(paths).toContain(`${creds.controlUrl}${DESKTOP_UPDATE_PATHS.download}`);
    expect(paths).toContain(`${creds.controlUrl}${DESKTOP_UPDATE_PATHS.install}`);
  });

  it("surfaces server error messages and sends open-url payload", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ error: "安装包尚未下载完成" }), { status: 409 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    const bridge = createDesktopUpdateBridge({ credentials: creds, fetchFn: fetchMock as unknown as typeof fetch });

    await expect(bridge.install()).rejects.toThrow("桌面更新服务：安装包尚未下载完成");
    await bridge.openUrl("https://github.com/weilimao/MeetingSummary/releases");
    expect(fetchMock).toHaveBeenLastCalledWith(
      `${creds.controlUrl}${DESKTOP_UPDATE_PATHS.openUrl}`,
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ url: "https://github.com/weilimao/MeetingSummary/releases" }),
      }),
    );
  });

  it("normalises unknown phases and missing fields defensively", () => {
    const st = parseDesktopUpdateStatus({ phase: "weird", percent: "x" });
    expect(st.phase).toBe("idle");
    expect(st.percent).toBe(0);
    expect(st.latest_version).toBe("");
    expect(() => parseDesktopUpdateStatus(null)).toThrow();
  });

  it("window bridge reuses pre-resolved credentials without touching URL or storage", () => {
    const replaceState = vi.fn();
    const storage = { getItem: vi.fn(), setItem: vi.fn() } as unknown as Storage;
    const bridge = createDesktopWindowBridge({
      credentials: creds,
      location: { pathname: "/", search: "", hash: "#txhy_ctl=x" },
      storage,
      history: { replaceState },
      fetchFn: vi.fn(),
    });
    expect(bridge.available).toBe(true);
    expect(replaceState).not.toHaveBeenCalled();
    expect(storage.getItem).not.toHaveBeenCalled();

    const none = createDesktopWindowBridge({ credentials: null, fetchFn: vi.fn() });
    expect(none.available).toBe(false);
  });
});
