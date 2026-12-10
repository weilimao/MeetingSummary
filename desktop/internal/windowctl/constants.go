package windowctl

import "time"

const (
	// WindowClassName identifies the main Wails desktop window for Win32 display affinity lookup.
	WindowClassName = "TXHYMeetingSummaryWindow"
	// TokenHeader carries the per-session random authentication token.
	TokenHeader = "X-Desktop-Token"

	ModeNormal   = "normal"
	ModeFloating = "floating"

	FloatingWidth       = 420
	FloatingHeight      = 680
	FloatingMinWidth    = 340
	FloatingMinHeight   = 420
	FloatingMarginRight = 24
	FloatingMarginTop   = 72

	NormalMinWidth  = 375
	NormalMinHeight = 560

	PathState = "/api/window/state"
	PathMode  = "/api/window/mode"

	ListenHost             = "127.0.0.1"
	MinCaptureExcludeBuild = 19041

	ShutdownTimeout = 2 * time.Second
	MaxBodyBytes    = 1024

	wdaNone               = 0x00000000
	wdaExcludeFromCapture = 0x00000011
)
