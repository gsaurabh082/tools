package app

import (
	"bytes"
	"encoding/json"
	"github.com/wincolima/wincolima/internal/config"
	"path/filepath"
	"testing"
)

func TestResourcePreferencesPersistWithoutChangingOtherSettings(t *testing.T) {
	store := config.Store{Path: filepath.Join(t.TempDir(), "config.yaml")}
	cfg := config.Default()
	p := cfg.Profiles[cfg.ActiveProfile]
	p.Kubernetes = true
	p.DiskGiB = 80
	cfg.Profiles[cfg.ActiveProfile] = p
	if err := store.Save(cfg); err != nil {
		t.Fatal(err)
	}
	cmd := New("test")
	var out bytes.Buffer
	cmd.SetOut(&out)
	cmd.SetArgs([]string{"--config", store.Path, "resources", "--cpu", "4", "--memory", "8"})
	if err := cmd.Execute(); err != nil {
		t.Fatal(err)
	}
	var response map[string]int
	if err := json.Unmarshal(out.Bytes(), &response); err != nil {
		t.Fatal(err)
	}
	if response["cpus"] != 4 || response["memoryGiB"] != 8 {
		t.Fatalf("unexpected settings: %v", response)
	}
	saved, err := store.Load()
	if err != nil {
		t.Fatal(err)
	}
	active, _ := saved.Active()
	if active.DiskGiB != 80 || !active.Kubernetes {
		t.Fatal("resource preferences changed unrelated configuration")
	}
}

func TestInvalidResourcePreferencesLeaveConfigUnchanged(t *testing.T) {
	store := config.Store{Path: filepath.Join(t.TempDir(), "config.yaml")}
	if err := store.Save(config.Default()); err != nil {
		t.Fatal(err)
	}
	cmd := New("test")
	cmd.SetArgs([]string{"--config", store.Path, "resources", "--memory", "0"})
	if err := cmd.Execute(); err == nil {
		t.Fatal("expected invalid memory to be rejected")
	}
	cfg, err := store.Load()
	if err != nil {
		t.Fatal(err)
	}
	active, _ := cfg.Active()
	if active.MemoryGiB != 4 {
		t.Fatal("invalid input changed saved config")
	}
}
