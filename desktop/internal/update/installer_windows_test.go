//go:build windows

package update

import (
	"errors"
	"os"
	"path/filepath"
	"testing"
)

func TestResolveInstallArgs(t *testing.T) {
	installedRoot := filepath.Join(`E:\TXHYMeetingSummary`)
	installedExe := filepath.Join(installedRoot, "TXHYMeetingSummary.exe")
	spacedRoot := filepath.Join(`D:\My Apps\AI 会议笔记`)
	spacedExe := filepath.Join(spacedRoot, "TXHYMeetingSummary.exe")

	hasUninstaller := func(target string) func(string) bool {
		want := filepath.Join(target, uninstallerFileName)
		return func(p string) bool { return p == want }
	}
	neverExists := func(string) bool { return false }

	cases := []struct {
		name   string
		base   string
		exe    string
		exists func(string) bool
		want   string
	}{
		{
			name:   "appends custom install dir when uninstaller exists",
			base:   DefaultInstallerArgs,
			exe:    installedExe,
			exists: hasUninstaller(installedRoot),
			want:   `/S /D=E:\TXHYMeetingSummary`,
		},
		{
			name:   "preserves spaces without quotes as required by NSIS /D=",
			base:   DefaultInstallerArgs,
			exe:    spacedExe,
			exists: hasUninstaller(spacedRoot),
			want:   `/S /D=D:\My Apps\AI 会议笔记`,
		},
		{
			name:   "skips /D= in dev environment without uninstaller",
			base:   DefaultInstallerArgs,
			exe:    `E:\GPT\TXHYMeetingSummary\desktop\build\bin\TXHYMeetingSummary.exe`,
			exists: neverExists,
			want:   `/S`,
		},
		{
			name:   "does not duplicate existing /D= flag",
			base:   `/S /D=C:\Custom`,
			exe:    installedExe,
			exists: hasUninstaller(installedRoot),
			want:   `/S /D=C:\Custom`,
		},
		{
			name:   "skips drive root",
			base:   DefaultInstallerArgs,
			exe:    `E:\TXHYMeetingSummary.exe`,
			exists: hasUninstaller(`E:\`),
			want:   `/S`,
		},
		{
			name:   "handles empty base args",
			base:   "",
			exe:    installedExe,
			exists: hasUninstaller(installedRoot),
			want:   `/D=E:\TXHYMeetingSummary`,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got := resolveInstallArgs(tc.base, tc.exe, tc.exists)
			if got != tc.want {
				t.Fatalf("resolveInstallArgs(%q, %q) = %q, want %q", tc.base, tc.exe, got, tc.want)
			}
		})
	}
}

func TestShellInstallerBuildArgsUsesTempInstallDir(t *testing.T) {
	dir := t.TempDir()
	exe := filepath.Join(dir, "TXHYMeetingSummary.exe")
	uninst := filepath.Join(dir, uninstallerFileName)
	if err := os.WriteFile(exe, []byte("exe"), 0o644); err != nil {
		t.Fatalf("write exe: %v", err)
	}
	if err := os.WriteFile(uninst, []byte("uninst"), 0o644); err != nil {
		t.Fatalf("write uninst: %v", err)
	}

	inst := NewShellInstaller(DefaultInstallerArgs)
	inst.exePath = func() (string, error) { return exe, nil }
	if got, want := inst.buildArgs(), "/S /D="+dir; got != want {
		t.Fatalf("buildArgs() = %q, want %q", got, want)
	}

	instErr := NewShellInstaller(DefaultInstallerArgs)
	instErr.exePath = func() (string, error) { return "", errors.New("boom") }
	if got := instErr.buildArgs(); got != DefaultInstallerArgs {
		t.Fatalf("buildArgs() on error = %q, want %q", got, DefaultInstallerArgs)
	}
}
