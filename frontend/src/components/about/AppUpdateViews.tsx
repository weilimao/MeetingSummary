import type { AppUpdater } from "../../hooks/useAppUpdater";
import { AboutPanel } from "./AboutPanel";
import { ReleaseNotesModal } from "./ReleaseNotesModal";
import { UpdateModal } from "./UpdateModal";

interface UpdaterProps {
  updater: AppUpdater;
}

/** About tab content bound to the shared updater state. */
export function AboutView({ updater }: UpdaterProps) {
  return (
    <AboutPanel
      appInfo={updater.appInfo}
      state={updater.state}
      hasUpdate={updater.hasUpdate}
      onCheckUpdate={() => void updater.checkForUpdates()}
      onOpenUpdateModal={updater.openModal}
      onOpenReleaseNotes={() => void updater.openReleaseNotes()}
      onOpenExternal={(url) => void updater.openExternal(url)}
    />
  );
}

/** Global update dialogs; mounted once so background downloads can re-open the modal from any tab. */
export function AppUpdateDialogs({ updater }: UpdaterProps) {
  return (
    <>
      <UpdateModal
        open={updater.modalOpen}
        state={updater.state}
        isDesktop={updater.isDesktop}
        onClose={updater.closeModal}
        onRetry={() => void updater.checkForUpdates()}
        onDownload={() => void updater.startDownload()}
        onUpdateAndRestart={() => void updater.startDownloadAndInstall()}
        onSkipVersion={updater.skipVersion}
        onBackground={updater.runInBackground}
        onInstall={() => void updater.installNow()}
        onOpenExternal={(url) => void updater.openExternal(url)}
      />
      <ReleaseNotesModal
        open={updater.notesOpen}
        loading={updater.notesLoading}
        notes={updater.notes}
        onClose={updater.closeReleaseNotes}
      />
    </>
  );
}
