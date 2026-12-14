package main

import (
	"embed"
	"errors"
	"log"
	"os"
	"strings"

	"github.com/wailsapp/wails/v2"
	"github.com/wailsapp/wails/v2/pkg/options"
	"github.com/wailsapp/wails/v2/pkg/options/assetserver"
	"github.com/wailsapp/wails/v2/pkg/options/mac"
	"github.com/wailsapp/wails/v2/pkg/options/windows"

	"txhy-meeting-desktop/internal/sidecar"
	"txhy-meeting-desktop/internal/singleinstance"
	"txhy-meeting-desktop/internal/windowctl"
)

//go:embed all:frontend
var assets embed.FS

func main() {
	lock, err := singleinstance.TryLock("TXHYMeetingSummary-Desktop")
	if err != nil {
		singleinstance.ShowAlreadyRunningMessage("AI 会议笔记")
		os.Exit(0)
	}
	defer lock.Unlock()

	appVersion := resolveAppVersion()
	sidecarMgr := sidecar.NewManager("TXHY_APP_VERSION=" + appVersion)
	logger := log.New(os.Stderr, "[windowctl] ", log.LstdFlags)
	windowCtl := windowctl.NewWindowController(windowctl.NewCaptureGuard(), logger)
	controlSrv := windowctl.NewServer(
		windowCtl,
		func(origin string) bool {
			st := sidecarMgr.Status()
			return st.URL != "" && strings.EqualFold(strings.TrimRight(origin, "/"), strings.TrimRight(st.URL, "/"))
		},
		logger,
	)

	// app is assigned below; the install hook / URL opener only fire after the UI is running, so closures see a non-nil app.
	var app *App
	updater, updErr := newUpdateManager(appVersion, func() {
		if app != nil {
			app.QuitApp()
		}
	})
	if updErr != nil {
		logger.Printf("在线更新模块初始化失败，将仅提供版本信息: %v", updErr)
		updater = nil
	}
	controlSrv.Mount(buildDesktopAppRoutes(appVersion, updater, func(rawURL string) error {
		if app == nil {
			return errors.New("桌面窗口尚未就绪")
		}
		return app.OpenExternalURL(rawURL)
	}))
	app = NewApp(sidecarMgr, windowCtl, controlSrv, updater)

	err = wails.Run(&options.App{
		Title:     "AI 会议笔记",
		Width:     1280,
		Height:    840,
		MinWidth:  windowctl.NormalMinWidth,
		MinHeight: windowctl.NormalMinHeight,
		AssetServer: &assetserver.Options{
			Assets: assets,
		},
		BackgroundColour: &options.RGBA{R: 245, G: 247, B: 251, A: 1},
		OnStartup:        app.startup,
		OnBeforeClose:    app.beforeClose,
		OnShutdown:       app.shutdown,
		Bind: []interface{}{
			app,
		},
		Windows: &windows.Options{
			WebviewIsTransparent: false,
			WindowIsTranslucent:  false,
			DisableWindowIcon:    false,
			WindowClassName:      windowctl.WindowClassName,
		},
		Mac: &mac.Options{
			TitleBar:             mac.TitleBarDefault(),
			WebviewIsTransparent: false,
			WindowIsTranslucent:  false,
			About: &mac.AboutInfo{
				Title:   "AI 会议笔记",
				Message: "本地离线实时转写 · 发言人区分 · AI 会议纪要与问答",
			},
		},
	})
	if err != nil {
		panic(err)
	}
}
