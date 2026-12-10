package update

import (
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"strings"
)

// URLOpener opens an external URL in the system default browser (Wails BrowserOpenURL in production).
type URLOpener func(rawURL string) error

type openURLRequest struct {
	URL string `json:"url"`
}

// ErrURLNotAllowed indicates the requested URL is outside the allow-listed prefixes.
var ErrURLNotAllowed = errors.New("仅允许打开项目发布页相关链接")

// IsAllowedExternalURL reports whether rawURL is an https URL starting with one of the allowed prefixes.
func IsAllowedExternalURL(rawURL string, allowedPrefixes []string) bool {
	u, err := url.Parse(strings.TrimSpace(rawURL))
	if err != nil || u.Scheme != "https" || u.Host == "" || u.User != nil {
		return false
	}
	normalized := u.String()
	for _, prefix := range allowedPrefixes {
		if prefix != "" && strings.HasPrefix(normalized, prefix) {
			return true
		}
	}
	return false
}

// OpenURLHandler serves POST /api/app/open-url {"url": "..."}.
// The WebView loads the UI from the sidecar origin (no Wails bindings), so external links are opened
// through this token-protected route; only allow-listed https prefixes are accepted to prevent abuse.
func OpenURLHandler(opener URLOpener, allowedPrefixes []string) http.Handler {
	return methodOnly(http.MethodPost, func(w http.ResponseWriter, r *http.Request) {
		r.Body = http.MaxBytesReader(w, r.Body, maxOpenURLBodySize)
		var req openURLRequest
		dec := json.NewDecoder(r.Body)
		if err := dec.Decode(&req); err != nil {
			writeJSON(w, http.StatusBadRequest, errorPayload{Error: "请求体 JSON 格式无效"})
			return
		}
		if err := dec.Decode(&struct{}{}); !errors.Is(err, io.EOF) {
			writeJSON(w, http.StatusBadRequest, errorPayload{Error: "请求体包含多余内容"})
			return
		}
		if !IsAllowedExternalURL(req.URL, allowedPrefixes) {
			writeJSON(w, http.StatusForbidden, errorPayload{Error: ErrURLNotAllowed.Error()})
			return
		}
		if err := opener(strings.TrimSpace(req.URL)); err != nil {
			writeJSON(w, http.StatusInternalServerError, errorPayload{Error: "打开链接失败: " + err.Error()})
			return
		}
		writeJSON(w, http.StatusOK, map[string]bool{"ok": true})
	})
}
