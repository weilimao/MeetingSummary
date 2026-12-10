/** Unified updater phase shared by desktop (Go updater) and browser (backend check) modes. */
export type UpdatePhase =
  | "idle"
  | "checking"
  | "latest"
  | "available"
  | "downloading"
  | "downloaded"
  | "installing"
  | "error";

/** Snapshot returned by the desktop shell /api/update/* routes. */
export interface DesktopUpdateStatus {
  phase: UpdatePhase;
  current_version: string;
  latest_version: string;
  release_name: string;
  release_notes: string;
  release_url: string;
  published_at: string;
  asset_name: string;
  asset_size: number;
  can_auto_install: boolean;
  percent: number;
  downloaded_bytes: number;
  total_bytes: number;
  speed_bps: number;
  cached: boolean;
  error: string;
  checked_at: string;
}

/** Desktop shell GET /api/app/info. */
export interface DesktopAppInfo {
  version: string;
  repo: string;
  repo_url: string;
  releases_url: string;
  issues_url: string;
  platform: string;
  update_supported: boolean;
}

/** Backend GET /api/system/app-info. */
export interface BackendAppInfo {
  version: string;
  repo: string;
  repo_url: string;
  releases_url: string;
  issues_url: string;
  packaged: boolean;
}

/** Backend GET /api/system/update/check (browser / source-run mode). */
export interface ReleaseCheckResult {
  current_version: string;
  latest_version: string;
  has_update: boolean;
  release_name: string;
  release_notes: string;
  release_url: string;
  published_at: string;
  asset_name: string;
  asset_url: string;
  asset_size: number;
  checked_at: string;
}

/** Backend GET /api/system/release-notes. */
export interface ReleaseNotesPayload {
  version: string;
  content: string;
}

/** Merged app information rendered on the About page. */
export interface AppInfoView {
  version: string;
  repoUrl: string;
  releasesUrl: string;
  issuesUrl: string;
  platform: string;
  runtime: "desktop" | "browser";
  autoUpdateSupported: boolean;
}

/** Normalised updater state consumed by AboutPanel / UpdateModal. */
export interface UpdateViewState {
  phase: UpdatePhase;
  currentVersion: string;
  latestVersion: string;
  releaseName: string;
  releaseNotes: string;
  releaseUrl: string;
  publishedAt: string;
  assetName: string;
  assetUrl: string;
  assetSize: number;
  canAutoInstall: boolean;
  percent: number;
  downloadedBytes: number;
  totalBytes: number;
  speedBps: number;
  cached: boolean;
  error: string;
  checkedAt: string;
}
