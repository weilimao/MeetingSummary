//go:build !windows && !darwin

package sidecar

import "syscall"

func hiddenSysProcAttr() *syscall.SysProcAttr {
	return nil
}

type processJob struct{}

func bindProcessToKillOnExitJob(_ int) *processJob {
	return nil
}

func (j *processJob) Close() {}
