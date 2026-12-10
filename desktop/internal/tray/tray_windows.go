//go:build windows

package tray

import (
	"bytes"
	_ "embed"
	"image/png"
	"runtime"

	"github.com/energye/systray"
)

//go:embed tray-icon.png
var trayIconPng []byte

func pngToIco(pngData []byte) []byte {
	size := uint32(len(pngData))
	width, height := 32, 32
	if img, err := png.Decode(bytes.NewReader(pngData)); err == nil {
		width = img.Bounds().Dx()
		height = img.Bounds().Dy()
	}

	ico := make([]byte, 22+size)
	ico[2] = 0x01
	ico[4] = 0x01
	ico[6] = byte(width)
	ico[7] = byte(height)
	ico[10] = 0x01
	ico[12] = 0x20
	ico[14] = byte(size)
	ico[15] = byte(size >> 8)
	ico[16] = byte(size >> 16)
	ico[17] = byte(size >> 24)
	ico[18] = 22
	copy(ico[22:], pngData)
	return ico
}

func setupTray(onShow func(), onOpenBrowser func(), onOpenDataDir func(), onQuit func()) {
	go func() {
		runtime.LockOSThread()
		systray.Run(func() {
			systray.SetIcon(pngToIco(trayIconPng))
			systray.SetTooltip("AI 会议笔记")

			systray.SetOnDClick(func(_ systray.IMenu) {
				if onShow != nil {
					onShow()
				}
			})
			systray.SetOnRClick(func(menu systray.IMenu) {
				_ = menu.ShowMenu()
			})

			mShow := systray.AddMenuItem("显示工作台", "恢复主窗口")
			mBrowser := systray.AddMenuItem("在浏览器中打开", "使用默认浏览器打开工作台")
			mData := systray.AddMenuItem("打开数据与模型目录", "打开配置、归档与离线模型存储目录")
			systray.AddSeparator()
			mQuit := systray.AddMenuItem("退出程序", "停止本地会议服务并退出")

			mShow.Click(func() {
				if onShow != nil {
					onShow()
				}
			})
			mBrowser.Click(func() {
				if onOpenBrowser != nil {
					onOpenBrowser()
				}
			})
			mData.Click(func() {
				if onOpenDataDir != nil {
					onOpenDataDir()
				}
			})
			mQuit.Click(func() {
				if onQuit != nil {
					onQuit()
				}
			})
		}, func() {})
	}()
}

func quitTray() {
	systray.Quit()
}
