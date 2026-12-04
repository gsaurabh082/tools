// Build in an isolated directory inside release, then publish only verified artifacts.
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const { spawnSync } = require("node:child_process");
const { createRequire } = require("node:module");
const desktop = path.resolve(__dirname, "../apps/desktop");
const requireDesktop = createRequire(path.join(desktop, "package.json"));
const pkg = requireDesktop("./package.json");
const release = path.join(desktop, "release");
const staging = path.join(release, `.packaging-${crypto.randomUUID()}`);
const output = path.join(staging, "app");
const startedAt = new Date();

try {
  fs.mkdirSync(staging, { recursive: true });
  const root = path.resolve(desktop, "../..");
  const controlPlane = path.join(staging, "wincolima.exe");
  const go = spawnSync("go", ["build", "-trimpath", "-ldflags", `-s -w -X main.version=v${pkg.version}`, "-o", controlPlane, "./cmd/wincolima"], { cwd: root, env: { ...process.env, GOCACHE: process.env.GOCACHE || path.join(root, ".codex-go-cache") }, stdio: "inherit", windowsHide: true });
  if (go.error) throw go.error;
  if (go.status !== 0) throw new Error("Control-plane build failed; installer packaging was stopped.");
  const config = { ...pkg.build, directories: { ...pkg.build.directories, output }, extraResources: [{ from: controlPlane, to: "bin/wincolima.exe" }, { from: path.join(root, "scripts/packaged-bootstrap.ps1"), to: "bootstrap/packaged-bootstrap.ps1" }] };
  const configPath = path.join(staging, "builder.json");
  fs.writeFileSync(configPath, JSON.stringify(config));
  const result = spawnSync(process.execPath, [requireDesktop.resolve("electron-builder/cli.js"), "--win", "nsis", "--publish", "never", "--config", configPath], { cwd: desktop, stdio: "inherit", windowsHide: true });
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error(`Installer packaging failed (${result.status ?? result.signal}). No release was published.`);
  const name = `WinColima-${pkg.version}-setup.exe`;
  const installer = path.join(output, name);
  const stat = fs.statSync(installer);
  const bytes = fs.readFileSync(installer);
  if (stat.mtimeMs < startedAt.getTime() - 2000 || bytes.length < 1024 * 1024 || bytes.subarray(0, 2).toString() !== "MZ") throw new Error("Installer is missing, stale, or invalid.");
  const asar = requireDesktop("@electron/asar");
  const embedded = JSON.parse(asar.extractFile(path.join(output, "win-unpacked/resources/app.asar"), "package.json").toString());
  if (embedded.version !== pkg.version || embedded.name !== pkg.name || !fs.existsSync(path.join(output, "win-unpacked/WinColima.exe"))) throw new Error("Packaged application version or product name does not match this release.");
  const bundledCli = fs.readFileSync(path.join(output, "win-unpacked/resources/bin/wincolima.exe"));
  if (!bundledCli.equals(fs.readFileSync(controlPlane))) throw new Error("The installer bundles an outdated control plane.");
  const yaml = requireDesktop("js-yaml");
  const metadata = yaml.load(fs.readFileSync(path.join(output, "latest.yml"), "utf8"));
  const sha512 = crypto.createHash("sha512").update(bytes).digest("base64");
  if (metadata.version !== pkg.version || metadata.path !== name || metadata.sha512 !== sha512) throw new Error("Installer update metadata failed verification.");
  const manifest = { version: pkg.version, builtAt: new Date().toISOString(), installer: name, bytes: stat.size, sha256: crypto.createHash("sha256").update(bytes).digest("hex"), controlPlaneSha256: crypto.createHash("sha256").update(bundledCli).digest("hex") };
  fs.writeFileSync(path.join(output, "build-manifest.json"), JSON.stringify(manifest, null, 2) + "\n");
  fs.copyFileSync(controlPlane, path.join(output, "wincolima.exe"));
  const artifacts = [name, `${name}.blockmap`, "latest.yml", "build-manifest.json", "wincolima.exe"];
  for (const artifact of artifacts) if (!fs.existsSync(path.join(output, artifact))) throw new Error(`Missing release artifact: ${artifact}`);
  for (const artifact of artifacts) {
    const source = path.join(output, artifact);
    if (!fs.existsSync(source)) throw new Error(`Missing release artifact: ${artifact}`);
    const temporary = path.join(release, `${artifact}.partial`);
    fs.copyFileSync(source, temporary);
    fs.renameSync(temporary, path.join(release, artifact));
  }
  console.log(`Verified installer: ${path.join(release, name)}\nSize: ${stat.size} bytes\nSHA-256: ${manifest.sha256}`);
  // Retain the fresh unpacked application here for the optional MSI workflow.
  fs.writeFileSync(path.join(release, "packaged-directory.txt"), path.join(output, "win-unpacked"), "utf8");
} catch (error) {
  console.error(error.message);
  console.error(`Build files, if any: ${staging}`);
  process.exitCode = 1;
}
