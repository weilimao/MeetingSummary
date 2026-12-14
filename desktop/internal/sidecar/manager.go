package sidecar

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"time"
)

const (
	DefaultHost = "127.0.0.1"
	DefaultPort = 8765
)

// Status describes the current lifecycle state of the Python FastAPI sidecar.
type Status struct {
	Ready bool   `json:"ready"`
	URL   string `json:"url"`
	Port  int    `json:"port"`
	Error string `json:"error"`
}

// Manager launches, monitors, and gracefully shuts down the Python backend process.
type Manager struct {
	mu            sync.RWMutex
	cmd           *exec.Cmd
	job           *processJob
	port          int
	url           string
	ready         bool
	lastError     string
	shutdownToken string
	logTail       *ringBuffer
	stopMonitor   context.CancelFunc
	exitDone      chan struct{}
	extraEnv      []string
}

type ringBuffer struct {
	mu  sync.Mutex
	buf bytes.Buffer
	max int
}

func newRingBuffer(max int) *ringBuffer {
	return &ringBuffer{max: max}
}

func (r *ringBuffer) Write(p []byte) (int, error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	if _, err := r.buf.Write(p); err != nil {
		return 0, err
	}
	if r.buf.Len() > r.max {
		data := r.buf.Bytes()
		r.buf.Reset()
		r.buf.Write(data[len(data)-r.max:])
	}
	return len(p), nil
}

func (r *ringBuffer) String() string {
	r.mu.Lock()
	defer r.mu.Unlock()
	return strings.TrimSpace(r.buf.String())
}

// NewManager creates a sidecar Manager instance.
// extraEnv entries ("KEY=VALUE", e.g. TXHY_APP_VERSION) are passed to the backend process on every start.
func NewManager(extraEnv ...string) *Manager {
	return &Manager{
		logTail:  newRingBuffer(8192),
		extraEnv: append([]string(nil), extraEnv...),
	}
}

// buildEnv composes the backend environment: inherited env, injected extras, then the per-start shutdown token.
func (m *Manager) buildEnv(base []string, token string) []string {
	env := make([]string, 0, len(base)+len(m.extraEnv)+1)
	env = append(env, base...)
	env = append(env, m.extraEnv...)
	return append(env, "TXHY_SHUTDOWN_TOKEN="+token)
}

func backendCandidatePaths(exeDir, goos string) []string {
	switch goos {
	case "windows":
		return []string{
			filepath.Join(exeDir, "backend", "txhy-server.exe"),
			filepath.Join(exeDir, "txhy-server.exe"),
		}
	case "darwin":
		return []string{
			filepath.Join(exeDir, "..", "Resources", "backend", "txhy-server"),
			filepath.Join(exeDir, "backend", "txhy-server"),
			filepath.Join(exeDir, "txhy-server"),
		}
	default:
		return []string{
			filepath.Join(exeDir, "backend", "txhy-server"),
			filepath.Join(exeDir, "txhy-server"),
		}
	}
}

// ResolveBackendExecutable locates the bundled Python sidecar relative to the desktop binary.
func ResolveBackendExecutable() (string, error) {
	if override := strings.TrimSpace(os.Getenv("TXHY_SERVER_EXE")); override != "" {
		if _, err := os.Stat(override); err == nil {
			return override, nil
		}
		return "", fmt.Errorf("未找到环境变量 TXHY_SERVER_EXE 指定的后端程序: %s", override)
	}
	exePath, err := os.Executable()
	if err != nil {
		return "", err
	}
	exeDir := filepath.Dir(exePath)
	for _, c := range backendCandidatePaths(exeDir, runtime.GOOS) {
		if fi, err := os.Stat(c); err == nil && !fi.IsDir() {
			return c, nil
		}
	}
	return "", fmt.Errorf("未找到本地服务程序 backend/txhy-server（请确认安装包完整安装）")
}

func isPortAvailable(host string, port int) bool {
	ln, err := net.Listen("tcp", fmt.Sprintf("%s:%d", host, port))
	if err != nil {
		return false
	}
	_ = ln.Close()
	return true
}

func pickPort(preferred int) (int, error) {
	if preferred > 0 && isPortAvailable(DefaultHost, preferred) {
		return preferred, nil
	}
	ln, err := net.Listen("tcp", fmt.Sprintf("%s:0", DefaultHost))
	if err != nil {
		return 0, err
	}
	defer ln.Close()
	addr, ok := ln.Addr().(*net.TCPAddr)
	if !ok {
		return 0, errors.New("无法分配可用本地端口")
	}
	return addr.Port, nil
}

func generateToken() string {
	raw := make([]byte, 24)
	if _, err := rand.Read(raw); err != nil {
		return fmt.Sprintf("txhy-%d", time.Now().UnixNano())
	}
	return hex.EncodeToString(raw)
}

