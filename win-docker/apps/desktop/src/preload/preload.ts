import { contextBridge, ipcRenderer } from "electron";
import type { CreateContainerRequest, KubernetesResource, RegistryLoginRequest, WinColimaBridge } from "../shared/types";

const bridge: WinColimaBridge = {
	startupNotice: () => ipcRenderer.invoke("wincolima:startupNotice"),
	startupProgress: () => ipcRenderer.invoke("wincolima:startup-progress"),
	resourceSettings: () => ipcRenderer.invoke("wincolima:resources"),
	saveResourceSettings: (settings) => ipcRenderer.invoke("wincolima:save-resources", settings),
	restartRuntime: () => ipcRenderer.invoke("wincolima:restart-runtime"),
	setComposeAutoStart: (file, enabled) => ipcRenderer.invoke("wincolima:compose-autostart", file, enabled),
	openProjectFolder: (file) => ipcRenderer.invoke("wincolima:open-project", file),
	saveLog: (text) => ipcRenderer.invoke("wincolima:save-log", text),
	cancelCompose: () => ipcRenderer.invoke("wincolima:cancel-compose"),
  status: () => ipcRenderer.invoke("wincolima:status"),
  containers: () => ipcRenderer.invoke("wincolima:containers"),
  images: () => ipcRenderer.invoke("wincolima:images"),
  networks: () => ipcRenderer.invoke("wincolima:networks"),
  volumes: () => ipcRenderer.invoke("wincolima:volumes"),
  containerAction: (id, action) => ipcRenderer.invoke("wincolima:containerAction", id, action),
  workspaceState: () => ipcRenderer.invoke("wincolima:workspaceState"),
  chooseComposeFile: () => ipcRenderer.invoke("wincolima:chooseComposeFile"),
  forgetComposeFile: (file) => ipcRenderer.invoke("wincolima:forgetComposeFile", file),
  compose: (request) => ipcRenderer.invoke("wincolima:compose", request),
  registryLogin: (request: RegistryLoginRequest) => ipcRenderer.invoke("wincolima:registryLogin", request),
  registryLogout: (registry) => ipcRenderer.invoke("wincolima:registryLogout", registry),
  pullImage: (reference) => ipcRenderer.invoke("wincolima:pullImage", reference),
  removeImage: (reference) => ipcRenderer.invoke("wincolima:removeImage", reference),
  removeNetwork: (name) => ipcRenderer.invoke("wincolima:removeNetwork", name),
  createContainer: (request: CreateContainerRequest) => ipcRenderer.invoke("wincolima:createContainer", request),
	kubernetesStatus: () => ipcRenderer.invoke("wincolima:kubernetesStatus"),
	kubernetesResources: (kind: KubernetesResource) => ipcRenderer.invoke("wincolima:kubernetesResources", kind),
	configureKubernetes: (enabled: boolean) => ipcRenderer.invoke("wincolima:configureKubernetes", enabled),
	preflight: () => ipcRenderer.invoke("wincolima:preflight"),
	installRuntime: () => ipcRenderer.invoke("wincolima:install"),
  openCliGuide: () => ipcRenderer.invoke("wincolima:open-cli-guide"),
	openComposeLog: () => ipcRenderer.invoke("wincolima:open-compose-log"),
  onRuntimeReady: (callback) => {
    const handler = () => callback();
    ipcRenderer.on("runtime:ready", handler);
    return () => ipcRenderer.removeListener("runtime:ready", handler);
  },
  onStartupProgress: (callback) => {
    const handler = (_event: Electron.IpcRendererEvent, progress: Parameters<typeof callback>[0]) => callback(progress);
    ipcRenderer.on("startup:progress", handler);
    return () => ipcRenderer.removeListener("startup:progress", handler);
  },
  onDockerChanged: (callback) => {
    const handler = () => callback();
    ipcRenderer.on("docker:changed", handler);
    return () => ipcRenderer.removeListener("docker:changed", handler);
  },
  onComposeLog: (callback) => {
    const handler = (_event: Electron.IpcRendererEvent, line: string) => callback(line);
    ipcRenderer.on("compose:log", handler);
    return () => ipcRenderer.removeListener("compose:log", handler);
  }
};

contextBridge.exposeInMainWorld("wincolima", bridge);
