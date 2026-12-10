//go:build !windows

package update

// ShellInstaller is a no-op on non-Windows platforms (no NSIS installer is published there yet).
type ShellInstaller struct {
	args string
}

// NewShellInstaller returns an installer that reports unsupported outside Windows.
func NewShellInstaller(args string) *ShellInstaller {
	return &ShellInstaller{args: args}
}

// Supported reports false: in-app installation is Windows-only.
func (s *ShellInstaller) Supported() bool {
	return false
}

// Launch always fails with ErrInstallUnsupported outside Windows.
func (s *ShellInstaller) Launch(string) error {
	return ErrInstallUnsupported
}
