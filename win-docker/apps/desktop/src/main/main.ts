import { app, BrowserWindow, dialog, ipcMain, shell } from "electron";
import { randomBytes } from "node:crypto";
import { execFile, spawn, type ChildProcess } from "node:child_process";
import { createServer } from "node:net";
import { promisify } from "node:util";
import path from "node:path";
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync, renameSync } from "node:fs";
import { autoUpdater } from "electron-updater";
import type { CommandResult, ComposeAction, ComposeRequest, CreateContainerRequest, KubernetesResource, PreflightCheck, PreflightReport, RegistryLoginRequest, WinColimaBridge, WorkspaceState, StartupProgress, ResourceSettings } from "../shared/types";

const execFileAsync = promisify(execFile);
let apiAddress = "127.0.0.1:38401";
const apiToken = randomBytes(32).toString("hex");
let apiProcess: ChildProcess | undefined;
let startupNotice: string | undefined;
let guideWindow: BrowserWindow | undefined;
let dashboardWindow: BrowserWindow | undefined;
let quitting = false;
let runtimeRestarting = false;
let apiRestarts = 0;
let activeCompose: AbortController | undefined;
let dockerEvents: ChildProcess | undefined;
let eventRestart: ReturnType<typeof setTimeout> | undefined;
let eventDebounce: ReturnType<typeof setTimeout> | undefined;
let startupProgress: StartupProgress = { phase: "Checking Windows prerequisites", state: "working", startedAt: new Date().toISOString() };
function progress(phase: string, state: StartupProgress["state"] = "working", detail?: string): void {
  startupProgress = { ...startupProgress, phase, state, detail };
  if (dashboardWindow && !dashboardWindow.isDestroyed()) dashboardWindow.webContents.send("startup:progress", startupProgress);
}
function watchDocker(): void {
  if (quitting || dockerEvents) return;
  dockerEvents = spawn("docker.exe", ["--context", "wincolima", "events", "--format", "{{json .}}"], { windowsHide: true, stdio: ["ignore", "pipe", "ignore"] });
  dockerEvents.stdout?.on("data", () => {
    if (eventDebounce) return;
    eventDebounce = setTimeout(() => { eventDebounce = undefined; dashboardWindow?.webContents.send("docker:changed"); }, 750);
  });
  dockerEvents.on("error", (error) => logDesktop("Docker event stream: " + error.message));
  dockerEvents.on("close", () => { dockerEvents = undefined; if (!quitting && !runtimeRestarting) eventRestart = setTimeout(watchDocker, 5000); });
}
// The dashboard window is deliberately created before WSL/Docker recovery.
// First boot can involve WSL provisioning and must never make the post-install
// Finish action look like a hung desktop application.
let runtimeInitialization: Promise<void> = Promise.resolve();
// API startup is intentionally separate from WSL recovery. The dashboard can
// immediately render its current state (including a useful offline state)
// rather than leaving every page behind a long-running bootstrap operation.
let apiInitialization: Promise<void> = Promise.resolve();

type DesktopState = WorkspaceState;

// Keep desktop diagnostics beside bootstrap diagnostics so a failed launch is
// recoverable without hunting through Electron's default application-data path.
app.setPath("userData", path.join(process.env.LOCALAPPDATA ?? app.getPath("userData"), "WinColima"));

function logDesktop(message: string): void {
  try {
    const logFile = path.join(app.getPath("userData"), "desktop.log");
    mkdirSync(path.dirname(logFile), { recursive: true });
    appendFileSync(logFile, `${new Date().toISOString()} ${message}\n`);
  } catch { /* Logging must not bring down the desktop process. */ }
}

function composeLogPath(): string { return path.join(app.getPath("userData"), "logs", "compose.log"); }

function logComposeFailure(action: ComposeAction, detail: string): void {
  try {
    const logFile = composeLogPath();
    mkdirSync(path.dirname(logFile), { recursive: true });
    // Preserve enough context for support without allowing a runaway daemon log
    // to consume a user's profile disk.
    const capped = detail.length > 262_144 ? `…truncated to final 256 KiB…\n${detail.slice(-262_144)}` : detail;
    appendFileSync(logFile, `\n${"=".repeat(80)}\n${new Date().toISOString()} Compose ${action} failed\n${capped}\n`);
  } catch { /* Diagnostics must never hide the original operation error. */ }
}

async function openComposeLog(): Promise<void> {
  const logFile = composeLogPath();
  try {
    if (!existsSync(logFile)) {
      mkdirSync(path.dirname(logFile), { recursive: true });
      writeFileSync(logFile, "No Compose failures have been recorded.\n", "utf8");
    }
    const result = await shell.openPath(logFile);
    if (result) throw new Error(result);
  } catch (error) {
    logDesktop(`Could not open Compose diagnostics: ${errorMessage(error)}`);
    throw new Error("Could not open the Compose diagnostics log.");
  }
}

