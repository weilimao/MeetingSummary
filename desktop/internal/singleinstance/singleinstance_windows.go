//go:build windows

package singleinstance

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"unsafe"

	"golang.org/x/sys/windows"
)

var (
	user32DLL               = windows.NewLazySystemDLL("user32.dll")
	procEnumWindows         = user32DLL.NewProc("EnumWindows")
	procGetWindowThreadPID  = user32DLL.NewProc("GetWindowThreadProcessId")
	procShowWindowAsync     = user32DLL.NewProc("ShowWindowAsync")
	procGetWindowTextW      = user32DLL.NewProc("GetWindowTextW")
	procSetForegroundWindow = user32DLL.NewProc("SetForegroundWindow")
	procBringWindowToTop    = user32DLL.NewProc("BringWindowToTop")
)

const (
	waitTimeout = 0x00000102
	waitFailed  = 0xFFFFFFFF
)

// Lock holds the named Windows mutex handle for single-instance enforcement.
type Lock struct {
	handle windows.Handle
}

// TryLock acquires a named mutex to prevent multiple desktop instances.
func TryLock(name string) (*Lock, error) {
	mutexName, err := windows.UTF16PtrFromString("Local\\" + name)
	if err != nil {
		return nil, err
	}
	handle, err := windows.CreateMutex(nil, true, mutexName)
	if handle == 0 {
		return nil, err
	}
	if err == windows.ERROR_ALREADY_EXISTS {
		event, waitErr := windows.WaitForSingleObject(handle, 400)
		if waitErr != nil {
			_ = windows.CloseHandle(handle)
			return nil, waitErr
		}
		if event == waitTimeout || event == waitFailed {
			_ = windows.CloseHandle(handle)
			return nil, fmt.Errorf("instance already running")
		}
	}
	return &Lock{handle: handle}, nil
}

// Unlock releases the mutex handle.
func (l *Lock) Unlock() {
	if l != nil && l.handle != 0 {
		_ = windows.ReleaseMutex(l.handle)
		_ = windows.CloseHandle(l.handle)
		l.handle = 0
	}
}

// ActivateExistingWindow attempts to restore and focus the existing application window.
func ActivateExistingWindow(titleHint string) bool {
	defer func() { _ = recover() }()

	myPid := uint32(os.Getpid())
	exePath, err := os.Executable()
	if err != nil {
		return false
	}
	exeName := strings.ToLower(filepath.Base(exePath))

	snapshot, err := windows.CreateToolhelp32Snapshot(windows.TH32CS_SNAPPROCESS, 0)
	if err != nil {
		return false
	}
	defer windows.CloseHandle(snapshot)

	var entry windows.ProcessEntry32
	entry.Size = uint32(unsafe.Sizeof(entry))
	otherPids := make(map[uint32]bool)
	for err = windows.Process32First(snapshot, &entry); err == nil; err = windows.Process32Next(snapshot, &entry) {
		pName := strings.ToLower(windows.UTF16ToString(entry.ExeFile[:]))
		if pName == exeName && entry.ProcessID != myPid {
			otherPids[entry.ProcessID] = true
		}
	}
	if len(otherPids) == 0 {
		return false
	}

	var targetHwnd uintptr
	hintLower := strings.ToLower(titleHint)
	cb := syscall.NewCallback(func(h uintptr, _ uintptr) uintptr {
		var wpid uint32
		_, _, _ = procGetWindowThreadPID.Call(h, uintptr(unsafe.Pointer(&wpid)))
		if otherPids[wpid] {
			buf := make([]uint16, 256)
			ret, _, _ := procGetWindowTextW.Call(h, uintptr(unsafe.Pointer(&buf[0])), 256)
			if ret > 0 {
				title := strings.ToLower(windows.UTF16ToString(buf[:ret]))
				if hintLower == "" || strings.Contains(title, hintLower) {
					targetHwnd = h
					return 0
				}
			}
		}
		return 1
	})
	_, _, _ = procEnumWindows.Call(cb, 0)

	if targetHwnd == 0 {
		return false
	}

	const swRestore = 9
	const swShow = 5
	_, _, _ = procShowWindowAsync.Call(targetHwnd, swRestore)
	_, _, _ = procShowWindowAsync.Call(targetHwnd, swShow)
	_, _, _ = procBringWindowToTop.Call(targetHwnd)
	_, _, _ = procSetForegroundWindow.Call(targetHwnd)
	return true
}

// ShowAlreadyRunningMessage brings up the existing window or shows a fallback notice.
func ShowAlreadyRunningMessage(titleHint string) {
	if ActivateExistingWindow(titleHint) {
		return
	}
	titlePtr, _ := windows.UTF16PtrFromString("提示")
	textPtr, _ := windows.UTF16PtrFromString("AI 会议笔记已经在后台运行，可在系统托盘图标中点击恢复窗口。")
	_, _ = windows.MessageBox(0, textPtr, titlePtr, windows.MB_OK|windows.MB_ICONINFORMATION)
}
