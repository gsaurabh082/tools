import { useEffect, useState } from "react";
import { Alert, Button, Chip, LinearProgress, Stack, Typography } from "@mui/material";
import type { StartupProgress } from "../shared/types";

export function StartupBanner({ progress, onCheck }: { progress: StartupProgress; onCheck: () => void }) {
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    const update = () => setElapsed(Math.max(0, Math.floor((Date.now() - Date.parse(progress.startedAt)) / 1000)));
    update(); const timer = setInterval(update, 1000); return () => clearInterval(timer);
  }, [progress.startedAt]);
  const phases = ["Checking Windows prerequisites", "Starting WSL and Docker", "Verifying Docker and Compose", "Starting selected project"];
  const current = phases.indexOf(progress.phase);
  return <Alert severity={progress.state === "failed" ? "warning" : "info"} sx={{ mb: 2 }} action={progress.state === "failed" ? <Button color="inherit" onClick={onCheck}>System check</Button> : undefined}>
    <Typography role="status" fontWeight={700}>{progress.phase} · {elapsed}s</Typography>
    <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap sx={{ my: 1 }}>{phases.map((phase, index) => <Chip key={phase} size="small" label={phase} color={current >= 0 && index < current ? "success" : index === current ? "primary" : "default"} />)}</Stack>
    {progress.state === "working" && <LinearProgress />}{progress.detail && <Typography variant="body2">{progress.detail}</Typography>}
  </Alert>;
}
