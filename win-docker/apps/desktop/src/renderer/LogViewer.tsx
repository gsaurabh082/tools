import { useState } from "react";
import { Alert, Box, Button, Stack, TextField, Typography } from "@mui/material";
import { LOG_LIMIT } from "./compose";

export function LogViewer({ text, status, onCancel }: { text: string; status?: string; onCancel?: () => void }) {
  const [query, setQuery] = useState("");
  const [notice, setNotice] = useState("");
  const bounded = text.slice(-LOG_LIMIT);
  const shown = query ? bounded.split("\n").filter((line) => line.toLowerCase().includes(query.toLowerCase())).join("\n") : bounded;
  const copy = async () => { try { await navigator.clipboard.writeText(shown); setNotice("Copied displayed output."); } catch { setNotice("Could not copy output. Try Save."); } };
  const save = async () => { try { await window.wincolima.saveLog(shown); } catch (error) { setNotice(String(error)); } };
  return <Stack spacing={1.5}>
    <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
      {status && <Typography role="status" variant="body2" fontWeight={700}>{status}</Typography>}
      <TextField size="small" label="Search output" value={query} onChange={(event) => setQuery(event.target.value)} sx={{ flex: 1, minWidth: 160 }} />
      <Button onClick={() => void copy()}>Copy</Button><Button onClick={() => void save()}>Save</Button>
      {onCancel && <Button color="warning" onClick={onCancel}>Cancel operation</Button>}
    </Stack>
    {notice && <Alert severity="info" onClose={() => setNotice("")}>{notice}</Alert>}
    <Box component="pre" tabIndex={0} sx={{ m: 0, maxHeight: 360, minHeight: 80, p: 2, whiteSpace: "pre-wrap", overflow: "auto", bgcolor: "background.default", fontSize: 12.5, fontFamily: "ui-monospace, Consolas, monospace" }}>{shown || (query ? "No matching lines." : "Waiting for output…")}</Box>
    <Typography variant="caption" color="text.secondary">Most recent 256 KiB. Copy and Save use the displayed output.</Typography>
  </Stack>;
}
