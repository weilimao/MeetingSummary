package update

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// pendingInstaller records a fully downloaded installer so it can be reused across app restarts.
type pendingInstaller struct {
	Version      string    `json:"version"`
	AssetName    string    `json:"asset_name"`
	Size         int64     `json:"size"`
	SHA256       string    `json:"sha256"`
	FileName     string    `json:"file_name"`
	DownloadedAt time.Time `json:"downloaded_at"`
}

// cacheStore manages the installer cache directory (%LOCALAPPDATA%\TXHYMeetingSummary\updates).
type cacheStore struct {
	dir string
}

func newCacheStore(dir string) *cacheStore {
	return &cacheStore{dir: dir}
}

func (c *cacheStore) ensureDir() error {
	if err := os.MkdirAll(c.dir, 0o755); err != nil {
		return fmt.Errorf("创建更新缓存目录失败: %w", err)
	}
	return nil
}

// installerPath maps an asset name to a sanitized file path inside the cache directory.
func (c *cacheStore) installerPath(assetName string) (string, error) {
	base := filepath.Base(strings.TrimSpace(assetName))
	if base == "" || base == "." || base == string(filepath.Separator) || strings.ContainsAny(base, `/\:`) {
		return "", fmt.Errorf("安装包文件名无效: %q", assetName)
	}
	return filepath.Join(c.dir, base), nil
}

func (c *cacheStore) metadataPath() string {
	return filepath.Join(c.dir, metadataFileName)
}

func (c *cacheStore) loadPending() (*pendingInstaller, error) {
	raw, err := os.ReadFile(c.metadataPath())
	if err != nil {
		return nil, err
	}
	var meta pendingInstaller
	if err := json.Unmarshal(raw, &meta); err != nil {
		return nil, fmt.Errorf("更新缓存元数据损坏: %w", err)
	}
	return &meta, nil
}

func (c *cacheStore) savePending(meta pendingInstaller) error {
	if err := c.ensureDir(); err != nil {
		return err
	}
	raw, err := json.MarshalIndent(meta, "", "  ")
	if err != nil {
		return err
	}
	tmp := c.metadataPath() + ".tmp"
	if err := os.WriteFile(tmp, raw, 0o644); err != nil {
		return fmt.Errorf("写入更新缓存元数据失败: %w", err)
	}
	return os.Rename(tmp, c.metadataPath())
}

// findValidPending returns the cached installer path when metadata matches the release and the file is intact.
func (c *cacheStore) findValidPending(version, assetName string, size int64) (string, bool) {
	meta, err := c.loadPending()
	if err != nil {
		return "", false
	}
	if NormalizeVersion(meta.Version) != NormalizeVersion(version) || meta.AssetName != assetName {
		return "", false
	}
	if size > 0 && meta.Size != size {
		return "", false
	}
	path, err := c.installerPath(meta.FileName)
	if err != nil {
		return "", false
	}
	if err := verifyFile(path, meta.Size, meta.SHA256); err != nil {
		return "", false
	}
	return path, true
}

// verifyPath re-checks the cached installer recorded in metadata right before installation.
func (c *cacheStore) verifyPath(path string) error {
	meta, err := c.loadPending()
	if err != nil {
		return ErrInstallerCorrupted
	}
	expected, err := c.installerPath(meta.FileName)
	if err != nil || !strings.EqualFold(filepath.Clean(expected), filepath.Clean(path)) {
		return ErrInstallerCorrupted
	}
	return verifyFile(path, meta.Size, meta.SHA256)
}

// cleanup removes every cached file except keepPath (empty keepPath clears the whole cache).
func (c *cacheStore) cleanup(keepPath string) {
	entries, err := os.ReadDir(c.dir)
	if err != nil {
		return
	}
	keep := filepath.Clean(keepPath)
	for _, e := range entries {
		full := filepath.Join(c.dir, e.Name())
		if keepPath != "" && (strings.EqualFold(filepath.Clean(full), keep) || e.Name() == metadataFileName) {
			continue
		}
		_ = os.RemoveAll(full)
	}
}

func verifyFile(path string, size int64, expectedSHA string) error {
	info, err := os.Stat(path)
	if err != nil || info.IsDir() {
		return ErrInstallerCorrupted
	}
	if size > 0 && info.Size() != size {
		return ErrInstallerCorrupted
	}
	if expectedSHA == "" {
		return nil
	}
	sum, err := fileSHA256(path)
	if err != nil || !strings.EqualFold(sum, expectedSHA) {
		return ErrInstallerCorrupted
	}
	return nil
}

func fileSHA256(path string) (string, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return "", err
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}
