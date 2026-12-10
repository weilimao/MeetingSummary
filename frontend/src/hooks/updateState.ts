import type { DesktopUpdateStatus, ReleaseCheckResult, UpdateViewState } from "../types/update";

export const UPDATE_AUTO_CHECK_DELAY_MS = 5000;
export const UPDATE_POLL_INTERVAL_MS = 500;

export const EMPTY_UPDATE_STATE: UpdateViewState = {
  phase: "idle",
  currentVersion: "",
  latestVersion: "",
  releaseName: "",
  releaseNotes: "",
  releaseUrl: "",
  publishedAt: "",
  assetName: "",
  assetUrl: "",
  assetSize: 0,
  canAutoInstall: false,
  percent: 0,
  downloadedBytes: 0,
  totalBytes: 0,
  speedBps: 0,
  cached: false,
  error: "",
  checkedAt: "",
};

/** Maps the Go updater snapshot to the shared view model. */
export function fromDesktopStatus(st: DesktopUpdateStatus, fallbackVersion = ""): UpdateViewState {
  return {
    phase: st.phase,
    currentVersion: st.current_version || fallbackVersion,
    latestVersion: st.latest_version,
    releaseName: st.release_name,
    releaseNotes: st.release_notes,
    releaseUrl: st.release_url,
    publishedAt: st.published_at,
    assetName: st.asset_name,
    assetUrl: "",
    assetSize: st.asset_size,
    canAutoInstall: st.can_auto_install,
    percent: st.percent,
    downloadedBytes: st.downloaded_bytes,
    totalBytes: st.total_bytes,
    speedBps: st.speed_bps,
    cached: st.cached,
    error: st.error,
    checkedAt: st.checked_at,
  };
}

/** Maps the backend (browser mode) check result to the shared view model; auto-install is never available. */
export function fromReleaseCheck(res: Partial<ReleaseCheckResult>, fallbackVersion = ""): UpdateViewState {
  return {
    ...EMPTY_UPDATE_STATE,
    phase: res.has_update ? "available" : "latest",
    currentVersion: res.current_version || fallbackVersion,
    latestVersion: res.latest_version || "",
    releaseName: res.release_name || "",
    releaseNotes: res.release_notes || "",
    releaseUrl: res.release_url || "",
    publishedAt: res.published_at || "",
    assetName: res.asset_name || "",
    assetUrl: res.asset_url || "",
    assetSize: typeof res.asset_size === "number" ? res.asset_size : 0,
    totalBytes: typeof res.asset_size === "number" ? res.asset_size : 0,
    checkedAt: res.checked_at || "",
  };
}

export function hasPendingUpdate(state: UpdateViewState): boolean {
  return state.phase === "available" || state.phase === "downloading" || state.phase === "downloaded";
}
