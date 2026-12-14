//go:build darwin

package sidecar

import "syscall"

func hiddenSysProcAttr() *syscall.SysProcAttr {
	return &syscall.SysProcAttr{
		Setpgid: true,
	}
}

type processJob struct {
	pgid int
}

func bindProcessToKillOnExitJob(pid int) *processJob {
	if pid <= 0 {
		return nil
	}
	return &processJob{pgid: pid}
}

func (j *processJob) Close() {
	if j == nil || j.pgid <= 0 {
		return
	}
	_ = syscall.Kill(-j.pgid, syscall.SIGTERM)
	j.pgid = 0
}
