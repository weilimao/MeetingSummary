//go:build darwin && cgo

package windowctl

/*
#cgo darwin CFLAGS: -x objective-c
#cgo darwin LDFLAGS: -framework Cocoa
#import <Cocoa/Cocoa.h>

static int txhySetWindowsSharingExcluded(int excluded) {
	__block int updated = 0;
	void (^applyBlock)(void) = ^{
		NSArray<NSWindow *> *windows = [NSApp windows];
		NSWindowSharingType target = excluded ? NSWindowSharingNone : NSWindowSharingReadOnly;
		for (NSWindow *win in windows) {
			if ([win isVisible] || [win isMainWindow] || [win isKeyWindow]) {
				[win setSharingType:target];
				if ([win sharingType] == target) {
					updated = 1;
				}
			}
		}
	};
	if ([NSThread isMainThread]) {
		applyBlock();
	} else {
		dispatch_sync(dispatch_get_main_queue(), applyBlock);
	}
	return updated;
}
*/
import "C"

import "errors"

type darwinCaptureGuard struct{}

// NewCaptureGuard returns a macOS NSWindow sharingType guard when built with CGo.
func NewCaptureGuard() CaptureGuard {
	return darwinCaptureGuard{}
}

func (darwinCaptureGuard) Supported() bool {
	return true
}

func (darwinCaptureGuard) SetExcluded(excluded bool) (bool, error) {
	flag := 0
	if excluded {
		flag = 1
	}
	ok := C.txhySetWindowsSharingExcluded(C.int(flag)) != 0
	if !ok {
		return false, errors.New("未能定位可设置防截屏的 macOS 窗口")
	}
	return excluded, nil
}
