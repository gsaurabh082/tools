package api

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// The copied test binary acts as docker.exe, so these integration tests exercise
// the real command invocation without accessing Docker or any user's project.
func TestMain(m *testing.M) {
	if os.Getenv("WINCOLIMA_FAKE_DOCKER") == "1" {
		args := strings.Join(os.Args[1:], " ")
		log, err := os.OpenFile(os.Getenv("WINCOLIMA_FAKE_DOCKER_LOG"), os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0600)
		if err != nil {
			os.Exit(2)
		}
		fmt.Fprintln(log, args)
		log.Close()
		if args == "plugin-wait" {
			time.Sleep(10 * time.Second)
			_ = os.WriteFile(os.Getenv("WINCOLIMA_FAKE_DOCKER_LOG")+".orphan", []byte("plugin survived cancellation"), 0600)
			os.Exit(0)
		}
		if args == "wait" {
			child := exec.Command(os.Args[0], "plugin-wait")
			if err := child.Start(); err != nil {
				os.Exit(3)
			}
			fmt.Println("ready")
			_ = child.Wait()
			os.Exit(0)
		}
		if strings.Contains(args, " up ") {
			fmt.Fprintln(os.Stderr, "port is already allocated")
			os.Exit(1)
		}
		if strings.Contains(args, " ps ") {
			fmt.Fprintln(os.Stderr, "warning: optional environment variable is unset")
			fmt.Print(`[{"Service":"web","Name":"web-1","State":"running","Health":"healthy"}]`)
			os.Exit(0)
		}
		fmt.Println("Stopped")
		os.Exit(0)
	}
	os.Exit(m.Run())
}

func fakeCompose(t *testing.T) (Controller, string, string) {
	t.Helper()
	dir := t.TempDir()
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	source, err := os.Open(executable)
	if err != nil {
		t.Fatal(err)
	}
	defer source.Close()
	target, err := os.Create(filepath.Join(dir, "docker.exe"))
	if err != nil {
		t.Fatal(err)
	}
	if _, err = io.Copy(target, source); err != nil {
		t.Fatal(err)
	}
	target.Close()
	log := filepath.Join(dir, "calls.log")
	t.Setenv("PATH", dir+string(os.PathListSeparator)+os.Getenv("PATH"))
	t.Setenv("WINCOLIMA_FAKE_DOCKER", "1")
	t.Setenv("WINCOLIMA_FAKE_DOCKER_LOG", log)
	compose := filepath.Join(dir, "compose.yaml")
	if err = os.WriteFile(compose, []byte("services:\n  web:\n    image: busybox:1.36.1\n"), 0600); err != nil {
		t.Fatal(err)
	}
	return Controller{Runtime: "docker", ContextName: "test"}, compose, log
}

func TestComposeConflictDoesNotTearDownProject(t *testing.T) {
	controller, file, log := fakeCompose(t)
	body, _ := json.Marshal(ComposeRequest{File: file, Action: "up"})
	request := httptest.NewRequest("POST", "/v1/compose", strings.NewReader(string(body)))
	request.Header.Set("Accept", "text/event-stream")
	recorder := httptest.NewRecorder()
	controller.composeAction(recorder, request)
	if !strings.Contains(recorder.Body.String(), "event: error") {
		t.Fatalf("expected conflict: %s", recorder.Body.String())
	}
	calls, err := os.ReadFile(log)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(calls), " down ") || len(strings.Split(strings.TrimSpace(string(calls)), "\n")) != 1 {
		t.Fatalf("unexpected destructive retry: %s", calls)
	}
}

func TestComposeStatusSeparatesWarningsFromJSON(t *testing.T) {
	controller, file, _ := fakeCompose(t)
	output, err := controller.composeExec(context.Background(), file, "ps", "ps", "--all", "--format", "json")
	if err != nil {
		t.Fatal(err)
	}
	var rows []map[string]any
	if err = json.Unmarshal([]byte(output), &rows); err != nil {
		t.Fatalf("status JSON contaminated by stderr: %s", output)
	}
	if len(rows) != 1 || rows[0]["State"] != "running" {
		t.Fatalf("unexpected status: %s", output)
	}
}

func TestComposeStopKeepsContainers(t *testing.T) {
	controller, file, log := fakeCompose(t)
	body, _ := json.Marshal(ComposeRequest{File: file, Action: "stop"})
	recorder := httptest.NewRecorder()
	controller.composeAction(recorder, httptest.NewRequest("POST", "/v1/compose", strings.NewReader(string(body))))
	if recorder.Code != 200 {
		t.Fatalf("stop failed: %s", recorder.Body.String())
	}
	calls, err := os.ReadFile(log)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.HasSuffix(strings.TrimSpace(string(calls)), " stop") || strings.Contains(string(calls), " down") {
		t.Fatalf("stop removed containers: %s", calls)
	}
}

func TestComposeCancellationStopsPluginProcessTree(t *testing.T) {
	_, _, log := fakeCompose(t)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	cmd := exec.CommandContext(ctx, "docker.exe", "wait")
	configureComposeCancellation(cmd)
	output, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	ready := make(chan bool, 1)
	go func() { scanner := bufio.NewScanner(output); ready <- scanner.Scan() && scanner.Text() == "ready" }()
	select {
	case ok := <-ready:
		if !ok {
			t.Fatal("fixture did not start its plugin")
		}
	case <-time.After(10 * time.Second):
		t.Fatal("fixture startup timed out")
	}
	cancel()
	if err := cmd.Wait(); err == nil {
		t.Fatal("cancelled command reported success")
	}
	time.Sleep(11 * time.Second)
	if _, err := os.Stat(log + ".orphan"); err == nil {
		t.Fatal("Compose plugin survived cancellation")
	}
}
