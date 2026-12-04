package wsl

import "testing"

func TestTasklistContainsProcessRejectsReusedPID(t *testing.T) {
	if tasklistContainsProcess("chrome.exe                    20900 Console                    1     100,000 K", 20900, "wsl.exe") {
		t.Fatal("an unrelated process must not satisfy the WSL keep-alive check")
	}
	if !tasklistContainsProcess("wsl.exe                       20900 Console                    1      10,000 K", 20900, "wsl.exe") {
		t.Fatal("the actual WSL keep-alive process should be accepted")
	}
	if tasklistContainsProcess("wsl.exe                       20901 Console                    1      10,000 K", 20900, "wsl.exe") {
		t.Fatal("a mismatched PID must not be accepted")
	}
}
