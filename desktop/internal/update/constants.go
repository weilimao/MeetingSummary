package update

import "time"

// Loopback HTTP routes mounted on the desktop window-control server (protected by X-Desktop-Token + Origin).
const (
	PathAppInfo  = "/api/app/info"
	PathStatus   = "/api/update/status"
	PathCheck    = "/api/update/check"
	PathDownload = "/api/update/download"
	PathInstall  = "/api/update/install"
	PathOpenURL  = "/api/app/open-url"
)

const (
	// DefaultAPIBaseURL is the GitHub REST API root used to query the latest release.
	DefaultAPIBaseURL = "https://api.github.com"
	// DefaultUserAgent identifies updater traffic to GitHub (required by the GitHub API).
	DefaultUserAgent = "TXHYMeetingSummary-Updater"
	// DefaultInstallerArgs runs the NSIS installer silently for in-place upgrades.
	DefaultInstallerArgs = "/S"

	installerKeyword   = "installer"
	installerExtension = ".exe"
	metadataFileName   = "pending-update.json"
	partialFileSuffix  = ".part"
	maxReleaseBodySize = 4 << 20
	maxOpenURLBodySize = 4 << 10

	// CheckTimeout bounds a single GitHub "latest release" query.
	CheckTimeout = 20 * time.Second
	// HTTPDialTimeout bounds TCP connect / TLS handshake / response header waits.
	HTTPDialTimeout = 15 * time.Second
	// InstallQuitDelay gives the HTTP response time to reach the UI before the app quits for installation.
	InstallQuitDelay = 800 * time.Millisecond

	progressSampleInterval = 500 * time.Millisecond
	speedSmoothingFactor   = 0.3
	copyBufferSize         = 64 << 10
)
