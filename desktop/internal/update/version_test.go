package update

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestCompareVersions(t *testing.T) {
	cases := []struct {
		a, b string
		want int
	}{
		{"1.2.3", "1.2.3", 0},
		{"v1.2.4", "1.2.3", 1},
		{"1.2.3", "v1.10.0", -1},
		{"2.0.0", "1.99.99", 1},
		{"1.2", "1.2.0", 0},
		{"1.2.0", "1.2.0-beta.1", 1},
		{"1.2.0-beta.2", "1.2.0-beta.10", -1},
		{"1.2.0-alpha", "1.2.0-beta", -1},
		{"1.2.0+build.5", "1.2.0", 0},
	}
	for _, c := range cases {
		if got := CompareVersions(c.a, c.b); got != c.want {
			t.Errorf("CompareVersions(%q,%q)=%d want %d", c.a, c.b, got, c.want)
		}
	}
	if IsNewer("", "0.1.0") {
		t.Fatal("empty latest must never be newer")
	}
	if !IsNewer("v0.2.0", "0.1.0") || IsNewer("v0.1.0", "0.1.0") {
		t.Fatal("IsNewer mismatch")
	}
}

func TestSelectInstallerAsset(t *testing.T) {
	assets := []ReleaseAsset{
		{Name: "checksums.txt", BrowserDownloadURL: "https://x/checksums.txt"},
		{Name: "TXHY-v0.2.0-arm64-installer.exe", BrowserDownloadURL: "https://x/arm"},
		{Name: "TXHY-v0.2.0-amd64-installer.exe", BrowserDownloadURL: "https://x/amd-generic"},
		{Name: "TXHY-v0.2.0-windows-amd64-installer.exe", BrowserDownloadURL: "https://x/amd"},
	}
	got := SelectInstallerAsset(assets, "windows", "amd64")
	if got == nil || got.BrowserDownloadURL != "https://x/amd" {
		t.Fatalf("expected windows-amd64 installer, got %+v", got)
	}
	got = SelectInstallerAsset(assets[:3], "windows", "amd64")
	if got == nil || got.BrowserDownloadURL != "https://x/amd-generic" {
		t.Fatalf("expected arch fallback, got %+v", got)
	}
	if SelectInstallerAsset(assets, "darwin", "arm64") != nil {
		t.Fatal("windows-only assets must not match darwin")
	}
	if SelectInstallerAsset(assets[:1], "windows", "amd64") != nil {
		t.Fatal("no installer asset expected")
	}
}

func TestSelectInstallerAssetDarwin(t *testing.T) {
	assets := []ReleaseAsset{
		{Name: "TXHY-v0.2.0-windows-amd64-installer.exe", BrowserDownloadURL: "https://x/win"},
		{Name: "TXHY-v0.2.0-darwin-amd64.dmg", BrowserDownloadURL: "https://x/mac-amd64"},
		{Name: "TXHY-v0.2.0-darwin-arm64.dmg", BrowserDownloadURL: "https://x/mac-arm64"},
	}
	gotArm := SelectInstallerAsset(assets, "darwin", "arm64")
	if gotArm == nil || gotArm.BrowserDownloadURL != "https://x/mac-arm64" {
		t.Fatalf("expected darwin-arm64 dmg, got %+v", gotArm)
	}
	gotAmd := SelectInstallerAsset(assets, "darwin", "amd64")
	if gotAmd == nil || gotAmd.BrowserDownloadURL != "https://x/mac-amd64" {
		t.Fatalf("expected darwin-amd64 dmg, got %+v", gotAmd)
	}
}

func TestParseProxyServer(t *testing.T) {
	if u := parseProxyServer("127.0.0.1:7890", "https"); u == nil || u.String() != "http://127.0.0.1:7890" {
		t.Fatalf("plain proxy parse failed: %v", u)
	}
	if u := parseProxyServer("http=10.0.0.1:80;https=10.0.0.2:443", "https"); u == nil || u.Host != "10.0.0.2:443" {
		t.Fatalf("per-scheme https proxy parse failed: %v", u)
	}
	if u := parseProxyServer("socks=10.0.0.3:1080", "https"); u != nil {
		t.Fatalf("socks-only config should yield nil, got %v", u)
	}
	if parseProxyServer("  ", "https") != nil {
		t.Fatal("empty proxy should yield nil")
	}
}

func TestGitHubSourceLatest(t *testing.T) {
	var gotPath, gotUA string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		gotPath = r.URL.Path
		gotUA = r.Header.Get("User-Agent")
		switch r.URL.Query().Get("case") {
		default:
			_, _ = w.Write([]byte(`{"tag_name":"v0.3.0","name":"v0.3.0","body":"notes","html_url":"https://gh/rel","assets":[{"name":"a-windows-amd64-installer.exe","browser_download_url":"https://gh/a","size":10}]}`))
		}
	}))
	defer srv.Close()

	src := NewGitHubSource(srv.URL, "owner", "repo", srv.Client())
	rel, err := src.Latest(context.Background())
	if err != nil {
		t.Fatalf("Latest err: %v", err)
	}
	if gotPath != "/repos/owner/repo/releases/latest" || gotUA != DefaultUserAgent {
		t.Fatalf("unexpected request path=%q ua=%q", gotPath, gotUA)
	}
	if rel.TagName != "v0.3.0" || len(rel.Assets) != 1 || rel.Assets[0].Size != 10 {
		t.Fatalf("unexpected release: %+v", rel)
	}
}

func TestGitHubSourceErrors(t *testing.T) {
	cases := []struct {
		name    string
		handler http.HandlerFunc
		want    error
	}{
		{"not found", func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusNotFound) }, ErrNoRelease},
		{"rate limited", func(w http.ResponseWriter, _ *http.Request) {
			w.Header().Set("X-RateLimit-Remaining", "0")
			w.WriteHeader(http.StatusForbidden)
		}, ErrRateLimited},
	}
	for _, c := range cases {
		srv := httptest.NewServer(c.handler)
		_, err := NewGitHubSource(srv.URL, "o", "r", srv.Client()).Latest(context.Background())
		srv.Close()
		if !errors.Is(err, c.want) {
			t.Errorf("%s: expected %v, got %v", c.name, c.want, err)
		}
	}

	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte(`{"tag_name":""}`))
	}))
	defer srv.Close()
	if _, err := NewGitHubSource(srv.URL, "o", "r", srv.Client()).Latest(context.Background()); err == nil {
		t.Fatal("expected error for empty tag")
	}
}