function cliPath(): string {
  // The one-click development launcher passes this explicitly. Keep that
  // override first so the dashboard and the runtime always use the same binary.
  if (process.env.WINCOLIMA_BIN) return process.env.WINCOLIMA_BIN;
  const packaged = path.join(process.resourcesPath, "bin", "wincolima.exe");
  if (app.isPackaged && existsSync(packaged)) return packaged;
  // Electron's compiled main process lives in apps/desktop/out/main. Resolve
  // the locally built control plane from there instead of relying on PATH.
  const development = path.resolve(__dirname, "../../../../dist/wincolima.exe");
  if (!app.isPackaged && existsSync(development)) return development;
  return process.env.WINCOLIMA_BIN ?? "wincolima.exe";
}

function desktopStatePath(): string { return path.join(app.getPath("userData"), "desktop-state.json"); }

function readDesktopState(): DesktopState {
  try {
    const raw = JSON.parse(readFileSync(desktopStatePath(), "utf8")) as Partial<DesktopState>;
    const recentComposeFiles = Array.isArray(raw.recentComposeFiles) ? raw.recentComposeFiles.filter((value): value is string => typeof value === "string" && path.isAbsolute(value)).slice(0, 8) : [];
    const registries = Array.isArray(raw.registries) ? raw.registries.filter((profile): profile is NonNullable<DesktopState["registries"]>[number] => Boolean(profile) && typeof profile.registry === "string" && typeof profile.username === "string" && typeof profile.lastUsedAt === "string").slice(0, 12) : [];
    return {
      composeFile: typeof raw.composeFile === "string" && path.isAbsolute(raw.composeFile) ? raw.composeFile : undefined,
      composeAutoStart: raw.composeAutoStart === true,
      recentComposeFiles,
      registries
    };
  }
  catch { return {}; }
}

function saveDesktopState(state: DesktopState): void {
  try {
    mkdirSync(app.getPath("userData"), { recursive: true });
    const temporary = desktopStatePath() + ".tmp";
    writeFileSync(temporary, JSON.stringify(state), { encoding: "utf8", mode: 0o600 });
    renameSync(temporary, desktopStatePath());
  } catch (error) { logDesktop(`Could not save desktop state: ${error instanceof Error ? error.message : String(error)}`); throw new Error("Could not save your preferences. Check access to the WinColima data folder."); }
}

function rememberComposeFile(file: string): DesktopState {
  const state = readDesktopState();
  const recentComposeFiles = [file, ...(state.recentComposeFiles ?? []).filter((entry) => entry !== file)].slice(0, 8);
  const next = { ...state, recentComposeFiles };
  saveDesktopState(next);
  return next;
}

function forgetComposeFile(file: string): DesktopState {
  const state = readDesktopState();
  const recentComposeFiles = (state.recentComposeFiles ?? []).filter((entry) => entry !== file);
  const next: DesktopState = {
    ...state,
    recentComposeFiles,
    composeFile: state.composeFile === file ? undefined : state.composeFile,
    composeAutoStart: state.composeFile === file ? false : state.composeAutoStart
  };
  saveDesktopState(next);
  return next;
}

function registryName(registry: string): string { return registry.trim() || "docker.io"; }

function rememberRegistry(registry: string, username: string): void {
  const state = readDesktopState();
  const profile = { registry: registryName(registry), username: username.trim(), lastUsedAt: new Date().toISOString() };
  const registries = [profile, ...(state.registries ?? []).filter((entry) => entry.registry.toLowerCase() !== profile.registry.toLowerCase())].slice(0, 12);
  saveDesktopState({ ...state, registries });
}

function forgetRegistry(registry: string): void {
  const state = readDesktopState();
  const name = registryName(registry).toLowerCase();
  saveDesktopState({ ...state, registries: (state.registries ?? []).filter((entry) => entry.registry.toLowerCase() !== name) });
}

function errorMessage(error: unknown): string {
  if (typeof error === "object" && error !== null && "stderr" in error && typeof error.stderr === "string" && error.stderr.trim()) return error.stderr.trim();
  return error instanceof Error ? error.message : String(error);
}

function composeStartupMessage(error: unknown): string {
  const detail = errorMessage(error);
  if (detail.includes("already in use")) return "Saved Compose project was not started because one or more fixed container names already belong to existing containers. Rename or remove the compose file's container_name entries, or stop the matching project only if you own it.";
  return `Saved Compose project did not start: ${detail}`;
}

async function hasCli(): Promise<boolean> {
  try { await execFileAsync(cliPath(), ["--version"], { windowsHide: true }); return true; }
  catch { return false; }
}

