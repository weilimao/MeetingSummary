package main

import (
	_ "embed"
	"encoding/json"
	"strings"
)

// buildVersion is injected at build time: wails build -ldflags "-X main.buildVersion=0.2.0".
var buildVersion = ""

//go:embed wails.json
var wailsConfigJSON []byte

const fallbackAppVersion = "0.0.0"

// resolveAppVersion returns the running version: ldflags injection first, then wails.json productVersion.
func resolveAppVersion() string {
	if v := strings.TrimLeft(strings.TrimSpace(buildVersion), "vV"); v != "" {
		return v
	}
	var cfg struct {
		Info struct {
			ProductVersion string `json:"productVersion"`
		} `json:"info"`
	}
	if err := json.Unmarshal(wailsConfigJSON, &cfg); err == nil {
		if v := strings.TrimLeft(strings.TrimSpace(cfg.Info.ProductVersion), "vV"); v != "" {
			return v
		}
	}
	return fallbackAppVersion
}
