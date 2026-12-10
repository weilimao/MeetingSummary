package windowctl

import (
	"errors"
	"io"
	"log"
	"testing"
)

type fakeWindowOps struct {
	w           int
	h           int
	x           int
	y           int
	minW        int
	minH        int
	maximised   bool
	alwaysOnTop bool
	screenW     int
	hasScreen   bool
	calls       []string
}

func (f *fakeWindowOps) GetSize() (int, int)     { return f.w, f.h }
func (f *fakeWindowOps) GetPosition() (int, int) { return f.x, f.y }
func (f *fakeWindowOps) IsMaximised() bool       { return f.maximised }
func (f *fakeWindowOps) CurrentScreenWidth() (int, bool) {
	return f.screenW, f.hasScreen
}

func (f *fakeWindowOps) SetSize(w, h int) {
	f.w = w
	f.h = h
	f.calls = append(f.calls, "SetSize")
}

func (f *fakeWindowOps) SetPosition(x, y int) {
	f.x = x
	f.y = y
	f.calls = append(f.calls, "SetPosition")
}

func (f *fakeWindowOps) SetMinSize(w, h int) {
	f.minW = w
	f.minH = h
	f.calls = append(f.calls, "SetMinSize")
}

func (f *fakeWindowOps) Maximise() {
	f.maximised = true
	f.calls = append(f.calls, "Maximise")
}

func (f *fakeWindowOps) Unmaximise() {
	f.maximised = false
	f.calls = append(f.calls, "Unmaximise")
}

func (f *fakeWindowOps) SetAlwaysOnTop(onTop bool) {
	f.alwaysOnTop = onTop
	f.calls = append(f.calls, "SetAlwaysOnTop")
}

func (f *fakeWindowOps) Show() {
	f.calls = append(f.calls, "Show")
}

type fakeCaptureGuard struct {
	supported bool
	excluded  bool
	err       error
	calls     []bool
}

func (g *fakeCaptureGuard) Supported() bool { return g.supported }

func (g *fakeCaptureGuard) SetExcluded(excluded bool) (bool, error) {
	g.calls = append(g.calls, excluded)
	if g.err != nil {
		return false, g.err
	}
	g.excluded = excluded
	return excluded, nil
}

func TestWindowControllerEnterAndExitFloating(t *testing.T) {
	ops := &fakeWindowOps{
		w:         1280,
		h:         840,
		x:         100,
		y:         50,
		screenW:   1920,
		hasScreen: true,
	}
	guard := &fakeCaptureGuard{supported: true}
	ctl := NewWindowController(guard, log.New(io.Discard, "", 0))
	ctl.BindOps(ops)

	st, err := ctl.SetMode(ModeFloating)
	if err != nil {
		t.Fatalf("SetMode(floating) unexpected err: %v", err)
	}
	if st.Mode != ModeFloating || !st.CaptureExcluded || !st.CaptureSupported {
		t.Fatalf("unexpected floating state: %+v", st)
	}
	if ops.w != FloatingWidth || ops.h != FloatingHeight {
		t.Fatalf("expected size %dx%d, got %dx%d", FloatingWidth, FloatingHeight, ops.w, ops.h)
	}
	expectedX := 1920 - FloatingWidth - FloatingMarginRight // 1476
	if ops.x != expectedX || ops.y != FloatingMarginTop {
		t.Fatalf("expected pos (%d,%d), got (%d,%d)", expectedX, FloatingMarginTop, ops.x, ops.y)
	}
	if ops.minW != FloatingMinWidth || ops.minH != FloatingMinHeight {
		t.Fatalf("expected min size %dx%d, got %dx%d", FloatingMinWidth, FloatingMinHeight, ops.minW, ops.minH)
	}
	if !ops.alwaysOnTop {
		t.Fatal("expected alwaysOnTop=true in floating mode")
	}

	// Repeat floating call should not overwrite saved geometry.
	ops.w = 500
	ops.h = 700
	ops.x = 1200
	ops.y = 80
	if _, err := ctl.SetMode(ModeFloating); err != nil {
		t.Fatalf("repeat SetMode(floating) unexpected err: %v", err)
	}

	// Exit floating should restore original geometry (1280x840 @ 100,50).
	st, err = ctl.SetMode(ModeNormal)
	if err != nil {
		t.Fatalf("SetMode(normal) unexpected err: %v", err)
	}
	if st.Mode != ModeNormal || st.CaptureExcluded {
		t.Fatalf("unexpected normal state: %+v", st)
	}
	if ops.w != 1280 || ops.h != 840 || ops.x != 100 || ops.y != 50 {
		t.Fatalf("expected restored geometry 1280x840@100,50, got %dx%d@%d,%d", ops.w, ops.h, ops.x, ops.y)
	}
	if ops.minW != NormalMinWidth || ops.minH != NormalMinHeight {
		t.Fatalf("expected normal min size %dx%d, got %dx%d", NormalMinWidth, NormalMinHeight, ops.minW, ops.minH)
	}
	if ops.alwaysOnTop {
		t.Fatal("expected alwaysOnTop=false in normal mode")
	}
}

func TestWindowControllerRestoresMaximisedWindow(t *testing.T) {
	ops := &fakeWindowOps{
		w:         1920,
		h:         1040,
		x:         0,
		y:         0,
		maximised: true,
		screenW:   1920,
		hasScreen: true,
	}
	guard := &fakeCaptureGuard{supported: true}
	ctl := NewWindowController(guard, nil)
	ctl.BindOps(ops)

	if _, err := ctl.SetMode(ModeFloating); err != nil {
		t.Fatalf("SetMode(floating) err: %v", err)
	}
	if ops.maximised {
		t.Fatal("expected Unmaximise to be called before floating resize")
	}

	if _, err := ctl.SetMode(ModeNormal); err != nil {
		t.Fatalf("SetMode(normal) err: %v", err)
	}
	if !ops.maximised {
		t.Fatal("expected Maximise to be called when exiting floating mode")
	}
}

func TestWindowControllerEdgeCases(t *testing.T) {
	guard := &fakeCaptureGuard{supported: true, err: errors.New("mock win32 fail")}
	ctl := NewWindowController(guard, nil)

	if _, err := ctl.SetMode("unknown"); !errors.Is(err, ErrInvalidMode) {
		t.Fatalf("expected ErrInvalidMode, got %v", err)
	}
	if _, err := ctl.SetMode(ModeFloating); !errors.Is(err, ErrNotReady) {
		t.Fatalf("expected ErrNotReady before BindOps, got %v", err)
	}

	ops := &fakeWindowOps{w: 1280, h: 840, screenW: 1920, hasScreen: true}
	ctl.BindOps(ops)

	st, err := ctl.SetMode(ModeFloating)
	if err != nil {
		t.Fatalf("expected floating to succeed even when CaptureGuard fails, got %v", err)
	}
	if st.Mode != ModeFloating || st.CaptureExcluded {
		t.Fatalf("expected mode=floating capture_excluded=false on guard error, got %+v", st)
	}
}