async function hasDockerCompose(): Promise<boolean> {
  try { await execFileAsync("docker.exe", ["compose", "version"], { windowsHide: true, timeout: 20_000 }); return true; }
  catch { return false; }
}

async function runPackagedBootstrap(): Promise<void> {
  const bootstrap = path.join(process.resourcesPath, "bootstrap", "packaged-bootstrap.ps1");
  if (!existsSync(bootstrap)) throw new Error("The packaged WinColima recovery bootstrap is missing.");
  const result = await execFileAsync("powershell.exe", ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", bootstrap, "-Cli", cliPath()], { windowsHide: true, timeout: 20 * 60 * 1000, maxBuffer: 1024 * 1024 });
  const detail = `${result.stdout}\n${result.stderr}`.trim();
  if (detail) logDesktop(`Packaged bootstrap: ${detail}`);
}

async function ensureDockerCompose(): Promise<void> {
  if (await hasDockerCompose()) return;
  if (!app.isPackaged) throw new Error("Docker Compose is missing. Run launch-wincolima.bat to install the verified Windows Compose plugin.");
  logDesktop("Installing the verified Windows Docker Compose plugin.");
  await runPackagedBootstrap();
  if (!(await hasDockerCompose())) throw new Error("Docker Compose installation did not complete. Reopen WinColima and review %LOCALAPPDATA%\\WinColima\\logs\\setup.log.");
}

// Run a probe command and report success plus its trimmed output. Failures are
// captured (never thrown) so a single missing tool cannot abort the whole scan.
async function probe(file: string, args: string[], timeout = 20_000): Promise<{ ok: boolean; out: string }> {
  try { const r = await execFileAsync(file, args, { windowsHide: true, timeout }); return { ok: true, out: (`${r.stdout}`.trim() || `${r.stderr}`.trim()) }; }
  catch (error) { return { ok: false, out: errorMessage(error) }; }
}

async function preflight(): Promise<PreflightReport> {
  const cliOk = await hasCli();
  const [wsl, dockerCli, engine, kubectl, buildx, composeOk] = await Promise.all([
    probe("wsl.exe", ["--status"]),
    probe("docker.exe", ["--version"]),
    // The system's default Docker context can point to a stopped Docker
    // Desktop installation (or another engine) even while WinColima is healthy.
    // Probe the managed context explicitly so the System check and dashboard
    // agree with the engine that this application actually controls.
    probe("docker.exe", ["--context", "wincolima", "version", "--format", "{{.Server.Version}}"]),
    probe("kubectl.exe", ["version", "--client", "--output=yaml"]),
    probe("docker.exe", ["buildx", "version"]),
    hasDockerCompose()
  ]);
  const engineReachable = engine.ok && /\d+\.\d+/.test(engine.out);
  const checks: PreflightCheck[] = [
    { id: "wsl", name: "WSL2 platform", ok: wsl.ok, required: true, detail: wsl.ok ? "WSL is installed and responsive." : "WSL2 did not respond.", hint: wsl.ok ? undefined : "Open an elevated PowerShell, run `wsl --install`, then restart Windows and re-check." },
    { id: "cli", name: "WinColima control plane", ok: cliOk, required: true, detail: cliOk ? "wincolima.exe is available." : "The control-plane binary was not found.", hint: cliOk ? undefined : "Reinstall WinColima, or from a source checkout run `go build -o dist/wincolima.exe ./cmd/wincolima` (or launch-wincolima.bat)." },
    { id: "docker-cli", name: "Docker CLI", ok: dockerCli.ok, required: true, detail: dockerCli.ok ? dockerCli.out : "docker.exe was not found on PATH.", hint: dockerCli.ok ? undefined : "Use Install & repair, or install manually with `winget install Docker.DockerCLI`." },
    { id: "engine", name: "Docker engine", ok: engineReachable, required: true, detail: engineReachable ? `Engine ${engine.out} is reachable.` : "The Docker engine is not reachable.", hint: engineReachable ? undefined : "Click Install & repair — it starts Docker Engine inside the managed WSL2 distribution." },
    { id: "compose", name: "Docker Compose v2", ok: composeOk, required: true, detail: composeOk ? "The Compose v2 plugin is available." : "The Compose plugin is missing.", hint: composeOk ? undefined : "Install & repair installs the verified Windows Compose plugin." },
    { id: "kubectl", name: "kubectl (optional)", ok: kubectl.ok, required: false, detail: kubectl.ok ? "kubectl is available." : "kubectl not found — only needed for embedded Kubernetes.", hint: kubectl.ok ? undefined : "Install with `winget install Kubernetes.kubectl` if you plan to use Kubernetes." },
    { id: "buildx", name: "Buildx (optional)", ok: buildx.ok, required: false, detail: buildx.ok ? buildx.out : "Buildx not detected.", hint: buildx.ok ? undefined : "Buildx ships with a recent Docker CLI; Install & repair can add it." }
  ];
  return { ready: checks.filter((check) => check.required).every((check) => check.ok), checks };
}

// One-click bring-up: install missing prerequisites (packaged builds), start the
// runtime, and verify Compose. Returns a human-readable transcript either way.
async function installRuntime(): Promise<CommandResult> {
  startupProgress = { phase: "Checking Windows prerequisites", state: "working", startedAt: new Date().toISOString() };
  progress("Checking Windows prerequisites");
  const lines: string[] = [];
  try {
    if (!(await hasCli())) {
      if (app.isPackaged) { lines.push("Installing prerequisites through winget (this can take several minutes)…"); await runPackagedBootstrap(); }
      else throw new Error("The WinColima control plane binary is missing. From a source checkout, run `go build -o dist/wincolima.exe ./cmd/wincolima` or launch-wincolima.bat, then try again.");
    }
    progress("Starting WSL and Docker");
    lines.push("Starting the WinColima runtime (WSL2 + Docker Engine)…");
    const start = await execFileAsync(cliPath(), ["start", "--activate"], { windowsHide: true, timeout: 5 * 60 * 1000, maxBuffer: 1024 * 1024 });
    const detail = `${start.stdout}\n${start.stderr}`.trim();
    if (detail) lines.push(detail);
    progress("Verifying Docker and Compose");
    lines.push("Verifying Docker Compose…");
    await ensureDockerCompose();
    startupNotice = undefined;
    progress("Ready", "ready"); watchDocker();
    dashboardWindow?.webContents.send("runtime:ready");
    lines.push("Runtime checks completed. The dashboard will refresh automatically.");
    return { output: lines.join("\n") };
  } catch (error) {
    progress("Repair needs attention", "failed", errorMessage(error));
    const transcript = lines.length ? `${lines.join("\n")}\n\n` : "";
    throw new Error(`${transcript}Install & repair could not finish: ${errorMessage(error)}\n\nOpen the Setup guide for manual steps, or review %LOCALAPPDATA%\\WinColima\\desktop.log.`);
  }
}

async function recoverRuntime(): Promise<void> {
  if (!(await hasCli())) throw new Error("The embedded WinColima control plane is missing. Reinstall WinColima.");
  progress("Starting WSL and Docker");
  logDesktop("Checking and starting the WinColima runtime.");
  try {
    const result = await execFileAsync(cliPath(), ["start", "--activate"], { windowsHide: true, timeout: 5 * 60 * 1000, maxBuffer: 1024 * 1024 });
    const detail = `${result.stdout}\n${result.stderr}`.trim();
    if (detail) logDesktop(`Runtime recovery: ${detail}`);
  } catch (firstError) {
    logDesktop(`Runtime recovery requires packaged bootstrap: ${errorMessage(firstError)}`);
    if (!app.isPackaged) throw firstError;
    progress("Checking Windows prerequisites", "working", "Installing missing prerequisites. Windows may ask for permission.");
    await runPackagedBootstrap();
    progress("Starting WSL and Docker");
    const check = await execFileAsync(cliPath(), ["start", "--activate"], { windowsHide: true, timeout: 5 * 60 * 1000, maxBuffer: 1024 * 1024 });
    const checkDetail = `${check.stdout}\n${check.stderr}`.trim();
    if (checkDetail) logDesktop(`Runtime recovery after bootstrap: ${checkDetail}`);
  }
  progress("Verifying Docker and Compose");
  await ensureDockerCompose();
}

async function composeWithStreaming(request: ComposeRequest, sender: Electron.WebContents, signal: AbortSignal): Promise<CommandResult> {
  await apiInitialization;
  const response = await fetch(`http://${apiAddress}/v1/compose`, {
    method: "POST",
    headers: { Authorization: `Bearer ${apiToken}`, "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify(request),
    signal: AbortSignal.any([signal, AbortSignal.timeout(15 * 60 * 1000)])
  });
  if (!response.ok) {
    const body = await response.json() as { error?: string };
    throw new Error(body.error ?? "Compose failed");
  }
  if (!response.body) throw new Error("Compose stream unavailable");
  const lines: string[] = [];
  let receivedDone = false;
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  reading: while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const blocks = buf.split("\n\n");
    buf = blocks.pop() ?? "";
    for (const block of blocks) {
      let ev = "";
      const dataLines: string[] = [];
      for (const part of block.split("\n")) {
        if (part.startsWith("event: ")) ev = part.slice(7).trim();
        // Per the SSE spec, a multi-line payload is sent as repeated "data: "
        // lines; readers join them back with "\n" to recover the original text.
        else if (part.startsWith("data: ")) dataLines.push(part.slice(6));
      }
      const data = dataLines.join("\n");
      switch (ev) {
        case "log":
          lines.push(data);
          while (lines.join("\n").length > 262144) lines.shift();
          if (!sender.isDestroyed()) sender.send("compose:log", data);
          break;
        case "done":
          receivedDone = true;
          break reading;
        case "error":
          throw new Error(data || "Compose command failed");
      }
    }
  }
  if (!receivedDone) throw new Error("The Compose connection closed before completion was confirmed. Refresh project status before retrying.");
  await reader.cancel();
  return { output: lines.join("\n") };
}

const STREAMED_ACTIONS = new Set<ComposeAction>(["up", "stop", "down", "pull", "restart"]);

async function waitForApi(): Promise<void> {
  for (let attempt = 0; attempt < 30; attempt += 1) {
    try {
      const response = await fetch(`http://${apiAddress}/healthz`, { headers: { Authorization: `Bearer ${apiToken}` } });
      if (response.ok) return;
    } catch { /* process is still starting */ }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error("The WinColima API did not start. Start the runtime from the CLI, then reopen the dashboard.");
}

async function reserveApiAddress(): Promise<string> {
  return new Promise((resolve, reject) => {
    const reservation = createServer();
    reservation.once("error", reject);
    reservation.listen(0, "127.0.0.1", () => {
      const address = reservation.address();
      if (!address || typeof address === "string") {
        reservation.close();
        reject(new Error("Could not reserve a local dashboard API port."));
        return;
      }
      reservation.close((error) => error ? reject(error) : resolve(`127.0.0.1:${address.port}`));
    });
  });
}

async function startApi(): Promise<void> {
  if (!(await hasCli())) throw new Error("The WinColima control plane could not be found. Run launch-wincolima.bat or reinstall the packaged app.");
  // A per-window loopback port prevents an orphaned development dashboard from
  // blocking a new packaged app or receiving requests with the wrong token.
  apiAddress = await reserveApiAddress();
  apiProcess = spawn(cliPath(), ["api", "serve", "--addr", apiAddress], {
    // Do not put the bearer token in argv: process command lines are commonly
    // collected in enterprise support bundles. The token remains per-launch
    // and only exists in this parent/child process environment.
    env: { ...process.env, WINCOLIMA_API_TOKEN: apiToken },
    windowsHide: true,
    stdio: "ignore"
  });
  apiProcess.on("error", (error) => logDesktop(`API spawn failed: ${error.message}`));
  apiProcess.on("exit", (code) => {
    logDesktop(`API exited with code ${code ?? "unknown"}`);
    // Self-heal: if the dashboard API dies while the app is still running, the
    // UI would otherwise be stuck showing "engine offline" until a manual
    // relaunch. Respawn it (bounded) on a fresh port so status recovers.
    if (!quitting && !runtimeRestarting && apiRestarts < 5) {
      apiRestarts += 1;
      setTimeout(() => { apiInitialization = startApi(); void apiInitialization.catch((error) => logDesktop(`API restart failed: ${errorMessage(error)}`)); }, 1000);
    }
  });
  await waitForApi();
}

async function startSavedCompose(): Promise<void> {
  const state = readDesktopState();
  if (!state.composeAutoStart || !state.composeFile) return;
  if (!existsSync(state.composeFile)) {
    startupNotice = "The previously selected Compose file no longer exists. Choose it again from the Compose tab.";
    logDesktop(startupNotice);
    return;
  }
  try {
    await post<unknown>("/v1/compose", { file: state.composeFile, action: "up" }, undefined, false);
    logDesktop(`Started saved Compose project: ${state.composeFile}`);
  } catch (error) {
    startupNotice = composeStartupMessage(error);
    logDesktop(startupNotice);
  }
}

async function request<T>(pathName: string, init?: RequestInit, waitForStartup = true): Promise<T> {
  if (waitForStartup) await apiInitialization;
  for (let attempt = 0; attempt < 2; attempt++) {
    let response: Response;
    try {
      response = await fetch(`http://${apiAddress}${pathName}`, {
        ...init,
        headers: { Authorization: `Bearer ${apiToken}`, ...(init?.headers ?? {}) }
      });
    } catch (error) {
      if (attempt === 0 && !(error instanceof DOMException)) {
        await new Promise((r) => setTimeout(r, 1000)); // brief pause for API restart
        continue;
      }
      logDesktop(`API request failed for ${pathName}: ${errorMessage(error)}`);
      throw new Error("The WinColima dashboard service is unavailable. Restart WinColima; if it persists, run launch-wincolima.bat and review %LOCALAPPDATA%\\WinColima\\desktop.log.");
    }
    const body = await response.json() as T | { error: string };
    const apiError = typeof body === "object" && body !== null && "error" in body && typeof body.error === "string" ? body.error : "WinColima API request failed";
    if (!response.ok) throw new Error(apiError);
    return body as T;
  }
  throw new Error("The WinColima dashboard service is unavailable. Restart WinColima; if it persists, run launch-wincolima.bat and review %LOCALAPPDATA%\\WinColima\\desktop.log.");
}

function post<T>(pathName: string, body: unknown, timeoutMs?: number, waitForStartup = true, abortSignal?: AbortSignal): Promise<T> {
  return request<T>(pathName, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal: abortSignal ? (timeoutMs != null ? AbortSignal.any([abortSignal, AbortSignal.timeout(timeoutMs)]) : abortSignal) : timeoutMs != null ? AbortSignal.timeout(timeoutMs) : undefined }, waitForStartup);
}

async function resourceSettings(settings?: ResourceSettings): Promise<ResourceSettings> {
  const args = ["resources"];
  if (settings) {
    if (!Number.isInteger(settings.cpus) || settings.cpus < 1 || settings.cpus > 128 || !Number.isInteger(settings.memoryGiB) || settings.memoryGiB < 1 || settings.memoryGiB > 1024) throw new Error("Enter a whole number for CPU (1–128) and memory (1–1024 GiB).");
    args.push("--cpu", String(settings.cpus), "--memory", String(settings.memoryGiB));
  }
  const result = await execFileAsync(cliPath(), args, { windowsHide: true, timeout: 20000 });
  return JSON.parse(result.stdout) as ResourceSettings;
}
function registerIpc(): void {
	const bridge: WinColimaBridge = {
		startupNotice: () => Promise.resolve(startupNotice),
    startupProgress: () => Promise.resolve(startupProgress),
    resourceSettings: () => resourceSettings(),
    saveResourceSettings: (settings) => resourceSettings(settings),
    restartRuntime: async () => {
      if (activeCompose || runtimeRestarting || startupProgress.state === "working") throw new Error("Wait for the current startup or Compose operation to complete before restarting.");
      runtimeRestarting = true;
      startupProgress = { phase: "Starting WSL and Docker", state: "working", startedAt: new Date().toISOString() };
      progress("Starting WSL and Docker");
      try {
        dockerEvents?.kill();
        const child = apiProcess;
        if (child && child.exitCode === null) await new Promise<void>((resolve, reject) => {
          const timer = setTimeout(() => reject(new Error("The dashboard service could not stop. Reopen WinColima before restarting the runtime.")), 10000);
          child.once("exit", () => { clearTimeout(timer); resolve(); }); child.kill();
        });
        const result = await execFileAsync(cliPath(), ["restart"], { windowsHide: true, timeout: 5 * 60 * 1000, maxBuffer: 1024 * 1024 });
        progress("Ready", "ready");
        return { output: result.stdout.trim() + "\nSaved CPU and memory preferences were applied. Shared WSL limits may require a WSL shutdown before taking effect; save work in other distributions first." };
      } catch (error) { progress("Runtime restart needs attention", "failed", errorMessage(error)); throw error; }
      finally { runtimeRestarting = false; apiInitialization = startApi(); await apiInitialization; watchDocker(); dashboardWindow?.webContents.send("runtime:ready"); }
    },
    setComposeAutoStart: async (file, enabled) => {
      if (!path.isAbsolute(file) || !existsSync(file)) throw new Error("Choose an existing Compose file first.");
      const state = readDesktopState();
      const next = enabled ? { ...state, composeFile: file, composeAutoStart: true } : state.composeFile === file ? { ...state, composeAutoStart: false } : state;
      saveDesktopState(next); return next;
    },
    openProjectFolder: async (file) => { if (!path.isAbsolute(file)) throw new Error("Invalid project path."); const error = await shell.openPath(path.dirname(file)); if (error) throw new Error(error); },
    saveLog: async (text) => { const result = await dialog.showSaveDialog({ title: "Save log", defaultPath: "wincolima-log.txt", filters: [{ name: "Text log", extensions: ["txt", "log"] }] }); if (!result.canceled && result.filePath) writeFileSync(result.filePath, text.slice(-262144), "utf8"); },
    cancelCompose: async () => { activeCompose?.abort(); },
    status: () => request("/v1/status"),
    containers: () => request("/v1/containers"),
    images: () => request("/v1/images"),
		networks: () => request("/v1/networks"),
		volumes: () => request("/v1/volumes"),
		containerAction: (id, action) => request(`/v1/containers/${encodeURIComponent(id)}/${action}`, { method: "POST" }),
		workspaceState: () => Promise.resolve(readDesktopState()),
		chooseComposeFile: async () => {
			const state = readDesktopState();
			const result = await dialog.showOpenDialog({ title: "Choose a Docker Compose file", defaultPath: state.composeFile ?? state.recentComposeFiles?.[0], properties: ["openFile"], filters: [{ name: "Compose files", extensions: ["yml", "yaml"] }] });
			const file = result.canceled ? undefined : result.filePaths[0];
			if (file) rememberComposeFile(file);
			return file;
		},
		forgetComposeFile: async (file) => { forgetComposeFile(file); },
		compose: (request) => post<CommandResult>("/v1/compose", request),
		registryLogin: async (request) => { const result = await post<CommandResult>("/v1/registry/login", request, 90_000); rememberRegistry(request.registry, request.username); return result; },
		registryLogout: async (registry) => { const result = await post<CommandResult>("/v1/registry/logout", { registry }); forgetRegistry(registry); return result; },
		pullImage: (reference) => post("/v1/images/pull", { reference }),
		removeImage: (reference) => post("/v1/images/remove", { reference }),
		removeNetwork: (name) => post("/v1/networks/remove", { name }),
		createContainer: (request) => post("/v1/containers/create", request),
		kubernetesStatus: () => request("/v1/kubernetes/status"),
		kubernetesResources: (kind: KubernetesResource) => request(`/v1/kubernetes/resources/${kind}`),
		configureKubernetes: (enabled: boolean) => post("/v1/kubernetes/config", { enabled }),
		preflight: () => preflight(),
		installRuntime: () => installRuntime(),
		openCliGuide: async () => { openLocalGuide(); },
		openComposeLog: () => openComposeLog()
	};
	ipcMain.handle("wincolima:status", () => bridge.status());
  ipcMain.handle("wincolima:startup-progress", () => bridge.startupProgress());
  ipcMain.handle("wincolima:resources", () => bridge.resourceSettings());
  ipcMain.handle("wincolima:save-resources", (_event, settings: ResourceSettings) => bridge.saveResourceSettings(settings));
  ipcMain.handle("wincolima:restart-runtime", () => bridge.restartRuntime());
  ipcMain.handle("wincolima:compose-autostart", (_event, file: string, enabled: boolean) => bridge.setComposeAutoStart(file, enabled));
  ipcMain.handle("wincolima:open-project", (_event, file: string) => bridge.openProjectFolder(file));
  ipcMain.handle("wincolima:save-log", (_event, text: string) => bridge.saveLog(text));
  ipcMain.handle("wincolima:cancel-compose", () => bridge.cancelCompose());
	ipcMain.handle("wincolima:startupNotice", () => bridge.startupNotice());
  ipcMain.handle("wincolima:containers", () => bridge.containers());
  ipcMain.handle("wincolima:images", () => bridge.images());
	ipcMain.handle("wincolima:networks", () => bridge.networks());
	ipcMain.handle("wincolima:volumes", () => bridge.volumes());
	ipcMain.handle("wincolima:containerAction", (_event, id: string, action: Parameters<WinColimaBridge["containerAction"]>[1]) => bridge.containerAction(id, action));
	ipcMain.handle("wincolima:workspaceState", () => bridge.workspaceState());
	ipcMain.handle("wincolima:chooseComposeFile", () => bridge.chooseComposeFile());
	ipcMain.handle("wincolima:forgetComposeFile", (_event, file: string) => bridge.forgetComposeFile(file));
	ipcMain.handle("wincolima:compose", async (event, request: ComposeRequest) => {
    const managed = request.action !== "ps";
    if (managed && activeCompose) throw new Error("A Compose operation is already running. Wait or cancel it first.");
    const controller = managed ? new AbortController() : undefined;
    if (controller) activeCompose = controller;
		try {
			const { file, action } = request;
			const result = STREAMED_ACTIONS.has(action)
				? await composeWithStreaming(request, event.sender, controller!.signal)
				: await post<CommandResult>("/v1/compose", request, 5 * 60 * 1000, true, controller?.signal);
			rememberComposeFile(file);
									return result;
		} catch (error) {
			logComposeFailure(request.action, errorMessage(error));
      if (controller?.signal.aborted) throw new Error("Compose operation cancelled. Containers already created may still be running; refresh project status.");
			throw error;
		} finally { if (controller === activeCompose) activeCompose = undefined; }
	});
	ipcMain.handle("wincolima:registryLogin", (_event, request: RegistryLoginRequest) => bridge.registryLogin(request));
	ipcMain.handle("wincolima:registryLogout", (_event, registry: string) => bridge.registryLogout(registry));
	ipcMain.handle("wincolima:pullImage", (_event, reference: string) => bridge.pullImage(reference));
	ipcMain.handle("wincolima:removeImage", (_event, reference: string) => bridge.removeImage(reference));
	ipcMain.handle("wincolima:removeNetwork", (_event, name: string) => bridge.removeNetwork(name));
	ipcMain.handle("wincolima:createContainer", (_event, request: CreateContainerRequest) => bridge.createContainer(request));
	ipcMain.handle("wincolima:kubernetesStatus", () => bridge.kubernetesStatus());
	ipcMain.handle("wincolima:kubernetesResources", (_event, kind: KubernetesResource) => bridge.kubernetesResources(kind));
	ipcMain.handle("wincolima:configureKubernetes", (_event, enabled: boolean) => bridge.configureKubernetes(enabled));
	ipcMain.handle("wincolima:preflight", () => bridge.preflight());
	ipcMain.handle("wincolima:install", () => bridge.installRuntime());
	ipcMain.handle("wincolima:open-cli-guide", () => openLocalGuide());
	ipcMain.handle("wincolima:open-compose-log", () => openComposeLog());
}

function createWindow(): void {
  const window = new BrowserWindow({
    title: "WinColima — Docker on Windows",
    width: 1250, height: 800, minWidth: 920, minHeight: 620,
    webPreferences: { preload: path.join(__dirname, "../preload/preload.js"), contextIsolation: true, nodeIntegration: false, sandbox: true }
  });
  window.webContents.on("did-fail-load", (_event, code, description, url) => logDesktop(`Renderer load failed (${code}): ${description} (${url})`));
  window.webContents.on("console-message", (_event, level, message, line, sourceId) => logDesktop(`Renderer console [${level}] ${sourceId}:${line}: ${message}`));
  window.on("closed", () => { if (dashboardWindow === window) dashboardWindow = undefined; });
  dashboardWindow = window;
  void window.loadFile(path.join(__dirname, "../renderer/index.html")).catch((error) => logDesktop(`Renderer load rejected: ${error.message}`));
}

function openLocalGuide(): void {
  if (guideWindow && !guideWindow.isDestroyed()) {
    guideWindow.show();
    guideWindow.focus();
    return;
  }
  guideWindow = new BrowserWindow({
    title: "WinColima Setup Guide",
    width: 980, height: 760, minWidth: 720, minHeight: 560,
    autoHideMenuBar: true,
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true }
  });
  guideWindow.on("closed", () => { guideWindow = undefined; });
  void guideWindow.loadFile(path.join(__dirname, "../renderer/guide.html")).catch((error) => logDesktop(`Local guide failed to load: ${error.message}`));
}

