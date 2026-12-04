import { useState } from "react";
import { Alert, Box, Button, Checkbox, Chip, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel, MenuItem, Paper, Select, Stack, Typography } from "@mui/material";
import type { ComposeAction } from "../shared/types";
import { composeRemedy, projectName, type ComposeSnapshot } from "./compose";
import { LogViewer } from "./LogViewer";

export type ProjectOperation = { state: "working" | "completed" | "failed" | "cancelled"; label: string; log: string; startedAt: string };
type Props = { file?: string; recentFiles: string[]; snapshot?: ComposeSnapshot; busy: boolean; operation?: ProjectOperation; autoStart: boolean; onAutoStart: (enabled: boolean) => void; onCancel: () => void; onChoose: () => void; onSelect: (file: string) => void; onForget: (file: string) => void; onAction: (action: ComposeAction, options?: { removeVolumes?: boolean; removeImages?: boolean }) => void; onResolve: () => void; onDetails: () => void; onServiceLogs: (name: string) => void; onOpenRegistry: () => void; onOpenContainers: () => void };

export function ComposePanel(props: Props) {
  const { file, recentFiles, snapshot, busy, operation, autoStart, onAutoStart, onCancel, onChoose, onSelect, onForget, onAction, onResolve, onDetails, onServiceLogs, onOpenRegistry, onOpenContainers } = props;
  const [more, setMore] = useState(false);
  const [remove, setRemove] = useState(false);
  const [resolve, setResolve] = useState(false);
  const [removeVolumes, setRemoveVolumes] = useState(false);
  const [removeImages, setRemoveImages] = useState(false);
  const remedy = composeRemedy(snapshot?.detail);
  const openFolder = () => { if (file) void window.wincolima.openProjectFolder(file).catch(onDetails); };
  const statusLabel = snapshot?.stale ? "Status needs refresh" : snapshot?.state === "partial" ? "Some services need attention" : snapshot?.state === "running" ? "Running" : snapshot?.state === "stopped" ? "Stopped" : snapshot?.state === "empty" ? "No containers created" : "Status unavailable";
  return <Stack spacing={2}>
    <Paper variant="outlined" sx={{ p: 2 }}>
      <Typography variant="h6">{file ? projectName(file) : "Choose a Compose project"}</Typography>
      <Typography variant="body2" color="text.secondary" sx={{ overflowWrap: "anywhere", mb: 2 }}>{file ?? "Select a compose.yaml or docker-compose.yml file to begin."}</Typography>
      <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
        <Button onClick={onChoose}>Choose file</Button><Button disabled={!file} onClick={openFolder}>Open folder</Button>
        {recentFiles.length > 0 && <Select size="small" displayEmpty value={file && recentFiles.includes(file) ? file : ""} onChange={(event) => onSelect(event.target.value)} sx={{ maxWidth: 360 }} renderValue={(value) => value ? projectName(value) : "Recent projects"}>
          {recentFiles.map((recent) => <MenuItem key={recent} value={recent} title={recent}>{projectName(recent)}</MenuItem>)}
        </Select>}
        <Button disabled={!file || busy} onClick={() => file && onForget(file)}>Forget project</Button>
      </Stack>
      <FormControlLabel control={<Checkbox checked={autoStart} disabled={!file || busy} onChange={(event) => onAutoStart(event.target.checked)} />} label="Start this project when WinColima opens" />
      <Typography variant="caption" color="text.secondary" sx={{ display: "block" }}>One project can be selected for automatic startup.</Typography>
    </Paper>
    <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
      <Button variant="contained" onClick={() => onAction("up")} disabled={!file || busy}>Start</Button>
      <Button variant="outlined" onClick={() => onAction("stop")} disabled={!file || busy}>Stop</Button>
      <Button variant="outlined" onClick={() => onAction("restart")} disabled={!file || busy}>Restart</Button>
      <Button onClick={() => onAction("logs")} disabled={!file || busy}>Logs</Button>
      <Button onClick={() => setMore(true)} disabled={!file || busy}>More actions</Button>
    </Stack>
    {snapshot?.error && <Alert severity="warning"><Typography>{snapshot.error}</Typography><Stack direction="row" useFlexGap flexWrap="wrap">
      <Button onClick={onDetails}>View details</Button>
      {remedy === "registry" && <Button onClick={onOpenRegistry}>Sign in to registry</Button>}
      {remedy === "folder" && <Button onClick={openFolder}>Open project folder</Button>}
      {remedy === "conflict" && <Button disabled={busy} onClick={() => setResolve(true)}>Resolve conflict</Button>}
      <Button disabled={busy} onClick={() => onAction("ps")}>Refresh status</Button>
    </Stack></Alert>}
    {operation && <Paper variant="outlined" sx={{ p: 2 }}><LogViewer text={operation.log} status={`${operation.label}: ${operation.state}`} onCancel={operation.state === "working" ? onCancel : undefined} /></Paper>}
    <Paper variant="outlined" sx={{ p: 2 }}>
      <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center">
        <Chip label={statusLabel} color={snapshot?.stale || snapshot?.state === "partial" ? "warning" : snapshot?.state === "running" ? "success" : "default"} />
        <Typography>{snapshot?.services === undefined ? "Service count unavailable" : `${snapshot.services} services · ${snapshot.rows.length} containers`}</Typography>
        {snapshot && <Typography variant="caption">{snapshot.stale ? "Last known status" : "Updated"} {new Date(snapshot.updatedAt).toLocaleTimeString()}</Typography>}
        <Button disabled={!file || busy} onClick={() => onAction("ps")}>Refresh</Button><Button onClick={onOpenContainers}>View containers</Button>
      </Stack>
      {snapshot?.rows.map((row) => <Box key={row.name} sx={{ py: 1.5, borderBottom: "1px solid", borderColor: "divider" }}>
        <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap"><Typography fontWeight={700}>{row.service}</Typography><Chip size="small" label={`${row.state}${row.health ? ` · ${row.health}` : ""}`} /><Button disabled={busy} onClick={() => onServiceLogs(row.name)}>Logs</Button></Stack>
        <Typography variant="caption" color="text.secondary">{row.name}</Typography><Typography variant="body2">{row.ports || "No published ports"}</Typography>
      </Box>)}
      {snapshot?.state === "empty" && !snapshot.stale && <Typography sx={{ mt: 2 }}>No containers have been created. Start the project, or use More actions → Plan to preview it.</Typography>}
    </Paper>
    <Dialog open={more} onClose={() => setMore(false)}><DialogTitle>Project actions</DialogTitle><DialogContent><Stack spacing={1}>
      {([ ["dry-run", "Plan startup"], ["validate", "Validate configuration"], ["pull", "Pull images"] ] as const).map(([action, label]) => <Button key={action} onClick={() => { setMore(false); onAction(action); }}>{label}</Button>)}
      <Button color="error" onClick={() => { setMore(false); setRemove(true); }}>Remove project containers</Button>
    </Stack></DialogContent></Dialog>
    <Dialog open={remove} onClose={() => setRemove(false)}><DialogTitle>Remove this project's containers?</DialogTitle><DialogContent>
      <Typography>Stops and removes containers and networks belonging to this project. Volumes and images are kept unless selected below.</Typography>
      <FormControlLabel control={<Checkbox checked={removeVolumes} onChange={(event) => setRemoveVolumes(event.target.checked)} />} label="Also delete volumes (permanent data loss)" />
      <FormControlLabel control={<Checkbox checked={removeImages} onChange={(event) => setRemoveImages(event.target.checked)} />} label="Also remove images (may be shared with other projects)" />
    </DialogContent><DialogActions><Button onClick={() => setRemove(false)}>Cancel</Button><Button color="error" onClick={() => { setRemove(false); onAction("down", { removeVolumes, removeImages }); setRemoveVolumes(false); setRemoveImages(false); }}>Remove</Button></DialogActions></Dialog>
    <Dialog open={resolve} onClose={() => setResolve(false)}><DialogTitle>Recreate this project's containers?</DialogTitle><DialogContent><Typography>This stops and removes containers belonging to this project, then starts them again. Named volumes and images are kept. Data stored only inside containers is lost. Conflicts with another project or Windows process must be resolved separately.</Typography></DialogContent><DialogActions><Button onClick={() => setResolve(false)}>Cancel</Button><Button color="warning" onClick={() => { setResolve(false); onResolve(); }}>Recreate and retry</Button></DialogActions></Dialog>
  </Stack>;
}
