//go:build !windows

package update

// systemProxyServer has no system-level fallback outside Windows; env proxies are still honoured.
func systemProxyServer() (string, bool) {
	return "", false
}