const ownsSession = app.requestSingleInstanceLock();
if (!ownsSession) app.quit();
app.on("second-instance", () => { dashboardWindow?.show(); dashboardWindow?.focus(); });
app.whenReady().then(async () => {
  if (!ownsSession) return;
  registerIpc();
  // Start the local API before any WSL work. This keeps the desktop responsive
  // on first launch, while recovery continues in the background.
  apiInitialization = startApi().catch((error) => {
    const message = `API startup failed: ${errorMessage(error)}`;
    startupNotice ??= message;
    logDesktop(message);
    throw error;
  });
  createWindow();
  runtimeInitialization = (async () => {
    try {
      await apiInitialization;
      await recoverRuntime();
      progress("Starting selected project");
      await startSavedCompose();
      progress(startupNotice ? "Startup needs attention" : "Ready", startupNotice ? "failed" : "ready", startupNotice);
      watchDocker();
    } catch (error) {
      // The dashboard remains usable: it can show System check and the
      // friendly startup notice instead of a permanent page-level spinner.
      if (!startupNotice) startupNotice = `WinColima could not finish background setup: ${errorMessage(error)}`;
      logDesktop(startupNotice);
      progress("Startup needs attention", "failed", startupNotice);
    } finally {
      const window = dashboardWindow;
      if (window && !window.isDestroyed()) window.webContents.send("runtime:ready");
    }
  })();
  void runtimeInitialization.catch((error) => logDesktop(`Runtime initialization failed: ${errorMessage(error)}`));
  if (app.isPackaged) void autoUpdater.checkForUpdatesAndNotify().catch(() => undefined);
});
app.on("window-all-closed", () => { if (process.platform !== "darwin") app.quit(); });
app.on("before-quit", () => { quitting = true; activeCompose?.abort(); dockerEvents?.kill(); if (eventRestart) clearTimeout(eventRestart); if (eventDebounce) clearTimeout(eventDebounce); apiProcess?.kill(); });
process.on("uncaughtException", (error) => logDesktop(`Uncaught exception: ${error.stack ?? error.message}`));
process.on("unhandledRejection", (error) => logDesktop(`Unhandled rejection: ${String(error)}`));
