package tray

// SetupTray initializes and starts the system tray icon.
func SetupTray(onShow func(), onOpenBrowser func(), onOpenDataDir func(), onQuit func()) {
	setupTray(onShow, onOpenBrowser, onOpenDataDir, onQuit)
}

// QuitTray shuts down the system tray icon cleanly.
func QuitTray() {
	quitTray()
}
