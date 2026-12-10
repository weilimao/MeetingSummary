//go:build windows

package update

import "golang.org/x/sys/windows/registry"

const internetSettingsKey = `Software\Microsoft\Windows\CurrentVersion\Internet Settings`

// systemProxyServer reads the per-user WinINet proxy (Settings > Network > Proxy) when enabled.
func systemProxyServer() (string, bool) {
	k, err := registry.OpenKey(registry.CURRENT_USER, internetSettingsKey, registry.QUERY_VALUE)
	if err != nil {
		return "", false
	}
	defer k.Close()

	enabled, _, err := k.GetIntegerValue("ProxyEnable")
	if err != nil || enabled == 0 {
		return "", false
	}
	server, _, err := k.GetStringValue("ProxyServer")
	if err != nil || server == "" {
		return "", false
	}
	return server, true
}
