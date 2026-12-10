package update

import (
	"net"
	"net/http"
	"net/url"
	"strings"
	"time"
)

// NewHTTPClient builds an HTTP client honouring env proxies (HTTPS_PROXY/HTTP_PROXY) first,
// then the Windows system proxy (Internet Settings), so updates work behind corporate proxies.
// timeout=0 disables the overall timeout (used for large installer downloads cancelled via context).
func NewHTTPClient(timeout time.Duration) *http.Client {
	transport := &http.Transport{
		Proxy: proxyFunc,
		DialContext: (&net.Dialer{
			Timeout:   HTTPDialTimeout,
			KeepAlive: 30 * time.Second,
		}).DialContext,
		TLSHandshakeTimeout:   HTTPDialTimeout,
		ResponseHeaderTimeout: HTTPDialTimeout,
		IdleConnTimeout:       60 * time.Second,
		MaxIdleConns:          4,
		ForceAttemptHTTP2:     true,
	}
	return &http.Client{Timeout: timeout, Transport: transport}
}

func proxyFunc(req *http.Request) (*url.URL, error) {
	if u, err := http.ProxyFromEnvironment(req); err == nil && u != nil {
		return u, nil
	}
	if host := req.URL.Hostname(); host == "127.0.0.1" || host == "localhost" || host == "::1" {
		return nil, nil
	}
	if raw, ok := systemProxyServer(); ok {
		if u := parseProxyServer(raw, req.URL.Scheme); u != nil {
			return u, nil
		}
	}
	return nil, nil
}

// parseProxyServer parses Windows ProxyServer values: "host:port" or "http=h:p;https=h:p;socks=h:p".
func parseProxyServer(raw, scheme string) *url.URL {
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return nil
	}
	candidate := raw
	if strings.Contains(raw, "=") {
		entries := map[string]string{}
		for _, part := range strings.Split(raw, ";") {
			kv := strings.SplitN(strings.TrimSpace(part), "=", 2)
			if len(kv) == 2 && strings.TrimSpace(kv[1]) != "" {
				entries[strings.ToLower(strings.TrimSpace(kv[0]))] = strings.TrimSpace(kv[1])
			}
		}
		candidate = ""
		for _, key := range []string{strings.ToLower(scheme), "https", "http"} {
			if v, ok := entries[key]; ok {
				candidate = v
				break
			}
		}
		if candidate == "" {
			return nil
		}
	}
	if !strings.Contains(candidate, "://") {
		candidate = "http://" + candidate
	}
	u, err := url.Parse(candidate)
	if err != nil || u.Host == "" {
		return nil
	}
	return u
}
