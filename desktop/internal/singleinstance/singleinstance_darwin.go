//go:build darwin

package singleinstance

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
)

// Lock holds a non-blocking flock handle for macOS single-instance enforcement.
type Lock struct {
	file *os.File
}

// TryLock acquires an exclusive advisory lock under ~/Library/Application Support/TXHYMeetingSummary.
func TryLock(name string) (*Lock, error) {
	baseDir, err := os.UserConfigDir()
	if err != nil {
		baseDir = os.TempDir()
	}
	lockDir := filepath.Join(baseDir, "TXHYMeetingSummary")
	if err := os.MkdirAll(lockDir, 0o755); err != nil {
		return &Lock{}, nil
	}
	lockPath := filepath.Join(lockDir, name+".lock")
	f, err := os.OpenFile(lockPath, os.O_CREATE|os.O_RDWR, 0o644)
	if err != nil {
		return &Lock{}, nil
	}
	if err := syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		_ = f.Close()
		return nil, fmt.Errorf("instance already running: %w", err)
	}
	_ = f.Truncate(0)
	_, _ = fmt.Fprintf(f, "%d\n", os.Getpid())
	return &Lock{file: f}, nil
}

// Unlock releases the flock handle and closes the lock file.
func (l *Lock) Unlock() {
	if l != nil && l.file != nil {
		_ = syscall.Flock(int(l.file.Fd()), syscall.LOCK_UN)
		_ = l.file.Close()
		l.file = nil
	}
}

// ShowAlreadyRunningMessage alerts the user via a native macOS dialog if another instance is active.
func ShowAlreadyRunningMessage(_ string) {
	script := `display dialog "AI 会议笔记已经在运行，可在顶部菜单栏图标中点击恢复窗口。" with title "提示" buttons {"好"} default button 1`
	_ = exec.Command("osascript", "-e", script).Run()
}
