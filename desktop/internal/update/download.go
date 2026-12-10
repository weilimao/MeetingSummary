package update

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
)

// progressFunc reports downloaded and total bytes (total may be 0 when unknown).
type progressFunc func(done, total int64)

// downloadFile streams url into dst via a ".part" temp file, hashing on the fly.
// The temp file is renamed only after the size check passes, so a crash never leaves a "complete-looking" installer.
func downloadFile(ctx context.Context, client *http.Client, url, dst string, expectedSize int64, onProgress progressFunc) (string, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return "", fmt.Errorf("构造下载请求失败: %w", err)
	}
	req.Header.Set("User-Agent", DefaultUserAgent)
	req.Header.Set("Accept", "application/octet-stream")

	resp, err := client.Do(req)
	if err != nil {
		return "", fmt.Errorf("下载安装包失败（请检查网络或代理设置）: %w", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("下载安装包失败 (HTTP %d)", resp.StatusCode)
	}

	total := expectedSize
	if total <= 0 && resp.ContentLength > 0 {
		total = resp.ContentLength
	}

	tmp := dst + partialFileSuffix
	out, err := os.Create(tmp)
	if err != nil {
		return "", fmt.Errorf("创建临时安装包文件失败: %w", err)
	}
	cleanupTmp := true
	defer func() {
		_ = out.Close()
		if cleanupTmp {
			_ = os.Remove(tmp)
		}
	}()

	hasher := sha256.New()
	buf := make([]byte, copyBufferSize)
	var done int64
	for {
		if err := ctx.Err(); err != nil {
			return "", err
		}
		n, readErr := resp.Body.Read(buf)
		if n > 0 {
			if _, err := out.Write(buf[:n]); err != nil {
				return "", fmt.Errorf("写入安装包失败（磁盘空间不足？）: %w", err)
			}
			_, _ = hasher.Write(buf[:n])
			done += int64(n)
			if onProgress != nil {
				onProgress(done, total)
			}
		}
		if readErr != nil {
			if errors.Is(readErr, io.EOF) {
				break
			}
			if ctxErr := ctx.Err(); ctxErr != nil {
				return "", ctxErr
			}
			return "", fmt.Errorf("下载中断: %w", readErr)
		}
	}

	if expectedSize > 0 && done != expectedSize {
		return "", fmt.Errorf("安装包大小不一致（期望 %d 字节，实际 %d 字节）", expectedSize, done)
	}
	if err := out.Close(); err != nil {
		return "", fmt.Errorf("保存安装包失败: %w", err)
	}
	_ = os.Remove(dst)
	if err := os.Rename(tmp, dst); err != nil {
		return "", fmt.Errorf("保存安装包失败: %w", err)
	}
	cleanupTmp = false
	return hex.EncodeToString(hasher.Sum(nil)), nil
}
