package main

import (
	"context"
	"encoding/json"
	"errors"
	"log"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync"

	wailsRuntime "github.com/wailsapp/wails/v2/pkg/runtime"

	"txhy-meeting-desktop/internal/sidecar"
	"txhy-meeting-desktop/internal/tray"
	"txhy-meeting-desktop/internal/update"
	"txhy-meeting-desktop/internal/windowctl"
)

// App coordinates the Wails desktop window, system tray, and Python sidecar lifecycle.
type App struct {
	ctx        context.Context
	sidecarMgr *sidecar.Manager
	windowCtl  *windowctl.WindowController
	controlSrv *windowctl.Server
	updater    *update.Manager
	isQuitting bool
	mu         sync.RWMutex
	quitOnce   sync.Once
}

// DesktopBridgeInfo exposes the local window-control URL and session token to the splash page.
type DesktopBridgeInfo struct {
	ControlURL string `json:"control_url"`
	Token      string `json:"token"`
}

// NewApp constructs the desktop App instance with injected lifecycle dependencies.
// updater may be nil when the online update module failed to initialise.
func NewApp(
	sidecarMgr *sidecar.Manager,
	windowCtl *windowctl.WindowController,
	controlSrv *windowctl.Server,
	updater *update.Manager,
) *App {
	return &App{
		sidecarMgr: sidecarMgr,
		windowCtl:  windowCtl,
		controlSrv: controlSrv,
		updater:    updater,
	}
}

func (a *App) startup(ctx context.Context) {
	if exePath, err := os.Executable(); err == nil {
		_ = os.Chdir(filepath.Dir(exePath))
	}
	a.ctx = ctx
	if a.windowCtl != nil {
		a.windowCtl.BindOps(windowctl.NewWailsWindowOps(ctx))
	}
	if a.controlSrv != nil {
		if err := a.controlSrv.Start(); err != nil {
			log.Printf("[windowctl] 控制服务启动失败: %v", err)
		}
	}
	_ = a.sidecarMgr.Start(ctx)

	tray.SetupTray(
		func() { a.ShowWindow() },
		func() { a.OpenInBrowser() },
		func() { a.OpenDataDir() },
		func() { a.QuitApp() },
	)
}

func (a *App) beforeClose(ctx context.Context) bool {
	a.mu.RLock()
	quitting := a.isQuitting
	a.mu.RUnlock()
	if quitting {
		return false
	}
	wailsRuntime.WindowHide(ctx)
	return true
}

func (a *App) shutdown(_ context.Context) {
	if a.updater != nil {
		a.updater.Close()
	}
	if a.controlSrv != nil {
		_ = a.controlSrv.Close()
	}
	a.sidecarMgr.Shutdown()
	tray.QuitTray()
}

// GetDesktopBridge returns the local window-control URL and token for the desktop UI.
func (a *App) GetDesktopBridge() DesktopBridgeInfo {
	if a.controlSrv == nil {
		return DesktopBridgeInfo{}
	}
	return DesktopBridgeInfo{
		ControlURL: a.controlSrv.URL(),
		Token:      a.controlSrv.Token(),
	}
}

// GetBackendStatus exposes the current Python backend readiness and local URL to the splash page.
func (a *App) GetBackendStatus() sidecar.Status {
	return a.sidecarMgr.Status()
}

// RestartBackend retries launching the Python sidecar after a failure.
func (a *App) RestartBackend() error {
	if a.ctx == nil {
		return nil
	}
	return a.sidecarMgr.Start(a.ctx)
}

// ShowWindow restores and focuses the desktop window.
func (a *App) ShowWindow() {
	if a.ctx == nil {
		return
	}
	wailsRuntime.WindowUnminimise(a.ctx)
	wailsRuntime.WindowShow(a.ctx)
}

// OpenInBrowser opens the running local web UI in the default system browser.
func (a *App) OpenInBrowser() {
	status := a.sidecarMgr.Status()
	if status.URL == "" || a.ctx == nil {
		return
	}
	wailsRuntime.BrowserOpenURL(a.ctx, status.URL)
}

// OpenExternalURL opens an allow-listed external link (validated by the caller) in the default browser.
func (a *App) OpenExternalURL(rawURL string) error {
	if a.ctx == nil {
		return errors.New("桌面窗口尚未就绪")
	}
	wailsRuntime.BrowserOpenURL(a.ctx, rawURL)
	return nil
}

// OpenDataDir opens the active writable data directory in the OS file manager.
func (a *App) OpenDataDir() {
	dataDir := resolveUserDataDir()
	_ = os.MkdirAll(dataDir, 0o755)
	switch runtime.GOOS {
	case "windows":
		_ = exec.Command("explorer", dataDir).Start()
	case "darwin":
		_ = exec.Command("open", dataDir).Start()
	default:
		_ = exec.Command("xdg-open", dataDir).Start()
	}
}

// SelectDataDirectory opens a native directory selection dialog when called from Wails.
func (a *App) SelectDataDirectory(defaultDir string) (string, error) {
	if a.ctx == nil {
		return "", nil
	}
	return wailsRuntime.OpenDirectoryDialog(a.ctx, wailsRuntime.OpenDialogOptions{
		Title:            "选择数据与模型存储文件夹",
		DefaultDirectory: defaultDir,
	})
}

// QuitApp stops the backend gracefully, tears down the tray, and exits Wails.
func (a *App) QuitApp() {
	a.quitOnce.Do(func() {
		a.mu.Lock()
		a.isQuitting = true
		a.mu.Unlock()
		if a.controlSrv != nil {
			_ = a.controlSrv.Close()
		}
		a.sidecarMgr.Shutdown()
		tray.QuitTray()
		if a.ctx != nil {
			wailsRuntime.Quit(a.ctx)
		}
	})
}

func resolveUserDataDir() string {
	if override := strings.TrimSpace(os.Getenv("TXHY_DATA_DIR")); override != "" {
		return override
	}
	var baseDir string
	switch runtime.GOOS {
	case "windows":
		if appdata := os.Getenv("APPDATA"); appdata != "" {
			baseDir = filepath.Join(appdata, "TXHYMeetingSummary")
		} else if home, err := os.UserHomeDir(); err == nil {
			baseDir = filepath.Join(home, "AppData", "Roaming", "TXHYMeetingSummary")
		} else {
			baseDir = "."
		}
	default:
		if cfgDir, err := os.UserConfigDir(); err == nil && cfgDir != "" {
			baseDir = filepath.Join(cfgDir, "TXHYMeetingSummary")
		} else if home, err := os.UserHomeDir(); err == nil {
			if runtime.GOOS == "darwin" {
				baseDir = filepath.Join(home, "Library", "Application Support", "TXHYMeetingSummary")
			} else {
				baseDir = filepath.Join(home, ".config", "TXHYMeetingSummary")
			}
		} else {
			baseDir = "."
		}
	}
	locFile := filepath.Join(baseDir, "data_location.json")
	if raw, err := os.ReadFile(locFile); err == nil {
		var payload struct {
			DataDir string `json:"data_dir"`
		}
		if json.Unmarshal(raw, &payload) == nil {
			if custom := strings.TrimSpace(payload.DataDir); custom != "" {
				return custom
			}
		}
	}
	return baseDir
}
