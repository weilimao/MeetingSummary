//go:build darwin

package tray

import (
	_ "embed"

	"github.com/energye/systray"
)

//go:embed tray-icon.png
var trayIconPng []byte

func setupTray(onShow func(), onOpenBrowser func(), onOpenDataDir func(), onQuit func()) {
	go func() {
		systray.Run(func() {
			systray.SetIcon(trayIconPng)
			systray.SetTooltip("AI 会议笔记")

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
