package windowctl

import (
	"errors"
	"io"
	"log"
	"sync"
)

var (
	// ErrInvalidMode indicates an unsupported window mode string.
	ErrInvalidMode = errors.New("不支持的窗口模式，仅支持 normal 或 floating")
	// ErrNotReady indicates the Wails window context has not been bound yet.
	ErrNotReady = errors.New("桌面窗口尚未就绪")
)

// State describes the current desktop window mode and capture-exclusion status.
type State struct {
	Mode             string `json:"mode"`
	CaptureExcluded  bool   `json:"capture_excluded"`
	CaptureSupported bool   `json:"capture_supported"`
}

// Controller switches and reports desktop window presentation modes.
type Controller interface {
	SetMode(mode string) (State, error)
	State() State
}

// WindowOps abstracts Wails window geometry and Z-order operations for unit testing.
type WindowOps interface {
	GetSize() (int, int)
	SetSize(w, h int)
	GetPosition() (int, int)
	SetPosition(x, y int)
	SetMinSize(w, h int)
	IsMaximised() bool
	Maximise()
	Unmaximise()
	SetAlwaysOnTop(onTop bool)
	Show()
	CurrentScreenWidth() (int, bool)
}

// CaptureGuard abstracts OS display-affinity protection (WDA_EXCLUDEFROMCAPTURE on Windows).
type CaptureGuard interface {
	Supported() bool
	SetExcluded(excluded bool) (bool, error)
}

type savedGeometry struct {
	w         int
	h         int
	x         int
	y         int
	maximised bool
	valid     bool
}

// WindowController coordinates window sizing, always-on-top, and capture exclusion state.
type WindowController struct {
	mu     sync.Mutex
	ops    WindowOps
	guard  CaptureGuard
	logger *log.Logger
	state  State
	saved  savedGeometry
}

type noopCaptureGuard struct{}

func (noopCaptureGuard) Supported() bool { return false }

func (noopCaptureGuard) SetExcluded(bool) (bool, error) { return false, nil }

// NewWindowController constructs a WindowController initialized in normal mode.
func NewWindowController(guard CaptureGuard, logger *log.Logger) *WindowController {
	if guard == nil {
		guard = noopCaptureGuard{}
	}
	if logger == nil {
		logger = log.New(io.Discard, "", 0)
	}
	return &WindowController{
		guard:  guard,
		logger: logger,
		state: State{
			Mode:             ModeNormal,
			CaptureExcluded:  false,
			CaptureSupported: guard.Supported(),
		},
	}
}

// BindOps attaches the runtime WindowOps once Wails startup completes.
func (c *WindowController) BindOps(ops WindowOps) {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.ops = ops
}

// State returns a snapshot of the current window state.
func (c *WindowController) State() State {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.state
}

// SetMode switches between normal and floating modes and returns the resulting state.
func (c *WindowController) SetMode(mode string) (State, error) {
	c.mu.Lock()
	defer c.mu.Unlock()

	if mode != ModeNormal && mode != ModeFloating {
		return c.state, ErrInvalidMode
	}
	if c.ops == nil {
		return c.state, ErrNotReady
	}

	if mode == ModeFloating {
		return c.enterFloatingLocked(), nil
	}
	return c.exitFloatingLocked(), nil
}

func (c *WindowController) enterFloatingLocked() State {
	if c.state.Mode != ModeFloating {
		maximised := c.ops.IsMaximised()
		if maximised {
			c.ops.Unmaximise()
		}
		w, h := c.ops.GetSize()
		x, y := c.ops.GetPosition()
		c.saved = savedGeometry{
			w:         w,
			h:         h,
			x:         x,
			y:         y,
			maximised: maximised,
			valid:     true,
		}
	}

	c.ops.SetMinSize(FloatingMinWidth, FloatingMinHeight)
	c.ops.SetSize(FloatingWidth, FloatingHeight)
	if screenWidth, ok := c.ops.CurrentScreenWidth(); ok {
		posX := screenWidth - FloatingWidth - FloatingMarginRight
		if posX < 0 {
			posX = 0
		}
		c.ops.SetPosition(posX, FloatingMarginTop)
	}
	c.ops.SetAlwaysOnTop(true)
	c.ops.Show()

	excluded, err := c.guard.SetExcluded(true)
	if err != nil {
		c.logger.Printf("开启共享屏幕隐藏失败: %v", err)
		excluded = false
	}

	c.state = State{
		Mode:             ModeFloating,
		CaptureExcluded:  excluded,
		CaptureSupported: c.guard.Supported(),
	}
	c.logger.Printf("已切换为快捷浮窗模式 (capture_excluded=%v, capture_supported=%v)", c.state.CaptureExcluded, c.state.CaptureSupported)
	return c.state
}

func (c *WindowController) exitFloatingLocked() State {
	excluded, err := c.guard.SetExcluded(false)
	if err != nil {
		c.logger.Printf("关闭共享屏幕隐藏失败: %v", err)
		excluded = false
	}

	c.ops.SetAlwaysOnTop(false)
	c.ops.SetMinSize(NormalMinWidth, NormalMinHeight)

	if c.saved.valid {
		if c.saved.w > 0 && c.saved.h > 0 {
			c.ops.SetSize(c.saved.w, c.saved.h)
		}
		c.ops.SetPosition(c.saved.x, c.saved.y)
		if c.saved.maximised {
			c.ops.Maximise()
		}
		c.saved = savedGeometry{}
	}

	c.state = State{
		Mode:             ModeNormal,
		CaptureExcluded:  excluded,
		CaptureSupported: c.guard.Supported(),
	}
	c.logger.Printf("已退出快捷浮窗模式，恢复标准窗口")
	return c.state
}
