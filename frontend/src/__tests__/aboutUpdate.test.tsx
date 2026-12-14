import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { App as AntdApp } from "antd";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AboutView, AppUpdateDialogs } from "../components/about/AppUpdateViews";
import { buildWorkbenchNavItems } from "../components/layout/workbenchNav";
import type { DesktopUpdateBridge } from "../desktop/desktopUpdateBridge";
import { useAppUpdater, type UseAppUpdaterOptions } from "../hooks/useAppUpdater";
import type { DesktopUpdateStatus, ReleaseCheckResult } from "../types/update";

function makeStatus(overrides: Partial<DesktopUpdateStatus>): DesktopUpdateStatus {
  return {
    phase: "idle",
    current_version: "0.1.0",
    latest_version: "",
    release_name: "",
    release_notes: "",
    release_url: "",
    published_at: "",
    asset_name: "",
    asset_size: 0,
    can_auto_install: false,
    percent: 0,
    downloaded_bytes: 0,
    total_bytes: 0,
    speed_bps: 0,
    cached: false,
    error: "",
    checked_at: "",
    ...overrides,
  };
}

const AVAILABLE = makeStatus({
  phase: "available",
  latest_version: "0.2.0",
  release_notes: "### v0.2.0\n- 新增关于页",
  release_url: "https://github.com/weilimao/MeetingSummary/releases/tag/v0.2.0",
  asset_name: "TXHYMeetingSummary-v0.2.0-windows-amd64-installer.exe",
  asset_size: 2048,
  total_bytes: 2048,
  can_auto_install: true,
});

function makeApi(check?: () => Promise<ReleaseCheckResult>) {
  return {
    getAppInfo: vi.fn(async () => ({
      version: "0.1.0",
      repo: "weilimao/MeetingSummary",
      repo_url: "https://github.com/weilimao/MeetingSummary",
      releases_url: "https://github.com/weilimao/MeetingSummary/releases",
      issues_url: "https://github.com/weilimao/MeetingSummary/issues",
      packaged: false,
    })),
    getReleaseNotes: vi.fn(async () => ({ version: "0.1.0", content: "### v0.1.0 更新日志\n- 首个版本" })),
    checkUpdate: vi.fn(
      check ??
        (async () => ({
          current_version: "0.1.0",
          latest_version: "0.1.0",
          has_update: false,
          release_name: "",
          release_notes: "",
          release_url: "",
          published_at: "",
          asset_name: "",
          asset_url: "",
          asset_size: 0,
          checked_at: "",
        })),
    ),
  };
}

function unavailableBridge(): DesktopUpdateBridge {
  const reject = () => Promise.reject(new Error("仅桌面客户端支持应用内更新"));
  return { available: false, getAppInfo: reject, getStatus: reject, check: reject, download: reject, install: reject, openUrl: reject };
}

function Harness({ bridge, options }: { bridge: DesktopUpdateBridge; options: UseAppUpdaterOptions }) {
  const updater = useAppUpdater(bridge, options);
  return (
    <>
      <span data-testid="badge">{updater.hasUpdate ? "has-update" : "no-update"}</span>
      <AboutView updater={updater} />
      <AppUpdateDialogs updater={updater} />
    </>
  );
}

function renderHarness(bridge: DesktopUpdateBridge, options: UseAppUpdaterOptions) {
  return render(
    <AntdApp>
      <Harness bridge={bridge} options={options} />
    </AntdApp>,
  );
}

