//go:build !windows && !(darwin && cgo)

package windowctl

type stubCaptureGuard struct{}

// NewCaptureGuard returns a no-op CaptureGuard on non-Windows platforms.
func NewCaptureGuard() CaptureGuard {
	return stubCaptureGuard{}
}

func (stubCaptureGuard) Supported() bool { return false }

func (stubCaptureGuard) SetExcluded(bool) (bool, error) { return false, nil }
