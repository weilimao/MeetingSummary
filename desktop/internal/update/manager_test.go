package update

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strconv"
	"sync"
	"testing"
	"time"
)

type fakeSource struct {
	mu  sync.Mutex
	rel *Release
	err error
}

func (f *fakeSource) Latest(context.Context) (*Release, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.rel, f.err
}

type fakeInstaller struct {
	mu        sync.Mutex
	supported bool
	launched  []string
	err       error
}

func (f *fakeInstaller) Supported() bool { return f.supported }

func (f *fakeInstaller) Launch(path string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.launched = append(f.launched, path)
	return f.err
}

func (f *fakeInstaller) launchCount() int {
	f.mu.Lock()
	defer f.mu.Unlock()
	return len(f.launched)
}

const assetName = "TXHYMeetingSummary-v0.2.0-windows-amd64-installer.exe"

func newPayloadServer(t *testing.T, payload []byte) *httptest.Server {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Length", strconv.Itoa(len(payload)))
		_, _ = w.Write(payload)
	}))
	t.Cleanup(srv.Close)
	return srv
}

func newTestManager(t *testing.T, src ReleaseSource, inst Installer, client *http.Client, hook func()) (*Manager, string) {
	t.Helper()
	cacheDir := filepath.Join(t.TempDir(), "updates")
	m, err := NewManager(Config{
		CurrentVersion:    "v0.1.0",
		CacheDir:          cacheDir,
		Source:            src,
		Installer:         inst,
		DownloadClient:    client,
		OnInstallLaunched: hook,
		GOOS:              "windows",
		GOARCH:            "amd64",
		QuitDelay:         time.Millisecond,
	})
	if err != nil {
		t.Fatalf("NewManager err: %v", err)
	}
	t.Cleanup(m.Close)
	return m, cacheDir
}

func waitForPhase(t *testing.T, m *Manager, want Phase) Status {
	t.Helper()
	deadline := time.Now().Add(5 * time.Second)
	for time.Now().Before(deadline) {
		st := m.Status()
		if st.Phase == want {
			return st
		}
		time.Sleep(10 * time.Millisecond)
	}
	t.Fatalf("timeout waiting for phase %s, last=%+v", want, m.Status())
	return Status{}
}

func releaseFor(url string, size int64) *Release {
	return &Release{
		TagName: "v0.2.0",
		Name:    "v0.2.0",
		Body:    "### v0.2.0\n- new",
		HTMLURL: "https://github.com/o/r/releases/tag/v0.2.0",
		Assets:  []ReleaseAsset{{Name: assetName, BrowserDownloadURL: url, Size: size}},
	}
}

func TestNewManagerValidatesConfig(t *testing.T) {
	if _, err := NewManager(Config{Installer: &fakeInstaller{}, CacheDir: "x"}); err == nil {
		t.Fatal("expected error without Source")
	}
	if _, err := NewManager(Config{Source: &fakeSource{}, CacheDir: "x"}); err == nil {
		t.Fatal("expected error without Installer")
	}
	if _, err := NewManager(Config{Source: &fakeSource{}, Installer: &fakeInstaller{}}); err == nil {
		t.Fatal("expected error without CacheDir")
	}
}

func TestCheckLatestAndError(t *testing.T) {
	src := &fakeSource{rel: &Release{TagName: "v0.1.0"}}
	m, _ := newTestManager(t, src, &fakeInstaller{supported: true}, http.DefaultClient, nil)

	st, err := m.Check(context.Background())
	if err != nil || st.Phase != PhaseLatest || st.LatestVersion != "0.1.0" || st.CurrentVersion != "0.1.0" {
		t.Fatalf("expected latest phase, got %+v err=%v", st, err)
	}

	src.err = ErrRateLimited
	st, err = m.Check(context.Background())
	if !errors.Is(err, ErrRateLimited) || st.Phase != PhaseError || st.Error == "" {
		t.Fatalf("expected error phase, got %+v err=%v", st, err)
	}

	if _, err := m.StartDownload(); !errors.Is(err, ErrNoUpdateAvailable) {
		t.Fatalf("expected ErrNoUpdateAvailable, got %v", err)
	}
	if _, err := m.Install(); !errors.Is(err, ErrNotDownloaded) {
		t.Fatalf("expected ErrNotDownloaded, got %v", err)
	}
}

