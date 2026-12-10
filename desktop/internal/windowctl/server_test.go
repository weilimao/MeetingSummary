package windowctl

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"log"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

type fakeController struct {
	state    State
	err      error
	lastMode string
}

func (f *fakeController) State() State {
	return f.state
}

func (f *fakeController) SetMode(mode string) (State, error) {
	f.lastMode = mode
	if f.err != nil {
		return f.state, f.err
	}
	f.state.Mode = mode
	f.state.CaptureExcluded = mode == ModeFloating
	return f.state, nil
}

func newTestServer(ctl Controller) *Server {
	allow := func(origin string) bool {
		return origin == "http://127.0.0.1:8765"
	}
	return NewServer(ctl, allow, log.New(io.Discard, "", 0))
}

func TestServerAuthOriginPreflightAndRoutes(t *testing.T) {
	ctl := &fakeController{
		state: State{Mode: ModeNormal, CaptureExcluded: false, CaptureSupported: true},
	}
	srv := newTestServer(ctl)
	h := srv.Handler()

	// 1. Disallowed origin -> 403
	req := httptest.NewRequest(http.MethodGet, PathState, nil)
	req.Header.Set("Origin", "https://evil.example")
	req.Header.Set(TokenHeader, srv.Token())
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusForbidden {
		t.Fatalf("expected 403 for invalid origin, got %d", rec.Code)
	}

	// 2. Allowed origin preflight OPTIONS -> 204 with ACAO and no token required
	req = httptest.NewRequest(http.MethodOptions, PathMode, nil)
	req.Header.Set("Origin", "http://127.0.0.1:8765")
	rec = httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusNoContent {
		t.Fatalf("expected 204 for preflight, got %d", rec.Code)
	}
	if got := rec.Header().Get("Access-Control-Allow-Origin"); got != "http://127.0.0.1:8765" {
		t.Fatalf("expected ACAO header, got %q", got)
	}

	// 3. Missing/invalid token -> 401
	req = httptest.NewRequest(http.MethodGet, PathState, nil)
	req.Header.Set("Origin", "http://127.0.0.1:8765")
	req.Header.Set(TokenHeader, "wrong-token")
	rec = httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusUnauthorized {
		t.Fatalf("expected 401 for wrong token, got %d", rec.Code)
	}

	// 4. GET state -> 200
	req = httptest.NewRequest(http.MethodGet, PathState, nil)
	req.Header.Set("Origin", "http://127.0.0.1:8765")
	req.Header.Set(TokenHeader, srv.Token())
	rec = httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("expected 200 for GET state, got %d", rec.Code)
	}
	var st State
	if err := json.Unmarshal(rec.Body.Bytes(), &st); err != nil {
		t.Fatalf("decode state err: %v", err)
	}
	if st.Mode != ModeNormal || !st.CaptureSupported {
		t.Fatalf("unexpected state response: %+v", st)
	}

	// 5. POST floating -> 200 and updates controller
	req = httptest.NewRequest(http.MethodPost, PathMode, bytes.NewBufferString(`{"mode":"floating"}`))
	req.Header.Set("Origin", "http://127.0.0.1:8765")
	req.Header.Set(TokenHeader, srv.Token())
	rec = httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("expected 200 for POST floating, got %d (%s)", rec.Code, rec.Body.String())
	}
	if ctl.lastMode != ModeFloating {
		t.Fatalf("expected controller lastMode=floating, got %q", ctl.lastMode)
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &st); err != nil {
		t.Fatalf("decode mode response err: %v", err)
	}
	if st.Mode != ModeFloating || !st.CaptureExcluded {
		t.Fatalf("unexpected floating mode response: %+v", st)
	}

	// 6. ErrInvalidMode -> 400
	ctl.err = ErrInvalidMode
	req = httptest.NewRequest(http.MethodPost, PathMode, bytes.NewBufferString(`{"mode":"bad"}`))
	req.Header.Set(TokenHeader, srv.Token())
	rec = httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 for ErrInvalidMode, got %d", rec.Code)
	}

	// 7. ErrNotReady -> 503
	ctl.err = ErrNotReady
	req = httptest.NewRequest(http.MethodPost, PathMode, bytes.NewBufferString(`{"mode":"floating"}`))
	req.Header.Set(TokenHeader, srv.Token())
	rec = httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusServiceUnavailable {
		t.Fatalf("expected 503 for ErrNotReady, got %d", rec.Code)
	}

	// 8. Non-EOF error -> 500
	ctl.err = errors.New("unexpected")
	req = httptest.NewRequest(http.MethodPost, PathMode, bytes.NewBufferString(`{"mode":"floating"}`))
	req.Header.Set(TokenHeader, srv.Token())
	rec = httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusInternalServerError {
		t.Fatalf("expected 500 for unexpected err, got %d", rec.Code)
	}
}

