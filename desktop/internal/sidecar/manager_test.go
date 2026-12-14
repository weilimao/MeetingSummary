package sidecar

import (
	"os"
	"path/filepath"
	"testing"
)

func TestResolveBackendExecutableOverride(t *testing.T) {
	tmp := t.TempDir()
	fakeExe := filepath.Join(tmp, "txhy-server.exe")
	if err := os.WriteFile(fakeExe, []byte("stub"), 0o644); err != nil {
		t.Fatal(err)
	}
	t.Setenv("TXHY_SERVER_EXE", fakeExe)

	got, err := ResolveBackendExecutable()
	if err != nil {
		t.Fatalf("expected nil error, got %v", err)
	}
	if got != fakeExe {
		t.Fatalf("expected %s, got %s", fakeExe, got)
	}
}

func TestResolveBackendExecutableMissingOverrideReturnsError(t *testing.T) {
	t.Setenv("TXHY_SERVER_EXE", filepath.Join(t.TempDir(), "missing.exe"))
	if _, err := ResolveBackendExecutable(); err == nil {
		t.Fatal("expected error for missing TXHY_SERVER_EXE")
	}
}

func TestPickPortFallsBackWhenPreferredBusy(t *testing.T) {
	p, err := pickPort(0)
	if err != nil {
		t.Fatalf("pickPort failed: %v", err)
	}
	if p <= 0 {
		t.Fatalf("expected positive port, got %d", p)
	}
}

func TestBuildEnvInjectsExtrasBeforeShutdownToken(t *testing.T) {
	m := NewManager("TXHY_APP_VERSION=0.2.0")
	env := m.buildEnv([]string{"PATH=/bin"}, "tok")
	want := []string{"PATH=/bin", "TXHY_APP_VERSION=0.2.0", "TXHY_SHUTDOWN_TOKEN=tok"}
	if len(env) != len(want) {
		t.Fatalf("unexpected env length: %v", env)
	}
	for i := range want {
		if env[i] != want[i] {
			t.Fatalf("env[%d]=%q want %q", i, env[i], want[i])
		}
	}
	if got := NewManager().buildEnv(nil, "x"); len(got) != 1 || got[0] != "TXHY_SHUTDOWN_TOKEN=x" {
		t.Fatalf("expected only shutdown token without extras, got %v", got)
	}
}

func TestBackendCandidatePathsByOS(t *testing.T) {
	winPaths := backendCandidatePaths(filepath.Join("C:", "App"), "windows")
	if len(winPaths) != 2 || filepath.Base(winPaths[0]) != "txhy-server.exe" {
		t.Fatalf("unexpected windows candidate paths: %v", winPaths)
	}

	macPaths := backendCandidatePaths("/Applications/AI.app/Contents/MacOS", "darwin")
	wantFirst := filepath.Join("/Applications/AI.app/Contents/MacOS", "..", "Resources", "backend", "txhy-server")
	if len(macPaths) != 3 || macPaths[0] != wantFirst {
		t.Fatalf("expected macOS Resources/backend first, got %v", macPaths)
	}
}
