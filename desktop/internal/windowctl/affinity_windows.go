//go:build windows

package windowctl

import (
	"fmt"
	"unsafe"

	"golang.org/x/sys/windows"
)

var (
	user32DLL                    = windows.NewLazySystemDLL("user32.dll")
	procFindWindowW              = user32DLL.NewProc("FindWindowW")
	procSetWindowDisplayAffinity = user32DLL.NewProc("SetWindowDisplayAffinity")
	procGetWindowDisplayAffinity = user32DLL.NewProc("GetWindowDisplayAffinity")
)

type windowsCaptureGuard struct{}

// NewCaptureGuard returns a Windows display-affinity guard using SetWindowDisplayAffinity.
func NewCaptureGuard() CaptureGuard {
	return windowsCaptureGuard{}
}

func (windowsCaptureGuard) Supported() bool {
	ver := windows.RtlGetVersion()
	if ver == nil {
		return false
	}
	return ver.MajorVersion > 10 || (ver.MajorVersion == 10 && ver.BuildNumber >= MinCaptureExcludeBuild)
}

func (g windowsCaptureGuard) SetExcluded(excluded bool) (bool, error) {
	if excluded && !g.Supported() {
		return false, nil
	}

	hwnd, err := findOwnWindow()
	if err != nil {
		return false, err
	}

	target := uintptr(wdaNone)
	if excluded {
		target = uintptr(wdaExcludeFromCapture)
	}
	ret, _, callErr := procSetWindowDisplayAffinity.Call(hwnd, target)
	if ret == 0 {
		return false, fmt.Errorf("SetWindowDisplayAffinity 调用失败: %w", callErr)
	}

	var actual uint32
	retGet, _, getErr := procGetWindowDisplayAffinity.Call(hwnd, uintptr(unsafe.Pointer(&actual)))
	if retGet == 0 {
		return false, fmt.Errorf("GetWindowDisplayAffinity 读回失败: %w", getErr)
	}
	return actual == wdaExcludeFromCapture, nil
}

func findOwnWindow() (uintptr, error) {
	classPtr, err := windows.UTF16PtrFromString(WindowClassName)
	if err != nil {
		return 0, fmt.Errorf("构造窗口类名指针失败: %w", err)
	}
	hwnd, _, callErr := procFindWindowW.Call(uintptr(unsafe.Pointer(classPtr)), 0)
	if hwnd == 0 {
		return 0, fmt.Errorf("未找到桌面窗口句柄 (%s): %w", WindowClassName, callErr)
	}

	var pid uint32
	if _, err := windows.GetWindowThreadProcessId(windows.HWND(hwnd), &pid); err != nil {
		return 0, fmt.Errorf("校验窗口进程号失败: %w", err)
	}
	currentPID := windows.GetCurrentProcessId()
	if pid != currentPID {
		return 0, fmt.Errorf("窗口进程号不匹配: got=%d want=%d", pid, currentPID)
	}
	return hwnd, nil
}