func TestFullUpdateFlowWithCacheReuse(t *testing.T) {
	payload := bytes.Repeat([]byte("TXHY-INSTALLER-"), 20000)
	dl := newPayloadServer(t, payload)
	src := &fakeSource{rel: releaseFor(dl.URL+"/installer.exe", int64(len(payload)))}
	inst := &fakeInstaller{supported: true}
	hookCalled := make(chan struct{}, 1)
	m, cacheDir := newTestManager(t, src, inst, dl.Client(), func() { hookCalled <- struct{}{} })

	// 1. check -> available
	st, err := m.Check(context.Background())
	if err != nil || st.Phase != PhaseAvailable || !st.CanAutoInstall || st.AssetName != assetName {
		t.Fatalf("expected available, got %+v err=%v", st, err)
	}

	// 2. download -> downloaded, file + metadata written
	if st, err = m.StartDownload(); err != nil || st.Phase != PhaseDownloading {
		t.Fatalf("expected downloading, got %+v err=%v", st, err)
	}
	st = waitForPhase(t, m, PhaseDownloaded)
	if st.Percent != 100 || st.DownloadedBytes != int64(len(payload)) {
		t.Fatalf("unexpected downloaded status: %+v", st)
	}
	got, err := os.ReadFile(filepath.Join(cacheDir, assetName))
	if err != nil || !bytes.Equal(got, payload) {
		t.Fatalf("installer file mismatch err=%v", err)
	}
	if _, err := os.Stat(filepath.Join(cacheDir, assetName+partialFileSuffix)); !os.IsNotExist(err) {
		t.Fatal(".part temp file must be removed after success")
	}

	// 3. a fresh manager (simulated restart) reuses the verified cache
	m2, err := NewManager(Config{
		CurrentVersion: "0.1.0", CacheDir: cacheDir, Source: src, Installer: inst,
		DownloadClient: dl.Client(), GOOS: "windows", GOARCH: "amd64",
		OnInstallLaunched: func() { hookCalled <- struct{}{} }, QuitDelay: time.Millisecond,
	})
	if err != nil {
		t.Fatalf("NewManager err: %v", err)
	}
	st, err = m2.Check(context.Background())
	if err != nil || st.Phase != PhaseDownloaded || !st.Cached {
		t.Fatalf("expected cached downloaded, got %+v err=%v", st, err)
	}

	// 4. install -> installer launched + quit hook fired
	st, err = m2.Install()
	if err != nil || st.Phase != PhaseInstalling {
		t.Fatalf("expected installing, got %+v err=%v", st, err)
	}
	if inst.launchCount() != 1 {
		t.Fatalf("expected installer launched once, got %d", inst.launchCount())
	}
	select {
	case <-hookCalled:
	case <-time.After(2 * time.Second):
		t.Fatal("OnInstallLaunched hook not invoked")
	}
}

func TestInstallRejectsTamperedInstaller(t *testing.T) {
	payload := bytes.Repeat([]byte("A"), 4096)
	dl := newPayloadServer(t, payload)
	src := &fakeSource{rel: releaseFor(dl.URL, int64(len(payload)))}
	inst := &fakeInstaller{supported: true}
	m, cacheDir := newTestManager(t, src, inst, dl.Client(), nil)

	if _, err := m.Check(context.Background()); err != nil {
		t.Fatalf("check err: %v", err)
	}
	if _, err := m.StartDownload(); err != nil {
		t.Fatalf("download err: %v", err)
	}
	waitForPhase(t, m, PhaseDownloaded)

	tampered := bytes.Repeat([]byte("B"), 4096)
	if err := os.WriteFile(filepath.Join(cacheDir, assetName), tampered, 0o644); err != nil {
		t.Fatalf("tamper write err: %v", err)
	}
	st, err := m.Install()
	if !errors.Is(err, ErrInstallerCorrupted) || st.Phase != PhaseAvailable {
		t.Fatalf("expected corrupted rejection, got %+v err=%v", st, err)
	}
	if inst.launchCount() != 0 {
		t.Fatal("tampered installer must never be launched")
	}
}

