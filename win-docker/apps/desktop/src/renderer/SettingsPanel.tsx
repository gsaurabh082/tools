import { useEffect, useState } from "react";
import { Alert, Button, Stack, TextField, Typography } from "@mui/material";
import type { ResourceSettings } from "../shared/types";

export function SettingsPanel({ onChanged }: { onChanged: () => void }) {
  const [settings, setSettings] = useState<ResourceSettings>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  useEffect(() => { void window.wincolima.resourceSettings().then(setSettings).catch((error) => setError(String(error))); }, []);
  const save = async () => {
    if (!settings) return;
    setBusy(true); setError(""); setNotice("");
    try { setSettings(await window.wincolima.saveResourceSettings(settings)); setNotice("Preferences saved. Apply them at the next runtime start or restart below."); }
    catch (error) { setError(String(error)); } finally { setBusy(false); }
  };
  const restart = async () => {
    if (!window.confirm("Restart the WinColima runtime? Its running containers will be interrupted. Shared WSL limits can also affect other WSL distributions.")) return;
    setBusy(true); setError("");
    try { const result = await window.wincolima.restartRuntime(); setNotice(result.output); onChanged(); }
    catch (error) { setError(String(error)); } finally { setBusy(false); }
  };
  const valid = settings && Number.isInteger(settings.cpus) && settings.cpus >= 1 && settings.cpus <= 128 && Number.isInteger(settings.memoryGiB) && settings.memoryGiB >= 1 && settings.memoryGiB <= 1024;
  return <Stack spacing={2} sx={{ maxWidth: 660 }}>
    <Typography variant="h6">Runtime resources</Typography>
    <Alert severity="info">CPU and memory limits are shared by all WSL2 distributions. Saving preferences does not interrupt workloads. Applying shared limits may require shutting down WSL after saving your work in other distributions.</Alert>
    {error && <Alert severity="error">{error}</Alert>}{notice && <Alert severity="success">{notice}</Alert>}
    {settings && <>
      <TextField label="CPU limit" type="number" value={settings.cpus} inputProps={{ min: 1, max: 128 }} onChange={(event) => setSettings({ ...settings, cpus: Number(event.target.value) })} />
      <TextField label="Memory limit (GiB)" type="number" value={settings.memoryGiB} inputProps={{ min: 1, max: 1024 }} onChange={(event) => setSettings({ ...settings, memoryGiB: Number(event.target.value) })} />
      <Typography variant="body2" color="text.secondary">Configured disk capacity: {settings.diskGiB} GiB. This is a provisioning preference, not measured free space. Disk resizing is not performed here.</Typography>
      <Stack direction="row" spacing={1}><Button variant="contained" onClick={() => void save()} disabled={busy || !valid}>Save preferences</Button><Button onClick={() => void restart()} disabled={busy}>Restart runtime</Button></Stack>
    </>}
    <Typography variant="h6">Startup</Typography><Typography variant="body2">Choose “Start this project when WinColima opens” on a Compose project to enable automatic project startup. Starting a project manually leaves this preference unchanged.</Typography>
  </Stack>;
}