// Start spawns the Python backend process and polls /health until ready or failed.
func (m *Manager) Start(ctx context.Context) error {
	m.Shutdown()

	backendExe, err := ResolveBackendExecutable()
	if err != nil {
		m.setError(err.Error())
		return err
	}

	port, err := pickPort(DefaultPort)
	if err != nil {
		msg := fmt.Sprintf("本地端口分配失败: %v", err)
		m.setError(msg)
		return errors.New(msg)
	}

	token := generateToken()
	url := fmt.Sprintf("http://%s:%d", DefaultHost, port)
	tail := newRingBuffer(8192)

	cmd := exec.Command(backendExe, "--host", DefaultHost, "--port", fmt.Sprintf("%d", port))
	cmd.Dir = filepath.Dir(backendExe)
	cmd.SysProcAttr = hiddenSysProcAttr()
	cmd.Stdout = tail
	cmd.Stderr = tail
	cmd.Env = m.buildEnv(os.Environ(), token)

	if err := cmd.Start(); err != nil {
		msg := fmt.Sprintf("启动本地服务失败: %v", err)
		m.setError(msg)
		return errors.New(msg)
	}

	job := bindProcessToKillOnExitJob(cmd.Process.Pid)
	monCtx, cancel := context.WithCancel(ctx)
	exitCh := make(chan error, 1)
	exitDone := make(chan struct{})
	go func() {
		err := cmd.Wait()
		close(exitDone)
		exitCh <- err
	}()

	m.mu.Lock()
	m.cmd = cmd
	m.job = job
	m.port = port
	m.url = url
	m.ready = false
	m.lastError = ""
	m.shutdownToken = token
	m.logTail = tail
	m.stopMonitor = cancel
	m.exitDone = exitDone
	m.mu.Unlock()

	go m.waitUntilReady(monCtx, url, exitCh)
	return nil
}

func (m *Manager) waitUntilReady(ctx context.Context, url string, exitCh <-chan error) {
	client := &http.Client{Timeout: 800 * time.Millisecond}
	deadline := time.Now().Add(45 * time.Second)
	ticker := time.NewTicker(200 * time.Millisecond)
	defer ticker.Stop()

	for {
		select {
		case <-ctx.Done():
			return
		case err := <-exitCh:
			tail := m.tailText()
			msg := fmt.Sprintf("本地服务意外退出: %v", err)
			if tail != "" {
				msg = msg + "\n\n" + tail
			}
			m.setError(msg)
			return
		case <-ticker.C:
			resp, err := client.Get(url + "/health")
			if err == nil {
				_, _ = io.Copy(io.Discard, resp.Body)
				_ = resp.Body.Close()
				if resp.StatusCode == http.StatusOK {
					m.mu.Lock()
					m.ready = true
					m.lastError = ""
					m.mu.Unlock()
					go m.watchProcessExit(ctx, exitCh)
					return
				}
			}
			if time.Now().After(deadline) {
				tail := m.tailText()
				msg := "本地会议服务启动超时（45 秒内未响应 /health）"
				if tail != "" {
					msg = msg + "\n\n" + tail
				}
				m.setError(msg)
				return
			}
		}
	}
}

func (m *Manager) watchProcessExit(ctx context.Context, exitCh <-chan error) {
	select {
	case <-ctx.Done():
		return
	case err := <-exitCh:
		tail := m.tailText()
		msg := fmt.Sprintf("本地服务已停止: %v", err)
		if tail != "" {
			msg = msg + "\n\n" + tail
		}
		m.setError(msg)
	}
}

func (m *Manager) tailText() string {
	m.mu.RLock()
	buf := m.logTail
	m.mu.RUnlock()
	if buf == nil {
		return ""
	}
	return buf.String()
}

func (m *Manager) setError(msg string) {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.ready = false
	m.lastError = msg
}

// Status returns a snapshot of the sidecar state.
func (m *Manager) Status() Status {
	m.mu.RLock()
	defer m.mu.RUnlock()
	return Status{
		Ready: m.ready,
		URL:   m.url,
		Port:  m.port,
		Error: m.lastError,
	}
}

// Shutdown requests graceful FastAPI shutdown and falls back to killing the process.
func (m *Manager) Shutdown() {
	m.mu.Lock()
	cancel := m.stopMonitor
	cmd := m.cmd
	job := m.job
	url := m.url
	token := m.shutdownToken
	exitDone := m.exitDone
	m.stopMonitor = nil
	m.cmd = nil
	m.job = nil
	m.exitDone = nil
	m.ready = false
	m.mu.Unlock()

	if cancel != nil {
		cancel()
	}

	if cmd != nil && cmd.Process != nil {
		if url != "" && token != "" {
			req, reqErr := http.NewRequest(http.MethodPost, url+"/api/system/shutdown", nil)
			if reqErr == nil {
				req.Header.Set("X-Shutdown-Token", token)
				client := &http.Client{Timeout: 2 * time.Second}
				resp, err := client.Do(req)
				if err == nil {
					_ = resp.Body.Close()
				}
			}
		}
		if exitDone != nil {
			select {
			case <-exitDone:
			case <-time.After(4 * time.Second):
				_ = cmd.Process.Kill()
				<-exitDone
			}
		} else {
			_ = cmd.Process.Kill()
		}
	}

	if job != nil {
		job.Close()
	}
}