func TestDownloadSizeMismatchAndUnsupportedInstaller(t *testing.T) {
	payload := []byte("short")
	dl := newPayloadServer(t, payload)
	src := &fakeSource{rel: releaseFor(dl.URL, 999)}
	m, cacheDir := newTestManager(t, src, &fakeInstaller{supported: true}, dl.Client(), nil)
	if _, err := m.Check(context.Background()); err != nil {
		t.Fatalf("check err: %v", err)
	}
	if _, err := m.StartDownload(); err != nil {
		t.Fatalf("download err: %v", err)
	}
	st := waitForPhase(t, m, PhaseError)
	if st.Error == "" {
		t.Fatal("expected size mismatch error message")
	}
	if _, err := os.Stat(filepath.Join(cacheDir, assetName)); !os.IsNotExist(err) {
		t.Fatal("incomplete installer must not be kept")
	}

	m2, _ := newTestManager(t, src, &fakeInstaller{supported: false}, dl.Client(), nil)
	st, err := m2.Check(context.Background())
	if err != nil || st.Phase != PhaseAvailable || st.CanAutoInstall {
		t.Fatalf("expected available without auto install, got %+v err=%v", st, err)
	}
	if _, err := m2.StartDownload(); !errors.Is(err, ErrInstallUnsupported) {
		t.Fatalf("expected ErrInstallUnsupported, got %v", err)
	}
}

func TestRoutes(t *testing.T) {
	src := &fakeSource{rel: &Release{TagName: "v0.1.0"}}
	m, _ := newTestManager(t, src, &fakeInstaller{supported: true}, http.DefaultClient, nil)
	routes := Routes(m, func() AppInfo { return AppInfo{Version: "0.1.0", Repo: "o/r"} })

	do := func(path, method string) *httptest.ResponseRecorder {
		rec := httptest.NewRecorder()
		routes[path].ServeHTTP(rec, httptest.NewRequest(method, path, nil))
		return rec
	}

	rec := do(PathAppInfo, http.MethodGet)
	var info AppInfo
	if rec.Code != http.StatusOK || json.Unmarshal(rec.Body.Bytes(), &info) != nil || info.Repo != "o/r" {
		t.Fatalf("app info route failed: %d %s", rec.Code, rec.Body.String())
	}
	if rec = do(PathCheck, http.MethodGet); rec.Code != http.StatusMethodNotAllowed {
		t.Fatalf("expected 405 for GET check, got %d", rec.Code)
	}
	rec = do(PathCheck, http.MethodPost)
	var st Status
	if rec.Code != http.StatusOK || json.Unmarshal(rec.Body.Bytes(), &st) != nil || st.Phase != PhaseLatest {
		t.Fatalf("check route failed: %d %s", rec.Code, rec.Body.String())
	}
	if rec = do(PathDownload, http.MethodPost); rec.Code != http.StatusConflict {
		t.Fatalf("expected 409 when no update, got %d", rec.Code)
	}
	if rec = do(PathInstall, http.MethodPost); rec.Code != http.StatusConflict {
		t.Fatalf("expected 409 when not downloaded, got %d", rec.Code)
	}
	src.err = ErrRateLimited
	if rec = do(PathCheck, http.MethodPost); rec.Code != http.StatusTooManyRequests {
		t.Fatalf("expected 429 when rate limited, got %d", rec.Code)
	}
	if rec = do(PathStatus, http.MethodGet); rec.Code != http.StatusOK {
		t.Fatalf("status route failed: %d", rec.Code)
	}
}
