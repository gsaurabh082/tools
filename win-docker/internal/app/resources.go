package app

import (
	"encoding/json"
	"github.com/spf13/cobra"
)

// Resource preferences are saved without interrupting any running WSL workloads.
// The start command applies the shared WSL limits on the next runtime start.
func (a *application) resourcesCmd() *cobra.Command {
	var cpu, memory int
	cmd := &cobra.Command{Use: "resources", Short: "Read or save CPU and memory preferences for the next runtime start", RunE: func(cmd *cobra.Command, _ []string) error {
		store, err := a.store()
		if err != nil {
			return err
		}
		cfg, err := store.Load()
		if err != nil {
			return err
		}
		p, err := cfg.Active()
		if err != nil {
			return err
		}
		changed := cmd.Flags().Changed("cpu") || cmd.Flags().Changed("memory")
		if cmd.Flags().Changed("cpu") {
			p.CPUs = cpu
		}
		if cmd.Flags().Changed("memory") {
			p.MemoryGiB = memory
		}
		if changed {
			cfg.Profiles[cfg.ActiveProfile] = p
			if err := store.Save(cfg); err != nil {
				return err
			}
		}
		return json.NewEncoder(cmd.OutOrStdout()).Encode(map[string]int{"cpus": p.CPUs, "memoryGiB": p.MemoryGiB, "diskGiB": p.DiskGiB})
	}}
	cmd.Flags().IntVar(&cpu, "cpu", 2, "WSL CPU limit (1–128); applied on next start")
	cmd.Flags().IntVar(&memory, "memory", 4, "WSL memory limit in GiB (1–1024); applied on next start")
	return cmd
}
