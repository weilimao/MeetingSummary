package update

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
)

// InfoProvider returns static metadata about the running build.
type InfoProvider func() AppInfo

type errorPayload struct {
	Error  string `json:"error"`
	Status Status `json:"status"`
}

// AppInfoHandler serves GET /api/app/info (usable on its own when the updater failed to initialise).
func AppInfoHandler(info InfoProvider) http.Handler {
	return methodOnly(http.MethodGet, func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, info())
	})
}

// Routes returns the update HTTP handlers keyed by path, to be mounted behind the desktop
// window-control server (which enforces Origin allow-listing and the X-Desktop-Token header).
func Routes(svc Service, info InfoProvider) map[string]http.Handler {
	return map[string]http.Handler{
		PathAppInfo: AppInfoHandler(info),
		PathStatus: methodOnly(http.MethodGet, func(w http.ResponseWriter, _ *http.Request) {
			writeJSON(w, http.StatusOK, svc.Status())
		}),
		PathCheck: methodOnly(http.MethodPost, func(w http.ResponseWriter, r *http.Request) {
			ctx, cancel := context.WithTimeout(r.Context(), CheckTimeout)
			defer cancel()
			st, err := svc.Check(ctx)
			respond(w, st, err, http.StatusBadGateway)
		}),
		PathDownload: methodOnly(http.MethodPost, func(w http.ResponseWriter, _ *http.Request) {
			st, err := svc.StartDownload()
			respond(w, st, err, http.StatusConflict)
		}),
		PathInstall: methodOnly(http.MethodPost, func(w http.ResponseWriter, _ *http.Request) {
			st, err := svc.Install()
			respond(w, st, err, http.StatusConflict)
		}),
	}
}

func methodOnly(method string, fn http.HandlerFunc) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != method {
			writeJSON(w, http.StatusMethodNotAllowed, errorPayload{Error: "仅支持 " + method + " 请求"})
			return
		}
		fn(w, r)
	})
}

func respond(w http.ResponseWriter, st Status, err error, defaultErrStatus int) {
	if err == nil {
		writeJSON(w, http.StatusOK, st)
		return
	}
	code := defaultErrStatus
	switch {
	case errors.Is(err, ErrInstallUnsupported), errors.Is(err, ErrNoInstallerAsset):
		code = http.StatusNotImplemented
	case errors.Is(err, ErrRateLimited):
		code = http.StatusTooManyRequests
	case errors.Is(err, ErrNoRelease):
		code = http.StatusNotFound
	}
	writeJSON(w, code, errorPayload{Error: err.Error(), Status: st})
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}
