package wsl

import (
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
)

// ensureKeepAlive holds a quiet WSL client session open while WinColima is
// running. Some Windows configurations suspend a WSL distro after an idle
// period even if dockerd was started in the background; that would otherwise
// end the Windows named-pipe connection unexpectedly.
func (m Manager) ensureKeepAlive(distro string) error {
	pidFile := filepath.Join(m.DataDir, "wsl-keepalive.pid")
	if raw, err := os.ReadFile(pidFile); err == nil {
		if pid, parseErr := strconv.Atoi(strings.TrimSpace(string(raw))); parseErr == nil && windowsKeepAliveRunning(pid) {
			return nil
		}
	}
	if err := os.MkdirAll(m.DataDir, 0700); err != nil {
		return fmt.Errorf("create WinColima data directory: %w", err)
	}
	cmd := exec.Command("wsl.exe", "-d", distro, "-u", "root", "--", "sh", "-lc", "while :; do sleep 3600; done")
	cmd.Stdout = io.Discard
	cmd.Stderr = io.Discard
	if err := cmd.Start(); err != nil {
		return fmt.Errorf("start WSL keepalive: %w", err)
	}
	pid := cmd.Process.Pid
	if err := cmd.Process.Release(); err != nil {
		return fmt.Errorf("detach WSL keepalive: %w", err)
	}
	if err := os.WriteFile(pidFile, []byte(strconv.Itoa(pid)), 0600); err != nil {
		return fmt.Errorf("record WSL keepalive: %w", err)
	}
	return nil
}

func (m Manager) clearKeepAlive() { _ = os.Remove(filepath.Join(m.DataDir, "wsl-keepalive.pid")) }

// windowsKeepAliveRunning must verify the executable as well as the PID. A
// Windows PID is eventually reused; accepting any process with an old PID can
// mistake an unrelated app (for example Chrome) for WinColima's WSL session and
// let the managed distro shut down underneath the Docker named-pipe relay.
func windowsKeepAliveRunning(pid int) bool {
	out, err := exec.Command("tasklist", "/FI", fmt.Sprintf("PID eq %d", pid), "/NH").Output()
	if err != nil {
		return false
	}
	return tasklistContainsProcess(string(out), pid, "wsl.exe")
}

func tasklistContainsProcess(output string, pid int, executable string) bool {
	fields := strings.Fields(output)
	if len(fields) < 2 || !strings.EqualFold(fields[0], executable) {
		return false
	}
	return fields[1] == strconv.Itoa(pid)
}
