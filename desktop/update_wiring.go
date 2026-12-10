package main

import (
	"fmt"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"runtime"

	"txhy-meeting-desktop/internal/update"
)

// GitHub repository that publishes desktop releases (see .github/workflows/build.yml).
const (
	releaseRepoOwner = "weilimao"
	releaseRepoName  = "MeetingSummary"
	updateCacheApp   = "TXHYMeetingSummary"
	updateCacheSub   = "updates"
)

// resolveUpdateCacheDir stores downloaded installers under %LOCALAPPDATA% (machine-local, not roamed),
// isolated from the user data directory so upgrades never touch meeting data.
func resolveUpdateCacheDir() string {
	if local := os.Getenv("LOCALAPPDATA"); local != "" {
		return filepath.Join(local, updateCacheApp, updateCacheSub)
	}
	if dir, err := os.UserCacheDir(); err == nil {
		return filepath.Join(dir, updateCacheApp, updateCacheSub)
	}
	return filepath.Join(os.TempDir(), updateCacheApp+"-"+updateCacheSub)
}

// buildAppInfo describes the running desktop build for the About page.
func buildAppInfo(version string, updateSupported bool) update.AppInfo {
	repo := releaseRepoOwner + "/" + releaseRepoName
	repoURL := "https://github.com/" + repo
	return update.AppInfo{
		Version:         version,
		Repo:            repo,
		RepoURL:         repoURL,
		ReleasesURL:     repoURL + "/releases",
		IssuesURL:       repoURL + "/issues",
		Platform:        fmt.Sprintf("%s/%s", runtime.GOOS, runtime.GOARCH),
		UpdateSupported: updateSupported,
	}
}

// newUpdateManager wires the GitHub-backed updater. onInstallLaunched quits the app so the installer can replace files.
func newUpdateManager(version string, onInstallLaunched func()) (*update.Manager, error) {
	logger := log.New(os.Stderr, "[update] ", log.LstdFlags)
	source := update.NewGitHubSource(update.DefaultAPIBaseURL, releaseRepoOwner, releaseRepoName, update.NewHTTPClient(update.CheckTimeout))
	return update.NewManager(update.Config{
		CurrentVersion:    version,
		CacheDir:          resolveUpdateCacheDir(),
		Source:            source,
		Installer:         update.NewShellInstaller(update.DefaultInstallerArgs),
		DownloadClient:    update.NewHTTPClient(0),
		OnInstallLaunched: onInstallLaunched,
		Logger:            logger,
	})
}

// buildDesktopAppRoutes assembles the app-info / open-url / update routes mounted on the window-control server.
// When updater is nil (initialisation failed) only app info and link opening are exposed.
func buildDesktopAppRoutes(version string, updater *update.Manager, opener update.URLOpener) map[string]http.Handler {
	updateSupported := updater != nil && update.NewShellInstaller(update.DefaultInstallerArgs).Supported()
	info := buildAppInfo(version, updateSupported)
	infoProvider := func() update.AppInfo { return info }

	routes := map[string]http.Handler{
		update.PathAppInfo: update.AppInfoHandler(infoProvider),
	}
	if updater != nil {
		routes = update.Routes(updater, infoProvider)
	}
	routes[update.PathOpenURL] = update.OpenURLHandler(opener, []string{info.RepoURL})
	return routes
}
