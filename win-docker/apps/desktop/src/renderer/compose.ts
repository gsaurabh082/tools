export type ComposeService = { name: string; service: string; state: string; health: string; ports: string };
export type ComposeSnapshot = { state: "unknown" | "running" | "partial" | "stopped" | "empty"; services?: number; rows: ComposeService[]; updatedAt: string; stale?: boolean; error?: string; detail?: string };

// Compose versions emit either a JSON array or one JSON object per line.
// Reject malformed output rather than claiming that Docker has no services.
export function summarizeCompose(output: string): ComposeSnapshot {
  const text = output.trim();
  const parsed: unknown = !text ? [] : text.startsWith("[") ? JSON.parse(text) : text.split(/\r?\n/).map((line) => JSON.parse(line));
  if (!Array.isArray(parsed)) throw new Error("Compose returned an unexpected status format.");
  const rows = parsed.map((value): ComposeService => {
    if (!value || typeof value !== "object" || typeof value.State !== "string" || typeof value.Service !== "string") throw new Error("Compose returned incomplete service status.");
    const publishers = Array.isArray(value.Publishers) ? value.Publishers : [];
    return { name: String(value.Name ?? value.Service), service: value.Service, state: value.State.toLowerCase(), health: String(value.Health ?? ""), ports: publishers.filter((p: { PublishedPort?: number }) => p.PublishedPort).map((p: { URL?: string; PublishedPort: number; TargetPort: number; Protocol?: string }) => `${p.URL || "localhost"}:${p.PublishedPort} → ${p.TargetPort}/${p.Protocol || "tcp"}`).join(", ") };
  });
  const ready = rows.filter((row) => row.state === "running" && (!row.health || row.health === "healthy")).length;
  const allStopped = rows.every((row) => ["exited", "stopped", "created"].includes(row.state));
  return { state: !rows.length ? "empty" : ready === rows.length ? "running" : allStopped ? "stopped" : "partial", services: new Set(rows.map((row) => row.service)).size, rows, updatedAt: new Date().toISOString() };
}

export function retainComposeFailure(previous: ComposeSnapshot | undefined, error: string, detail: string): ComposeSnapshot {
  return { ...(previous ?? { state: "unknown", rows: [], updatedAt: new Date().toISOString() }), stale: true, error, detail };
}

export const LOG_LIMIT = 262144;
export function boundedLog(previous: string, next: string): string {
  const text = previous ? `${previous}\n${next}` : next;
  const prefix = "[Earlier output truncated]\n";
  return text.length > LOG_LIMIT ? prefix + text.slice(-(LOG_LIMIT - prefix.length)) : text;
}

export function projectName(file: string): string {
  const parts = file.split(/[\\/]/).filter(Boolean);
  return parts.length > 1 ? `${parts[parts.length - 2]} · ${parts[parts.length - 1]}` : file;
}

export function composeRemedy(detail = ""): "registry" | "conflict" | "folder" | "retry" {
  if (/unauthorized|authentication required|pull access denied|manifest unknown/i.test(detail)) return "registry";
  if (/already in use|port is already allocated|ports are not available|address already in use|conflict.*container/i.test(detail)) return "conflict";
  if (/yaml|parse|config|bind mount|not found|no such file|environment variable/i.test(detail)) return "folder";
  return "retry";
}
