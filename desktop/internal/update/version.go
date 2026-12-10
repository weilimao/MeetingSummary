package update

import (
	"strconv"
	"strings"
)

// NormalizeVersion trims whitespace and a leading "v"/"V" (e.g. " v1.2.3 " -> "1.2.3").
func NormalizeVersion(v string) string {
	v = strings.TrimSpace(v)
	return strings.TrimLeft(v, "vV")
}

// CompareVersions compares two semantic-version-like strings.
// It returns 1 if a > b, -1 if a < b, and 0 if equal. A pre-release (1.2.0-beta) sorts before its release (1.2.0).
func CompareVersions(a, b string) int {
	coreA, preA := splitVersion(NormalizeVersion(a))
	coreB, preB := splitVersion(NormalizeVersion(b))

	n := len(coreA)
	if len(coreB) > n {
		n = len(coreB)
	}
	for i := 0; i < n; i++ {
		var x, y int
		if i < len(coreA) {
			x = coreA[i]
		}
		if i < len(coreB) {
			y = coreB[i]
		}
		if x != y {
			if x > y {
				return 1
			}
			return -1
		}
	}

	switch {
	case preA == "" && preB == "":
		return 0
	case preA == "":
		return 1
	case preB == "":
		return -1
	}
	return comparePrerelease(preA, preB)
}

// IsNewer reports whether latest is strictly newer than current.
func IsNewer(latest, current string) bool {
	if NormalizeVersion(latest) == "" {
		return false
	}
	return CompareVersions(latest, current) > 0
}

func splitVersion(v string) ([]int, string) {
	if idx := strings.Index(v, "+"); idx >= 0 {
		v = v[:idx]
	}
	pre := ""
	if idx := strings.Index(v, "-"); idx >= 0 {
		pre = v[idx+1:]
		v = v[:idx]
	}
	parts := strings.Split(v, ".")
	core := make([]int, 0, len(parts))
	for _, p := range parts {
		n, err := strconv.Atoi(strings.TrimSpace(p))
		if err != nil || n < 0 {
			n = 0
		}
		core = append(core, n)
	}
	return core, pre
}

func comparePrerelease(a, b string) int {
	pa := strings.Split(a, ".")
	pb := strings.Split(b, ".")
	for i := 0; i < len(pa) && i < len(pb); i++ {
		na, errA := strconv.Atoi(pa[i])
		nb, errB := strconv.Atoi(pb[i])
		switch {
		case errA == nil && errB == nil:
			if na != nb {
				if na > nb {
					return 1
				}
				return -1
			}
		case errA == nil:
			return -1
		case errB == nil:
			return 1
		default:
			if c := strings.Compare(pa[i], pb[i]); c != 0 {
				return c
			}
		}
	}
	switch {
	case len(pa) > len(pb):
		return 1
	case len(pa) < len(pb):
		return -1
	}
	return 0
}
