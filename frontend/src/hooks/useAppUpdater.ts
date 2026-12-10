import { useCallback, useEffect, useRef, useState } from "react";
import { systemApi } from "../api/systemApi";
import type { DesktopUpdateBridge } from "../desktop/desktopUpdateBridge";
import type { AppInfoView, ReleaseNotesPayload, UpdateViewState } from "../types/update";
import {
  EMPTY_UPDATE_STATE,
  UPDATE_AUTO_CHECK_DELAY_MS,
  UPDATE_POLL_INTERVAL_MS,
  fromDesktopStatus,
  fromReleaseCheck,
  hasPendingUpdate,
} from "./updateState";

type SystemApiLike = Pick<typeof systemApi, "getAppInfo" | "getReleaseNotes" | "checkUpdate">;

export interface UseAppUpdaterOptions {
  /** Delay before the silent startup check; 0 disables it. */
  autoCheckDelayMs?: number;
  pollIntervalMs?: number;
  api?: SystemApiLike;
  /** Invoked when a silent (startup) check finds a newer version. */
  onUpdateFound?: (version: string) => void;
  /** Browser-mode link opener (desktop uses the bridge so links open in the system browser). */
  openWindow?: (url: string) => void;
}

const INITIAL_APP_INFO: AppInfoView = {
  version: "",
  repoUrl: "",
  releasesUrl: "",
  issuesUrl: "",
  platform: "",
  runtime: "browser",
  autoUpdateSupported: false,
};

function defaultOpenWindow(url: string) {
  window.open(url, "_blank", "noopener,noreferrer");
}

