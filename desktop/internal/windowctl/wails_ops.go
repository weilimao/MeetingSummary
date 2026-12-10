package windowctl

import (
	"context"

	wailsRuntime "github.com/wailsapp/wails/v2/pkg/runtime"
)

type wailsWindowOps struct {
	ctx context.Context
}

// NewWailsWindowOps wraps Wails v2 runtime calls as WindowOps.
func NewWailsWindowOps(ctx context.Context) WindowOps {
	return &wailsWindowOps{ctx: ctx}
}

func (w *wailsWindowOps) GetSize() (int, int) {
	return wailsRuntime.WindowGetSize(w.ctx)
}

func (w *wailsWindowOps) SetSize(width, height int) {
	wailsRuntime.WindowSetSize(w.ctx, width, height)
}

func (w *wailsWindowOps) GetPosition() (int, int) {
	return wailsRuntime.WindowGetPosition(w.ctx)
}

func (w *wailsWindowOps) SetPosition(x, y int) {
	wailsRuntime.WindowSetPosition(w.ctx, x, y)
}

func (w *wailsWindowOps) SetMinSize(width, height int) {
	wailsRuntime.WindowSetMinSize(w.ctx, width, height)
}

func (w *wailsWindowOps) IsMaximised() bool {
	return wailsRuntime.WindowIsMaximised(w.ctx)
}

func (w *wailsWindowOps) Maximise() {
	wailsRuntime.WindowMaximise(w.ctx)
}

func (w *wailsWindowOps) Unmaximise() {
	wailsRuntime.WindowUnmaximise(w.ctx)
}

func (w *wailsWindowOps) SetAlwaysOnTop(onTop bool) {
	wailsRuntime.WindowSetAlwaysOnTop(w.ctx, onTop)
}

func (w *wailsWindowOps) Show() {
	wailsRuntime.WindowUnminimise(w.ctx)
	wailsRuntime.WindowShow(w.ctx)
}

func (w *wailsWindowOps) CurrentScreenWidth() (int, bool) {
	screens, err := wailsRuntime.ScreenGetAll(w.ctx)
	if err != nil || len(screens) == 0 {
		return 0, false
	}

	pickWidth := func(s wailsRuntime.Screen) (int, bool) {
		if s.Size.Width > 0 {
			return s.Size.Width, true
		}
		if s.Width > 0 {
			return s.Width, true
		}
		return 0, false
	}

	for _, s := range screens {
		if s.IsCurrent {
			if width, ok := pickWidth(s); ok {
				return width, true
			}
		}
	}
	for _, s := range screens {
		if s.IsPrimary {
			if width, ok := pickWidth(s); ok {
				return width, true
			}
		}
	}
	return pickWidth(screens[0])
}
