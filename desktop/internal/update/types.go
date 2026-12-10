package update

import (
	"context"
	"errors"
)

var (
	// ErrNoRelease indicates the repository has not published any release yet.
	ErrNoRelease = errors.New("仓库尚未发布任何正式版本")
	// ErrRateLimited indicates GitHub API anonymous quota exhaustion.
	ErrRateLimited = errors.New("GitHub API 访问频率受限，请稍后再试")
	// ErrNoUpdateAvailable indicates download/install was requested without a newer release.
	ErrNoUpdateAvailable = errors.New("当前没有可下载的新版本，请先检查更新")
	// ErrNoInstallerAsset indicates the release has no installer for this platform.
	ErrNoInstallerAsset = errors.New("该版本未提供当前平台的安装包，请前往发布页手动下载")
	// ErrBusy indicates a download or installation is already in progress.
	ErrBusy = errors.New("更新任务正在进行中，请稍候")
	// ErrNotDownloaded indicates install was requested before the installer finished downloading.
	ErrNotDownloaded = errors.New("安装包尚未下载完成")
	// ErrInstallerCorrupted indicates the cached installer failed integrity verification.
	ErrInstallerCorrupted = errors.New("安装包校验失败，请重新下载")
	// ErrInstallUnsupported indicates the current OS cannot run the automatic installer.
	ErrInstallUnsupported = errors.New("当前系统暂不支持应用内自动安装，请前往发布页手动下载")
)

// Phase enumerates the updater state machine stages exposed to the UI.
type Phase string

const (
	PhaseIdle        Phase = "idle"
	PhaseChecking    Phase = "checking"
	PhaseLatest      Phase = "latest"
	PhaseAvailable   Phase = "available"
	PhaseDownloading Phase = "downloading"
	PhaseDownloaded  Phase = "downloaded"
	PhaseInstalling  Phase = "installing"
	PhaseError       Phase = "error"
)

// ReleaseAsset is a downloadable file attached to a GitHub release.
type ReleaseAsset struct {
	Name               string `json:"name"`
	BrowserDownloadURL string `json:"browser_download_url"`
	Size               int64  `json:"size"`
}

// Release is the subset of GitHub release metadata required by the updater.
type Release struct {
	TagName     string         `json:"tag_name"`
	Name        string         `json:"name"`
	Body        string         `json:"body"`
	HTMLURL     string         `json:"html_url"`
	PublishedAt string         `json:"published_at"`
	Draft       bool           `json:"draft"`
	Prerelease  bool           `json:"prerelease"`
	Assets      []ReleaseAsset `json:"assets"`
}

// Status is a JSON snapshot of the updater state machine.
type Status struct {
	Phase           Phase   `json:"phase"`
	CurrentVersion  string  `json:"current_version"`
	LatestVersion   string  `json:"latest_version"`
	ReleaseName     string  `json:"release_name"`
	ReleaseNotes    string  `json:"release_notes"`
	ReleaseURL      string  `json:"release_url"`
	PublishedAt     string  `json:"published_at"`
	AssetName       string  `json:"asset_name"`
	AssetSize       int64   `json:"asset_size"`
	CanAutoInstall  bool    `json:"can_auto_install"`
	Percent         float64 `json:"percent"`
	DownloadedBytes int64   `json:"downloaded_bytes"`
	TotalBytes      int64   `json:"total_bytes"`
	SpeedBps        float64 `json:"speed_bps"`
	Cached          bool    `json:"cached"`
	Error           string  `json:"error"`
	CheckedAt       string  `json:"checked_at"`
}

// AppInfo describes the running desktop build for the About page.
type AppInfo struct {
	Version         string `json:"version"`
	Repo            string `json:"repo"`
	RepoURL         string `json:"repo_url"`
	ReleasesURL     string `json:"releases_url"`
	IssuesURL       string `json:"issues_url"`
	Platform        string `json:"platform"`
	UpdateSupported bool   `json:"update_supported"`
}

// ReleaseSource fetches the latest published release (GitHub in production, fakes in tests).
type ReleaseSource interface {
	Latest(ctx context.Context) (*Release, error)
}

// Installer launches a downloaded installer package.
type Installer interface {
	Supported() bool
	Launch(path string) error
}

// Service is the updater contract consumed by the HTTP routes.
type Service interface {
	Status() Status
	Check(ctx context.Context) (Status, error)
	StartDownload() (Status, error)
	Install() (Status, error)
}
