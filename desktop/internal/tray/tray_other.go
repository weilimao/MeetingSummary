//go:build !windows

package tray

func setupTray(_ func(), _ func(), _ func(), _ func()) {}

func quitTray() {}
