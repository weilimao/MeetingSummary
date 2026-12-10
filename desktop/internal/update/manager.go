package update

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"runtime"
	"sync"
	"time"
)

// Config wires the updater with its collaborators (all injectable for tests).
type Config struct {
	CurrentVersion string
	CacheDir       string
	Source         ReleaseSource
	Installer      Installer
	DownloadClient *http.Client
	// OnInstallLaunched is invoked (asynchronously, after InstallQuitDelay) once the installer process starts,
	// typically to quit the app gracefully so the installer can replace files.
	OnInstallLaunched func()
	Logger            *log.Logger
	GOOS              string
	GOARCH            string
	Now               func() time.Time
	QuitDelay         time.Duration
}

// Manager implements Service: check -> download (async, resumable across restarts via cache) -> install.
type Manager struct {
	cfg   Config
	cache *cacheStore

	mu             sync.RWMutex
	status         Status
	release        *Release
	asset          *ReleaseAsset
	installerPath  string
	cancelDownload context.CancelFunc

	lastSampleAt    time.Time
	lastSampleBytes int64
}

// NewManager validates the configuration and builds an idle updater.
func NewManager(cfg Config) (*Manager, error) {
	if cfg.Source == nil {
		return nil, errors.New("update: Source 不能为空")
	}
	if cfg.Installer == nil {
		return nil, errors.New("update: Installer 不能为空")
	}
	if cfg.CacheDir == "" {
		return nil, errors.New("update: CacheDir 不能为空")
	}
	if cfg.DownloadClient == nil {
		cfg.DownloadClient = NewHTTPClient(0)
	}
	if cfg.Logger == nil {
		cfg.Logger = log.New(io.Discard, "", 0)
	}
	if cfg.GOOS == "" {
		cfg.GOOS = runtime.GOOS
	}
	if cfg.GOARCH == "" {
		cfg.GOARCH = runtime.GOARCH
	}
	if cfg.Now == nil {
		cfg.Now = time.Now
	}
	if cfg.QuitDelay <= 0 {
		cfg.QuitDelay = InstallQuitDelay
	}
	return &Manager{
		cfg:   cfg,
		cache: newCacheStore(cfg.CacheDir),
		status: Status{
			Phase:          PhaseIdle,
			CurrentVersion: NormalizeVersion(cfg.CurrentVersion),
		},
	}, nil
}

// Status returns a snapshot of the current updater state.
func (m *Manager) Status() Status {
	m.mu.RLock()
	defer m.mu.RUnlock()
	return m.status
}

// Check queries the latest release. It never interrupts an in-flight download or installation.
func (m *Manager) Check(ctx context.Context) (Status, error) {
	m.mu.Lock()
	if m.status.Phase == PhaseDownloading || m.status.Phase == PhaseInstalling || m.status.Phase == PhaseChecking {
		st := m.status
		m.mu.Unlock()
		return st, nil
	}
	m.status.Phase = PhaseChecking
	m.status.Error = ""
	m.mu.Unlock()

	rel, err := m.cfg.Source.Latest(ctx)
	checkedAt := m.cfg.Now().Format(time.RFC3339)
	if err != nil {
		m.cfg.Logger.Printf("检查更新失败: %v", err)
		m.mu.Lock()
		defer m.mu.Unlock()
		m.status.Phase = PhaseError
		m.status.Error = err.Error()
		m.status.CheckedAt = checkedAt
		return m.status, err
	}

	latest := NormalizeVersion(rel.TagName)
	current := NormalizeVersion(m.cfg.CurrentVersion)
	asset := SelectInstallerAsset(rel.Assets, m.cfg.GOOS, m.cfg.GOARCH)
	newer := IsNewer(latest, current)

	var cachedPath string
	if newer && asset != nil {
		if path, ok := m.cache.findValidPending(latest, asset.Name, asset.Size); ok {
			cachedPath = path
		}
	}
	if !newer {
		m.cache.cleanup("")
	}

	m.mu.Lock()
	defer m.mu.Unlock()
	m.release = rel
	m.asset = asset
	m.installerPath = cachedPath
	m.status = Status{
		CurrentVersion: current,
		LatestVersion:  latest,
		ReleaseName:    rel.Name,
		ReleaseNotes:   rel.Body,
		ReleaseURL:     rel.HTMLURL,
		PublishedAt:    rel.PublishedAt,
		CheckedAt:      checkedAt,
		CanAutoInstall: asset != nil && m.cfg.Installer.Supported(),
	}
	if asset != nil {
		m.status.AssetName = asset.Name
		m.status.AssetSize = asset.Size
		m.status.TotalBytes = asset.Size
	}
	switch {
	case !newer:
		m.status.Phase = PhaseLatest
	case cachedPath != "":
		m.status.Phase = PhaseDownloaded
		m.status.Cached = true
		m.status.Percent = 100
		m.status.DownloadedBytes = asset.Size
	default:
		m.status.Phase = PhaseAvailable
	}
	m.cfg.Logger.Printf("检查更新完成: 当前 v%s, 最新 v%s, 阶段 %s", m.status.CurrentVersion, latest, m.status.Phase)
	return m.status, nil
}

