package update

import (
	"bytes"
	"errors"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestIsAllowedExternalURL(t *testing.T) {
	allowed := []string{"https://github.com/weilimao/MeetingSummary"}
	cases := map[string]bool{
		"https://github.com/weilimao/MeetingSummary/releases":         true,
		"https://github.com/weilimao/MeetingSummary/releases/tag/v1":  true,
		"http://github.com/weilimao/MeetingSummary/releases":          false,
		"https://github.com/other/repo":                               false,
		"https://evil.example/https://github.com/weilimao/MeetingSum": false,
		"https://user@github.com/weilimao/MeetingSummary":             false,
		"file:///C:/Windows/System32/calc.exe":                        false,
		"":                                                            false,
	}
	for raw, want := range cases {
		if got := IsAllowedExternalURL(raw, allowed); got != want {
			t.Errorf("IsAllowedExternalURL(%q)=%v want %v", raw, got, want)
		}
	}
}

func TestOpenURLHandler(t *testing.T) {
	var opened []string
	var failNext bool
	h := OpenURLHandler(func(u string) error {
		if failNext {
			return errors.New("no browser")
		}
		opened = append(opened, u)
		return nil
	}, []string{"https://github.com/o/r"})

	do := func(method, body string) int {
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, httptest.NewRequest(method, PathOpenURL, bytes.NewBufferString(body)))
		return rec.Code
	}

	if code := do(http.MethodGet, ""); code != http.StatusMethodNotAllowed {
		t.Fatalf("expected 405, got %d", code)
	}
	if code := do(http.MethodPost, "not-json"); code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", code)
	}
	if code := do(http.MethodPost, `{"url":"https://evil.example"}`); code != http.StatusForbidden {
		t.Fatalf("expected 403, got %d", code)
	}
	if code := do(http.MethodPost, `{"url":"https://github.com/o/r/releases"}`); code != http.StatusOK {
		t.Fatalf("expected 200, got %d", code)
	}
	if len(opened) != 1 || opened[0] != "https://github.com/o/r/releases" {
		t.Fatalf("unexpected opened urls: %v", opened)
	}
	failNext = true
	if code := do(http.MethodPost, `{"url":"https://github.com/o/r"}`); code != http.StatusInternalServerError {
		t.Fatalf("expected 500 on opener failure, got %d", code)
	}
}
