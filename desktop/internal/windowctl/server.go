package windowctl

import (
	"context"
	"crypto/rand"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"strings"
	"sync"
)

// Server exposes loopback-only HTTP endpoints for the React frontend to control desktop window mode.
type Server struct {
	ctl         Controller
	allowOrigin func(string) bool
	logger      *log.Logger
	token       string

	mu       sync.RWMutex
	httpSrv  *http.Server
	listener net.Listener
	url      string
	mounted  map[string]http.Handler
}

type modeRequest struct {
	Mode string `json:"mode"`
}

type errorResponse struct {
	Error string `json:"error"`
}

// NewServer creates a local window-control HTTP server protected by origin checks and a random session token.
func NewServer(ctl Controller, allowOrigin func(string) bool, logger *log.Logger) *Server {
	if logger == nil {
		logger = log.New(io.Discard, "", 0)
	}
	return &Server{
		ctl:         ctl,
		allowOrigin: allowOrigin,
		logger:      logger,
		token:       generateToken(),
	}
}

func generateToken() string {
	buf := make([]byte, 24)
	if _, err := rand.Read(buf); err == nil {
		return hex.EncodeToString(buf)
	}
	return "fallback-desktop-token"
}

// Token returns the per-session authentication token required in X-Desktop-Token.
func (s *Server) Token() string {
	return s.token
}

// URL returns the bound base URL (e.g. http://127.0.0.1:54321) after Start succeeds.
func (s *Server) URL() string {
	s.mu.RLock()
	defer s.mu.RUnlock()
	return s.url
}

// Mount registers extra exact-path handlers (e.g. app info / update routes) that share the same
// Origin allow-list, CORS preflight, and X-Desktop-Token authentication as the window routes.
// Built-in window paths cannot be overridden.
func (s *Server) Mount(routes map[string]http.Handler) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.mounted == nil {
		s.mounted = make(map[string]http.Handler, len(routes))
	}
	for path, h := range routes {
		if path == PathState || path == PathMode || h == nil {
			continue
		}
		s.mounted[path] = h
	}
}

func (s *Server) mountedHandler(path string) (http.Handler, bool) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	h, ok := s.mounted[path]
	return h, ok
}

// Start binds an ephemeral port on 127.0.0.1 and begins serving requests.
func (s *Server) Start() error {
	s.mu.Lock()
	defer s.mu.Unlock()

	if s.httpSrv != nil {
		return nil
	}
	ln, err := net.Listen("tcp", net.JoinHostPort(ListenHost, "0"))
	if err != nil {
		return fmt.Errorf("监听桌面窗口控制端口失败: %w", err)
	}

	srv := &http.Server{
		Handler: s.Handler(),
	}
	s.listener = ln
	s.httpSrv = srv
	s.url = "http://" + ln.Addr().String()

	go func() {
		if err := srv.Serve(ln); err != nil && !errors.Is(err, http.ErrServerClosed) {
			s.logger.Printf("桌面窗口控制服务异常退出: %v", err)
		}
	}()
	s.logger.Printf("桌面窗口控制服务已启动: %s", s.url)
	return nil
}

// Close gracefully stops the control HTTP server.
func (s *Server) Close() error {
	s.mu.Lock()
	srv := s.httpSrv
	s.httpSrv = nil
	s.listener = nil
	s.url = ""
	s.mu.Unlock()

	if srv == nil {
		return nil
	}
	ctx, cancel := context.WithTimeout(context.Background(), ShutdownTimeout)
	defer cancel()
	return srv.Shutdown(ctx)
}

// Handler returns the configured HTTP handler with CORS, token validation, and routing.
func (s *Server) Handler() http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		origin := strings.TrimSpace(r.Header.Get("Origin"))
		if origin != "" {
			if s.allowOrigin == nil || !s.allowOrigin(origin) {
				writeJSONError(w, http.StatusForbidden, "不允许的请求来源")
				return
			}
			w.Header().Set("Access-Control-Allow-Origin", origin)
			w.Header().Set("Vary", "Origin")
			w.Header().Set("Access-Control-Allow-Headers", "Content-Type, "+TokenHeader)
			w.Header().Set("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
			w.Header().Set("Access-Control-Max-Age", "600")
		}

		if r.Method == http.MethodOptions {
			w.WriteHeader(http.StatusNoContent)
			return
		}

		gotToken := r.Header.Get(TokenHeader)
		if subtle.ConstantTimeCompare([]byte(gotToken), []byte(s.token)) != 1 {
			writeJSONError(w, http.StatusUnauthorized, "无效或缺失桌面控制令牌")
			return
		}

		switch r.URL.Path {
		case PathState:
			if r.Method != http.MethodGet {
				writeJSONError(w, http.StatusMethodNotAllowed, "仅支持 GET 请求")
				return
			}
			writeJSON(w, http.StatusOK, s.ctl.State())
		case PathMode:
			if r.Method != http.MethodPost {
				writeJSONError(w, http.StatusMethodNotAllowed, "仅支持 POST 请求")
				return
			}
			s.handleSetMode(w, r)
		default:
			if h, ok := s.mountedHandler(r.URL.Path); ok {
				h.ServeHTTP(w, r)
				return
			}
			writeJSONError(w, http.StatusNotFound, "接口不存在")
		}
	})
}

func (s *Server) handleSetMode(w http.ResponseWriter, r *http.Request) {
	r.Body = http.MaxBytesReader(w, r.Body, MaxBodyBytes)
	var req modeRequest
	dec := json.NewDecoder(r.Body)
	if err := dec.Decode(&req); err != nil {
		writeJSONError(w, http.StatusBadRequest, "请求体 JSON 格式无效")
		return
	}
	if err := dec.Decode(&struct{}{}); !errors.Is(err, io.EOF) {
		writeJSONError(w, http.StatusBadRequest, "请求体包含多余内容")
		return
	}

	state, err := s.ctl.SetMode(req.Mode)
	if err != nil {
		switch {
		case errors.Is(err, ErrInvalidMode):
			writeJSONError(w, http.StatusBadRequest, err.Error())
		case errors.Is(err, ErrNotReady):
			writeJSONError(w, http.StatusServiceUnavailable, err.Error())
		default:
			writeJSONError(w, http.StatusInternalServerError, err.Error())
		}
		return
	}
	writeJSON(w, http.StatusOK, state)
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}

func writeJSONError(w http.ResponseWriter, status int, message string) {
	writeJSON(w, status, errorResponse{Error: message})
}
