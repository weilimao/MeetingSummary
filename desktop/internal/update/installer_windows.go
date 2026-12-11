//go:build windows

package update

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"golang.org/x/sys/windows"
)

const uninstallerFileName = "uninstall.exe"

// ShellInstaller elevates and launches the NSIS installer via ShellExecuteW("runas").
type ShellInstaller struct {
	args       string
	exePath    func() (string, error)
	fileExists func(string) bool
}

// NewShellInstaller returns an installer launcher using the given NSIS arguments (DefaultInstallerArgs = "/S").
func NewShellInstaller(args string) *ShellInstaller {
	return &ShellInstaller{
		args:       args,
		exePath:    os.Executable,
		fileExists: defaultFileExists,
	}
}

func defaultFileExists(path string) bool {
	info, err := os.Stat(path)
	return err == nil && !info.IsDir()
}

// hasDirArg checks whether baseArgs already contains a /D= parameter.
func hasDirArg(args string) bool {
	upper := strings.ToUpper(args)
	return strings.HasPrefix(upper, "/D=") || strings.Contains(upper, " /D=")
}

// resolveInstallArgs appends /D=<installDir> as the last NSIS argument when running from an installed copy
// (detected by the presence of uninstall.exe next to the current executable), preserving in-place upgrades.
func resolveInstallArgs(baseArgs, exePath string, fileExists func(string) bool) string {
	trimmed := strings.TrimSpace(baseArgs)
	if hasDirArg(trimmed) || strings.TrimSpace(exePath) == "" || fileExists == nil {
		return trimmed
	}
	dir := filepath.Clean(filepath.Dir(exePath))
	if dir == "" || dir == "." || filepath.Dir(dir) == dir {
		return trimmed
	}
	if !fileExists(filepath.Join(dir, uninstallerFileName)) {
		return trimmed
	}
	dirArg := "/D=" + dir
	if trimmed == "" {
		return dirArg
	}
	return trimmed + " " + dirArg
}

// Supported reports that in-app installation is available on Windows.
func (s *ShellInstaller) Supported() bool {
	return true
}

func (s *ShellInstaller) buildArgs() string {
	exeFn := s.exePath
	if exeFn == nil {
		exeFn = os.Executable
	}
	existsFn := s.fileExists
	if existsFn == nil {
		existsFn = defaultFileExists
	}
	exePath, err := exeFn()
	if err != nil {
		return strings.TrimSpace(s.args)
	}
	if resolved, symErr := filepath.EvalSymlinks(exePath); symErr == nil && resolved != "" {
		exePath = resolved
	}
	return resolveInstallArgs(s.args, exePath, existsFn)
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
	if launchArgs := s.buildArgs(); launchArgs != "" {
		if args, err = windows.UTF16PtrFromString(launchArgs); err != nil {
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
