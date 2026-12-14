//go:build !windows && !darwin

package singleinstance

// Lock is a no-op single-instance lock on non-Windows platforms.
type Lock struct{}

// TryLock succeeds on non-Windows platforms.
func TryLock(_ string) (*Lock, error) {
	return &Lock{}, nil
}

// Unlock releases the lock.
func (l *Lock) Unlock() {}

// ShowAlreadyRunningMessage is a no-op on non-Windows platforms.
func ShowAlreadyRunningMessage(_ string) {}