export function useAppUpdater(bridge: DesktopUpdateBridge, options: UseAppUpdaterOptions = {}) {
  const {
    autoCheckDelayMs = UPDATE_AUTO_CHECK_DELAY_MS,
    pollIntervalMs = UPDATE_POLL_INTERVAL_MS,
    api = systemApi,
    onUpdateFound,
    openWindow = defaultOpenWindow,
  } = options;
  const isDesktop = bridge.available;

  const [appInfo, setAppInfo] = useState<AppInfoView>({ ...INITIAL_APP_INFO, runtime: isDesktop ? "desktop" : "browser" });
  const [state, setState] = useState<UpdateViewState>(EMPTY_UPDATE_STATE);
  const [modalOpen, setModalOpen] = useState(false);
  const [notes, setNotes] = useState<ReleaseNotesPayload | null>(null);
  const [notesOpen, setNotesOpen] = useState(false);
  const [notesLoading, setNotesLoading] = useState(false);

  const mountedRef = useRef(true);
  const backgroundRef = useRef(false);
  const pollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const versionRef = useRef("");
  const onUpdateFoundRef = useRef(onUpdateFound);
  onUpdateFoundRef.current = onUpdateFound;

  const stopPolling = useCallback(() => {
    if (pollTimerRef.current !== null) {
      clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  const applyDesktopStatus = useCallback(
    (next: UpdateViewState) => {
      if (!mountedRef.current) return;
      setState(next);
      if (next.phase !== "downloading") {
        stopPolling();
        if (next.phase === "downloaded" && backgroundRef.current) {
          backgroundRef.current = false;
          setModalOpen(true);
        }
      }
    },
    [stopPolling],
  );

  const startPolling = useCallback(() => {
    if (!isDesktop || pollTimerRef.current !== null) return;
    pollTimerRef.current = setInterval(() => {
      bridge
        .getStatus()
        .then((st) => applyDesktopStatus(fromDesktopStatus(st, versionRef.current)))
        .catch((err) => console.warn("[updater] 轮询下载进度失败", err));
    }, pollIntervalMs);
  }, [applyDesktopStatus, bridge, isDesktop, pollIntervalMs]);

  // Load version info; desktop also restores an in-flight download after a page reload.
  useEffect(() => {
    mountedRef.current = true;
    const loadInfo = async () => {
      try {
        const backend = await api.getAppInfo();
        if (!mountedRef.current) return;
        versionRef.current = versionRef.current || backend.version;
        setAppInfo((prev) => ({
          ...prev,
          version: prev.version || backend.version,
          repoUrl: prev.repoUrl || backend.repo_url,
          releasesUrl: prev.releasesUrl || backend.releases_url,
          issuesUrl: prev.issuesUrl || backend.issues_url,
        }));
      } catch (err) {
        console.warn("[updater] 获取后端版本信息失败", err);
      }
      if (!isDesktop) return;
      try {
        const info = await bridge.getAppInfo();
        if (!mountedRef.current) return;
        versionRef.current = info.version || versionRef.current;
        setAppInfo({
          version: info.version,
          repoUrl: info.repo_url,
          releasesUrl: info.releases_url,
          issuesUrl: info.issues_url,
          platform: info.platform,
          runtime: "desktop",
          autoUpdateSupported: info.update_supported,
        });
        const st = await bridge.getStatus();
        if (!mountedRef.current || st.phase === "idle") return;
        setState(fromDesktopStatus(st, versionRef.current));
        if (st.phase === "downloading") startPolling();
      } catch (err) {
        console.warn("[updater] 获取桌面端版本信息失败", err);
      }
    };
    void loadInfo();
    return () => {
      mountedRef.current = false;
      stopPolling();
    };
  }, [api, bridge, isDesktop, startPolling, stopPolling]);

  const checkForUpdates = useCallback(
    async ({ silent = false }: { silent?: boolean } = {}) => {
      if (state.phase === "downloading" || state.phase === "installing") {
        if (!silent) setModalOpen(true);
        return;
      }
      const previous = state;
      setState((prev) => ({ ...prev, phase: "checking", error: "", currentVersion: prev.currentVersion || versionRef.current }));
      if (!silent) setModalOpen(true);
      try {
        const next = isDesktop
          ? fromDesktopStatus(await bridge.check(), versionRef.current)
          : fromReleaseCheck(await api.checkUpdate(), versionRef.current);
        if (!mountedRef.current) return;
        setState(next);
        if (silent && hasPendingUpdate(next) && next.latestVersion) {
          onUpdateFoundRef.current?.(next.latestVersion);
        }
      } catch (err) {
        if (!mountedRef.current) return;
        if (silent) {
          // Silent startup checks never surface network / rate-limit errors to the user.
          console.warn("[updater] 后台检查更新失败", err);
          setState(previous);
          return;
        }
        setState((prev) => ({ ...prev, phase: "error", error: (err as Error).message }));
      }
    },
    [api, bridge, isDesktop, state],
  );

  // Silent startup check.
  const autoCheckedRef = useRef(false);
  const checkRef = useRef(checkForUpdates);
  checkRef.current = checkForUpdates;
  useEffect(() => {
    if (autoCheckDelayMs <= 0 || autoCheckedRef.current) return undefined;
    const timer = setTimeout(() => {
      autoCheckedRef.current = true;
      void checkRef.current({ silent: true });
    }, autoCheckDelayMs);
    return () => clearTimeout(timer);
  }, [autoCheckDelayMs]);

  const startDownload = useCallback(async () => {
    if (!isDesktop) return;
    try {
      const st = await bridge.download();
      applyDesktopStatus(fromDesktopStatus(st, versionRef.current));
      if (st.phase === "downloading") startPolling();
    } catch (err) {
      setState((prev) => ({ ...prev, phase: "error", error: (err as Error).message }));
    }
  }, [applyDesktopStatus, bridge, isDesktop, startPolling]);

  const runInBackground = useCallback(() => {
    backgroundRef.current = true;
    setModalOpen(false);
  }, []);

  const installNow = useCallback(async () => {
    if (!isDesktop) return;
    try {
      const st = await bridge.install();
      setState(fromDesktopStatus(st, versionRef.current));
    } catch (err) {
      setState((prev) => ({ ...prev, error: (err as Error).message }));
    }
  }, [bridge, isDesktop]);

  const openExternal = useCallback(
    async (url: string) => {
      if (!url) return;
      if (isDesktop) {
        try {
          await bridge.openUrl(url);
          return;
        } catch (err) {
          console.warn("[updater] 桌面端打开链接失败，回退到浏览器窗口", err);
        }
      }
      openWindow(url);
    },
    [bridge, isDesktop, openWindow],
  );

  const openReleaseNotes = useCallback(async () => {
    setNotesOpen(true);
    if (notes) return;
    setNotesLoading(true);
    try {
      const payload = await api.getReleaseNotes();
      if (mountedRef.current) setNotes(payload);
    } catch (err) {
      if (mountedRef.current) setNotes({ version: versionRef.current, content: `更新日志加载失败：${(err as Error).message}` });
    } finally {
      if (mountedRef.current) setNotesLoading(false);
    }
  }, [api, notes]);

  const closeModal = useCallback(() => {
    if (state.phase === "downloading") {
      runInBackground();
      return;
    }
    setModalOpen(false);
  }, [runInBackground, state.phase]);

  return {
    isDesktop,
    appInfo,
    state,
    hasUpdate: hasPendingUpdate(state),
    modalOpen,
    notes,
    notesOpen,
    notesLoading,
    checkForUpdates,
    startDownload,
    runInBackground,
    installNow,
    openExternal,
    openReleaseNotes,
    closeReleaseNotes: () => setNotesOpen(false),
    openModal: () => setModalOpen(true),
    closeModal,
  };
}

export type AppUpdater = ReturnType<typeof useAppUpdater>;
