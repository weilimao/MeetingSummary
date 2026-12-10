package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"txhy-meeting-desktop/internal/update"
)

func TestResolveAppVersionPrefersLdflags(t *testing.T) {
	orig := buildVersion
	t.Cleanup(func() { buildVersion = orig })

	buildVersion = " v1.4.2 "
	if got := resolveAppVersion(); got != "1.4.2" {
		t.Fatalf("expected ldflags version 1.4.2, got %q", got)
	}

	buildVersion = ""
	got := resolveAppVersion()
	if got == "" || got == fallbackAppVersion || strings.HasPrefix(got, "v") {
		t.Fatalf("expected wails.json productVersion fallback, got %q", got)
	}
}

func TestBuildDesktopAppRoutesWithoutUpdater(t *testing.T) {
	routes := buildDesktopAppRoutes("0.2.0", nil, func(string) error { return nil })
	if _, ok := routes[update.PathAppInfo]; !ok {
		t.Fatal("app info route must always be mounted")
	}
	if _, ok := routes[update.PathOpenURL]; !ok {
		t.Fatal("open-url route must always be mounted")
	}
	if _, ok := routes[update.PathCheck]; ok {
		t.Fatal("update routes must not be mounted without an updater")
	}
	rec := httptest.NewRecorder()
	routes[update.PathAppInfo].ServeHTTP(rec, httptest.NewRequest(http.MethodGet, update.PathAppInfo, nil))
	var info update.AppInfo
	if err := json.Unmarshal(rec.Body.Bytes(), &info); err != nil || info.UpdateSupported || info.Version != "0.2.0" {
		t.Fatalf("unexpected app info without updater: %+v err=%v", info, err)
	}
}

func TestBuildAppInfoLinks(t *testing.T) {
	info := buildAppInfo("0.2.0", true)
	if info.Repo != releaseRepoOwner+"/"+releaseRepoName {
		t.Fatalf("unexpected repo: %q", info.Repo)
	}
	if info.ReleasesURL != "https://github.com/"+info.Repo+"/releases" || !info.UpdateSupported || info.Version != "0.2.0" {
		t.Fatalf("unexpected app info: %+v", info)
	}
	if !strings.Contains(resolveUpdateCacheDir(), updateCacheSub) {
		t.Fatalf("cache dir must end with %q", updateCacheSub)
	}
}
