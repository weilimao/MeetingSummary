import { apiJson } from "./httpClient";
import type { BackendAppInfo, ReleaseCheckResult, ReleaseNotesPayload } from "../types/update";

export const systemApi = {
  getAppInfo: () => apiJson<BackendAppInfo>("/api/system/app-info"),
  getReleaseNotes: () => apiJson<ReleaseNotesPayload>("/api/system/release-notes"),
  checkUpdate: () => apiJson<ReleaseCheckResult>("/api/system/update/check"),
};