func TestServerMountedRoutesShareAuth(t *testing.T) {
	ctl := &fakeController{state: State{Mode: ModeNormal}}
	srv := newTestServer(ctl)
	var hits int
	srv.Mount(map[string]http.Handler{
		"/api/update/status": http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			hits++
			w.WriteHeader(http.StatusOK)
			_, _ = w.Write([]byte(`{"phase":"idle"}`))
		}),
		// Built-in window routes must not be overridable via Mount.
		PathState: http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			w.WriteHeader(http.StatusTeapot)
		}),
	})
	h := srv.Handler()

	// Missing token -> 401 and mounted handler not invoked
	req := httptest.NewRequest(http.MethodGet, "/api/update/status", nil)
	req.Header.Set("Origin", "http://127.0.0.1:8765")
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusUnauthorized || hits != 0 {
		t.Fatalf("expected 401 without token, got %d hits=%d", rec.Code, hits)
	}

	// Disallowed origin -> 403
	req = httptest.NewRequest(http.MethodGet, "/api/update/status", nil)
	req.Header.Set("Origin", "https://evil.example")
	req.Header.Set(TokenHeader, srv.Token())
	rec = httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusForbidden || hits != 0 {
		t.Fatalf("expected 403 for evil origin, got %d hits=%d", rec.Code, hits)
	}

	// Valid token + origin -> mounted handler serves with CORS header
	req = httptest.NewRequest(http.MethodGet, "/api/update/status", nil)
	req.Header.Set("Origin", "http://127.0.0.1:8765")
	req.Header.Set(TokenHeader, srv.Token())
	rec = httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK || hits != 1 {
		t.Fatalf("expected mounted route 200, got %d hits=%d", rec.Code, hits)
	}
	if rec.Header().Get("Access-Control-Allow-Origin") != "http://127.0.0.1:8765" {
		t.Fatal("expected ACAO header on mounted route")
	}

	// Built-in route stays intact
	req = httptest.NewRequest(http.MethodGet, PathState, nil)
	req.Header.Set(TokenHeader, srv.Token())
	rec = httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("expected built-in state route 200, got %d", rec.Code)
	}

	// Unknown path -> 404
	req = httptest.NewRequest(http.MethodGet, "/api/unknown", nil)
	req.Header.Set(TokenHeader, srv.Token())
	rec = httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusNotFound {
		t.Fatalf("expected 404 for unknown path, got %d", rec.Code)
	}
}

func TestServerStartAndCloseLifecycle(t *testing.T) {
	ctl := &fakeController{state: State{Mode: ModeNormal}}
	srv := newTestServer(ctl)

	if err := srv.Start(); err != nil {
		t.Fatalf("Start() unexpected err: %v", err)
	}
	if !strings.HasPrefix(srv.URL(), "http://127.0.0.1:") {
		t.Fatalf("expected loopback URL, got %q", srv.URL())
	}
	if err := srv.Close(); err != nil {
		t.Fatalf("Close() unexpected err: %v", err)
	}
	if srv.URL() != "" {
		t.Fatalf("expected empty URL after Close, got %q", srv.URL())
	}
}
