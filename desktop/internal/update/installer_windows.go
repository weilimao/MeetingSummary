//go:build windows

package update

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"

	"golang.org/x/sys/windows"
)

// ShellInstaller elevates and launches the NSIS installer via ShellExecuteW("runas").
type ShellInstaller struct {
	args string
}

// NewShellInstaller returns an installer launcher using the given NSIS arguments (DefaultInstallerArgs = "/S").
func NewShellInstaller(args string) *ShellInstaller {
	return &ShellInstaller{args: args}
}

// Supported reports that in-app installation is available on Windows.
func (s *ShellInstaller) Supported() bool {
	return true
}

// Launch starts the installer with UAC elevation; returns an error if the user declines the prompt.
func (s *ShellInstaller) Launch(path string) error {
	if _, err := os.Stat(path); err != nil {
		return fmt.Errorf("安装包不存在: %w", err)
	}
	verb, err := windows.UTF16PtrFromString("runas")
	if err != nil {
		return err
	}
	file, err := windows.UTF16PtrFromString(path)
	if err != nil {
		return err
	}
	var args *uint16
	if s.args != "" {
		if args, err = windows.UTF16PtrFromString(s.args); err != nil {
			return err
		}
	}
	cwd, err := windows.UTF16PtrFromString(filepath.Dir(path))
	if err != nil {
		return err
	}
	if err := windows.ShellExecute(0, verb, file, args, cwd, windows.SW_SHOWNORMAL); err != nil {
		if errors.Is(err, windows.ERROR_CANCELLED) {
			return fmt.Errorf("已取消安装（未授予管理员权限）")
		}
		return err
	}
	return nil
}
