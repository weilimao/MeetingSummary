package update

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"strings"
)

// GitHubSource queries the GitHub REST API for the latest published (non-draft, non-prerelease) release.
type GitHubSource struct {
	baseURL   string
	owner     string
	repo      string
	userAgent string
	client    *http.Client
}

// NewGitHubSource creates a GitHub release source. An empty baseURL falls back to DefaultAPIBaseURL.
func NewGitHubSource(baseURL, owner, repo string, client *http.Client) *GitHubSource {
	if strings.TrimSpace(baseURL) == "" {
		baseURL = DefaultAPIBaseURL
	}
	if client == nil {
		client = NewHTTPClient(CheckTimeout)
	}
	return &GitHubSource{
		baseURL:   strings.TrimRight(baseURL, "/"),
		owner:     owner,
		repo:      repo,
		userAgent: DefaultUserAgent,
		client:    client,
	}
}

// Latest fetches /repos/{owner}/{repo}/releases/latest.
func (g *GitHubSource) Latest(ctx context.Context) (*Release, error) {
	endpoint := fmt.Sprintf("%s/repos/%s/%s/releases/latest", g.baseURL, g.owner, g.repo)
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
	if err != nil {
		return nil, fmt.Errorf("构造版本查询请求失败: %w", err)
	}
	req.Header.Set("Accept", "application/vnd.github+json")
	req.Header.Set("X-GitHub-Api-Version", "2022-11-28")
	req.Header.Set("User-Agent", g.userAgent)

	resp, err := g.client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("无法连接 GitHub 检查更新（请检查网络或代理设置）: %w", err)
	}
	defer resp.Body.Close()

	body, err := io.ReadAll(io.LimitReader(resp.Body, maxReleaseBodySize))
	if err != nil {
		return nil, fmt.Errorf("读取版本信息失败: %w", err)
	}

	switch {
	case resp.StatusCode == http.StatusNotFound:
		return nil, ErrNoRelease
	case resp.StatusCode == http.StatusForbidden || resp.StatusCode == http.StatusTooManyRequests:
		if resp.Header.Get("X-RateLimit-Remaining") == "0" || resp.StatusCode == http.StatusTooManyRequests {
			return nil, ErrRateLimited
		}
		return nil, fmt.Errorf("GitHub 拒绝访问 (HTTP %d)", resp.StatusCode)
	case resp.StatusCode != http.StatusOK:
		return nil, fmt.Errorf("GitHub 返回异常状态 (HTTP %d)", resp.StatusCode)
	}

	var rel Release
	if err := json.Unmarshal(body, &rel); err != nil {
		return nil, fmt.Errorf("解析版本信息失败: %w", err)
	}
	if NormalizeVersion(rel.TagName) == "" {
		return nil, fmt.Errorf("最新版本缺少有效的版本号标签")
	}
	return &rel, nil
}

// SelectInstallerAsset picks the installer package matching the given OS/arch.
// Windows prefers "<name>-windows-<arch>-installer.exe" and falls back to any "*installer*.exe".
// Other platforms currently have no in-app installer, so nil is returned.
func SelectInstallerAsset(assets []ReleaseAsset, goos, goarch string) *ReleaseAsset {
	if goos != "windows" {
		return nil
	}
	arch := strings.ToLower(goarch)
	var archMatch, anyMatch *ReleaseAsset
	for i := range assets {
		name := strings.ToLower(assets[i].Name)
		if !strings.HasSuffix(name, installerExtension) || !strings.Contains(name, installerKeyword) {
			continue
		}
		if strings.TrimSpace(assets[i].BrowserDownloadURL) == "" {
			continue
		}
		hasArch := arch != "" && strings.Contains(name, arch)
		if hasArch && strings.Contains(name, "windows") {
			return &assets[i]
		}
		if hasArch && archMatch == nil {
			archMatch = &assets[i]
		}
		if anyMatch == nil {
			anyMatch = &assets[i]
		}
	}
	if archMatch != nil {
		return archMatch
	}
	return anyMatch
}