// StartDownload begins an asynchronous installer download for the last checked newer release.
func (m *Manager) StartDownload() (Status, error) {
	m.mu.Lock()
	defer m.mu.Unlock()

	switch m.status.Phase {
	case PhaseDownloading, PhaseDownloaded:
		return m.status, nil
	case PhaseInstalling, PhaseChecking:
		return m.status, ErrBusy
	}
	if m.release == nil || !IsNewer(NormalizeVersion(m.release.TagName), m.status.CurrentVersion) {
		return m.status, ErrNoUpdateAvailable
	}
	if m.asset == nil {
		return m.status, ErrNoInstallerAsset
	}
	if !m.cfg.Installer.Supported() {
		return m.status, ErrInstallUnsupported
	}
	if err := m.cache.ensureDir(); err != nil {
		return m.status, err
	}
	dst, err := m.cache.installerPath(m.asset.Name)
	if err != nil {
		return m.status, err
	}

	ctx, cancel := context.WithCancel(context.Background())
	m.cancelDownload = cancel
	m.status.Phase = PhaseDownloading
	m.status.Error = ""
	m.status.Cached = false
	m.status.Percent = 0
	m.status.DownloadedBytes = 0
	m.status.TotalBytes = m.asset.Size
	m.status.SpeedBps = 0
	m.lastSampleAt = m.cfg.Now()
	m.lastSampleBytes = 0

	asset := *m.asset
	version := NormalizeVersion(m.release.TagName)
	go m.runDownload(ctx, asset, version, dst)
	return m.status, nil
}

func (m *Manager) runDownload(ctx context.Context, asset ReleaseAsset, version, dst string) {
	m.cfg.Logger.Printf("开始下载更新包: %s -> %s", asset.BrowserDownloadURL, dst)
	sum, err := downloadFile(ctx, m.cfg.DownloadClient, asset.BrowserDownloadURL, dst, asset.Size, m.onProgress)
	if err == nil {
		err = m.cache.savePending(pendingInstaller{
			Version:      version,
			AssetName:    asset.Name,
			Size:         asset.Size,
			SHA256:       sum,
			FileName:     asset.Name,
			DownloadedAt: m.cfg.Now(),
		})
	}

	m.mu.Lock()
	defer m.mu.Unlock()
	m.cancelDownload = nil
	m.status.SpeedBps = 0
	if err != nil {
		m.cfg.Logger.Printf("下载更新包失败: %v", err)
		m.status.Phase = PhaseError
		if errors.Is(err, context.Canceled) {
			m.status.Error = "下载已取消"
		} else {
			m.status.Error = err.Error()
		}
		return
	}
	m.cache.cleanup(dst)
	m.installerPath = dst
	m.status.Phase = PhaseDownloaded
	m.status.Percent = 100
	if asset.Size > 0 {
		m.status.DownloadedBytes = asset.Size
	}
	m.cfg.Logger.Printf("更新包下载完成: %s", dst)
}

func (m *Manager) onProgress(done, total int64) {
	now := m.cfg.Now()
	m.mu.Lock()
	defer m.mu.Unlock()
	m.status.DownloadedBytes = done
	if total > 0 {
		m.status.TotalBytes = total
		pct := float64(done) * 100 / float64(total)
		if pct > 100 {
			pct = 100
		}
		m.status.Percent = pct
	}
	elapsed := now.Sub(m.lastSampleAt)
	if elapsed >= progressSampleInterval {
		instant := float64(done-m.lastSampleBytes) / elapsed.Seconds()
		if m.status.SpeedBps <= 0 {
			m.status.SpeedBps = instant
		} else {
			m.status.SpeedBps = speedSmoothingFactor*instant + (1-speedSmoothingFactor)*m.status.SpeedBps
		}
		m.lastSampleAt = now
		m.lastSampleBytes = done
	}
}

// Install verifies the cached installer and launches it silently; the app is then quit via OnInstallLaunched.
func (m *Manager) Install() (Status, error) {
	m.mu.Lock()
	if m.status.Phase == PhaseInstalling {
		st := m.status
		m.mu.Unlock()
		return st, nil
	}
	if m.status.Phase != PhaseDownloaded || m.installerPath == "" {
		st := m.status
		m.mu.Unlock()
		return st, ErrNotDownloaded
	}
	path := m.installerPath
	m.mu.Unlock()

	if err := m.cache.verifyPath(path); err != nil {
		m.mu.Lock()
		defer m.mu.Unlock()
		m.installerPath = ""
		m.status.Phase = PhaseAvailable
		m.status.Cached = false
		m.status.Percent = 0
		m.status.DownloadedBytes = 0
		m.status.Error = err.Error()
		return m.status, err
	}

	if err := m.cfg.Installer.Launch(path); err != nil {
		m.cfg.Logger.Printf("启动安装程序失败: %v", err)
		m.mu.Lock()
		defer m.mu.Unlock()
		m.status.Error = fmt.Sprintf("启动安装程序失败: %v", err)
		return m.status, err
	}

	m.mu.Lock()
	m.status.Phase = PhaseInstalling
	m.status.Error = ""
	st := m.status
	m.mu.Unlock()
	m.cfg.Logger.Printf("安装程序已启动: %s", path)

	if hook := m.cfg.OnInstallLaunched; hook != nil {
		delay := m.cfg.QuitDelay
		go func() {
			time.Sleep(delay)
			hook()
		}()
	}
	return st, nil
}

// Close cancels any in-flight download (called on app shutdown).
func (m *Manager) Close() {
	m.mu.Lock()
	cancel := m.cancelDownload
	m.cancelDownload = nil
	m.mu.Unlock()
	if cancel != nil {
		cancel()
	}
}