describe("About page and in-app update flow", () => {
  afterEach(() => {
    window.localStorage.clear();
    vi.restoreAllMocks();
  });

  it("desktop: check -> one-click update and restart auto-installs after download", async () => {
    let statusCalls = 0;
    const bridge: DesktopUpdateBridge = {
      available: true,
      getAppInfo: vi.fn(async () => ({
        version: "0.1.0",
        repo: "weilimao/MeetingSummary",
        repo_url: "https://github.com/weilimao/MeetingSummary",
        releases_url: "https://github.com/weilimao/MeetingSummary/releases",
        issues_url: "https://github.com/weilimao/MeetingSummary/issues",
        platform: "windows/amd64",
        update_supported: true,
      })),
      getStatus: vi.fn(async () => {
        statusCalls += 1;
        if (statusCalls === 1) return makeStatus({});
        if (statusCalls === 2) return { ...AVAILABLE, phase: "downloading" as const, percent: 50, downloaded_bytes: 1024 };
        return { ...AVAILABLE, phase: "downloaded" as const, percent: 100, downloaded_bytes: 2048 };
      }),
      check: vi.fn(async () => AVAILABLE),
      download: vi.fn(async () => ({ ...AVAILABLE, phase: "downloading" as const })),
      install: vi.fn(async () => ({ ...AVAILABLE, phase: "installing" as const, percent: 100 })),
      openUrl: vi.fn(async () => undefined),
    };
    const api = makeApi();
    renderHarness(bridge, { autoCheckDelayMs: 0, pollIntervalMs: 20, api });

    expect(await screen.findByText("Windows 桌面客户端")).toBeInTheDocument();
    expect(await screen.findByText("windows/amd64")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /检查更新/ }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("发现新版本 v0.2.0")).toBeInTheDocument();
    expect(within(dialog).getByText("新增关于页")).toBeInTheDocument();
    expect(screen.getByTestId("badge").textContent).toBe("has-update");

    fireEvent.click(screen.getByRole("button", { name: /立即更新并重启/ }));
    expect(bridge.download).toHaveBeenCalledTimes(1);
    expect(await screen.findByText(/正在启动安装程序，应用即将退出完成升级/, {}, { timeout: 3000 })).toBeInTheDocument();
    expect(bridge.install).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: /GitHub 发布页/ }));
    await waitFor(() =>
      expect(bridge.openUrl).toHaveBeenCalledWith("https://github.com/weilimao/MeetingSummary/releases"),
    );
  });

  it("desktop: background download cancels auto-install and re-opens the modal once the installer is ready", async () => {
    let statusCalls = 0;
    const bridge: DesktopUpdateBridge = {
      available: true,
      getAppInfo: vi.fn(async () => ({
        version: "0.1.0",
        repo: "",
        repo_url: "",
        releases_url: "",
        issues_url: "",
        platform: "windows/amd64",
        update_supported: true,
      })),
      getStatus: vi.fn(async () => {
        statusCalls += 1;
        if (statusCalls === 1) return makeStatus({});
        if (statusCalls < 4) return { ...AVAILABLE, phase: "downloading" as const, percent: 30 };
        return { ...AVAILABLE, phase: "downloaded" as const, percent: 100 };
      }),
      check: vi.fn(async () => AVAILABLE),
      download: vi.fn(async () => ({ ...AVAILABLE, phase: "downloading" as const })),
      install: vi.fn(async () => ({ ...AVAILABLE, phase: "installing" as const, percent: 100 })),
      openUrl: vi.fn(async () => undefined),
    };
    renderHarness(bridge, { autoCheckDelayMs: 0, pollIntervalMs: 30, api: makeApi() });

    fireEvent.click(await screen.findByRole("button", { name: /检查更新/ }));
    fireEvent.click(await screen.findByRole("button", { name: /立即更新并重启/ }));
    fireEvent.click(await screen.findByRole("button", { name: /后台下载/ }));
    await waitFor(() => expect(screen.queryByRole("button", { name: /后台下载/ })).not.toBeInTheDocument());

    const installBtn = await screen.findByRole("button", { name: /立即安装/ }, { timeout: 3000 });
    expect(bridge.install).not.toHaveBeenCalled();
    fireEvent.click(installBtn);
    await waitFor(() => expect(bridge.install).toHaveBeenCalledTimes(1));
  });

  it("desktop: silent startup check auto-opens modal unless suppressed or skipped", async () => {
    const bridge: DesktopUpdateBridge = {
      available: true,
      getAppInfo: vi.fn(async () => ({
        version: "0.1.0",
        repo: "weilimao/MeetingSummary",
        repo_url: "",
        releases_url: "",
        issues_url: "",
        platform: "windows/amd64",
        update_supported: true,
      })),
      getStatus: vi.fn(async () => makeStatus({})),
      check: vi.fn(async () => AVAILABLE),
      download: vi.fn(async () => AVAILABLE),
      install: vi.fn(async () => AVAILABLE),
      openUrl: vi.fn(async () => undefined),
    };
    const onUpdateFound = vi.fn();

    // 1. Default desktop startup auto-opens modal without calling fallback toast
    const first = renderHarness(bridge, { autoCheckDelayMs: 10, api: makeApi(), onUpdateFound });
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("发现新版本 v0.2.0")).toBeInTheDocument();
    expect(onUpdateFound).not.toHaveBeenCalled();

    // 2. Skipping version suppresses future startup popups for the same version
    fireEvent.click(within(dialog).getByRole("button", { name: /跳过此版本/ }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    first.unmount();

    const skippedRun = renderHarness(bridge, { autoCheckDelayMs: 10, api: makeApi(), onUpdateFound });
    await waitFor(() => expect(onUpdateFound).toHaveBeenCalledWith("0.2.0"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    skippedRun.unmount();

    // 3. Active meeting recording suppresses popup even when not skipped
    window.localStorage.clear();
    onUpdateFound.mockClear();
    renderHarness(bridge, { autoCheckDelayMs: 10, suppressAutoPopup: true, api: makeApi(), onUpdateFound });
    await waitFor(() => expect(onUpdateFound).toHaveBeenCalledWith("0.2.0"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("browser: check shows manual download link and release notes modal", async () => {
    const openWindow = vi.fn();
    const api = makeApi(async () => ({
      current_version: "0.1.0",
      latest_version: "0.3.0",
      has_update: true,
      release_name: "v0.3.0",
      release_notes: "### v0.3.0\n- 浏览器更新",
      release_url: "https://github.com/weilimao/MeetingSummary/releases/tag/v0.3.0",
      published_at: "",
      asset_name: "x-installer.exe",
      asset_url: "https://github.com/weilimao/MeetingSummary/releases/download/v0.3.0/x-installer.exe",
      asset_size: 0,
      checked_at: "",
    }));
    renderHarness(unavailableBridge(), { autoCheckDelayMs: 0, api, openWindow });

    expect(await screen.findByText("浏览器模式")).toBeInTheDocument();
    expect(await screen.findByLabelText("当前版本")).toHaveTextContent("v0.1.0");

    fireEvent.click(screen.getByRole("button", { name: /检查更新/ }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("发现新版本 v0.3.0")).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: /立即下载/ })).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: /前往下载页/ }));
    expect(openWindow).toHaveBeenCalledWith("https://github.com/weilimao/MeetingSummary/releases/tag/v0.3.0");

    fireEvent.click(within(dialog).getByRole("button", { name: /稍\s*后/ }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /更新日志/ }));
    const notesDialog = await screen.findByRole("dialog");
    expect(within(notesDialog).getByText("更新日志（当前 v0.1.0）")).toBeInTheDocument();
    expect(await within(notesDialog).findByText("首个版本")).toBeInTheDocument();
    expect(api.getReleaseNotes).toHaveBeenCalledTimes(1);
  });

  it("silent startup check notifies on update and swallows failures", async () => {
    const onUpdateFound = vi.fn();
    const api = makeApi(async () => ({
      current_version: "0.1.0",
      latest_version: "0.2.0",
      has_update: true,
      release_name: "",
      release_notes: "",
      release_url: "",
      published_at: "",
      asset_name: "",
      asset_url: "",
      asset_size: 0,
      checked_at: "",
    }));
    const { unmount } = renderHarness(unavailableBridge(), { autoCheckDelayMs: 10, api, onUpdateFound });
    await waitFor(() => expect(onUpdateFound).toHaveBeenCalledWith("0.2.0"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByText("发现新版本 v0.2.0")).toBeInTheDocument();
    unmount();

    const failingApi = makeApi(async () => {
      throw new Error("GitHub API 访问频率受限，请稍后再试");
    });
    renderHarness(unavailableBridge(), { autoCheckDelayMs: 10, api: failingApi, onUpdateFound: vi.fn() });
    await waitFor(() => expect(failingApi.checkUpdate).toHaveBeenCalledTimes(1));
    expect(screen.queryByText(/频率受限/)).not.toBeInTheDocument();
    expect(screen.getByText("尚未检查更新")).toBeInTheDocument();
  });

  it("manual check failure shows error with retry", async () => {
    const api = makeApi(async () => {
      throw new Error("无法连接 GitHub 检查更新");
    });
    renderHarness(unavailableBridge(), { autoCheckDelayMs: 0, api });
    fireEvent.click(await screen.findByRole("button", { name: /检查更新/ }));
    expect(await screen.findByText("更新失败")).toBeInTheDocument();
    expect(screen.getAllByText(/无法连接 GitHub 检查更新/).length).toBeGreaterThanOrEqual(1);
    fireEvent.click(screen.getByRole("button", { name: /重\s*试/ }));
    await waitFor(() => expect(api.checkUpdate).toHaveBeenCalledTimes(2));
  });

  it("includes about tab in both desktop and compact nav bars", () => {
    expect(buildWorkbenchNavItems(true).map((i) => i.key)).toContain("about");
    expect(buildWorkbenchNavItems(false).map((i) => i.key)).toContain("about");
  });

  it("desktop: renders macOS label when platform starts with darwin", async () => {
    const bridge: DesktopUpdateBridge = {
      available: true,
      getAppInfo: vi.fn(async () => ({
        version: "0.2.0",
        repo: "weilimao/MeetingSummary",
        repo_url: "https://github.com/weilimao/MeetingSummary",
        releases_url: "https://github.com/weilimao/MeetingSummary/releases",
        issues_url: "https://github.com/weilimao/MeetingSummary/issues",
        platform: "darwin/arm64",
        update_supported: false,
      })),
      getStatus: vi.fn(async () => makeStatus({})),
      check: vi.fn(async () => makeStatus({})),
      download: vi.fn(async () => makeStatus({})),
      install: vi.fn(async () => makeStatus({})),
      openUrl: vi.fn(async () => undefined),
    };
    renderHarness(bridge, { autoCheckDelayMs: 0, api: makeApi() });
    expect(await screen.findByText("macOS 桌面客户端")).toBeInTheDocument();
    expect(await screen.findByText("darwin/arm64")).toBeInTheDocument();
  });
});
