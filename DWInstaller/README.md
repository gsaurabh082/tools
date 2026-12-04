# DoseWatch deployment workspace

Local Windows tool for installing and uninstalling DoseWatch on a VM, independent VMs, or a distributed database/core/DataLink system. The existing DevHub **DoseWatch Install / Uninstall** entry launches this project. No cloud hosting or VM helper download is required.

## Start

Double-click `Start-DoseWatch.bat`, then open http://127.0.0.1:8096. Keep the runner window open. Alternatively use the existing DevHub entry, which selects its own local port.

For a fresh checkout, install Python 3.10+ and set up dependencies:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.\Start-DoseWatch.bat
```

The launcher also recognizes the local DevHub Python installation and the bundled Codex runtime. This workstation has ignored `.packages` dependencies for local verification. The server must bind to loopback; this tool does not provide authentication for network exposure. Run one server process, without multiple workers or reload, while operations are active.

## Guided workflow

1. **Servers:** choose standalone VMs or a distributed system, enter host addresses and shared Windows credentials, and optionally set credentials/system ID/response-file overrides per server. Open RDP from a server row. Check connections to verify WinRM, administrator rights, OS, and memory.
2. **Configure:** choose install or uninstall. For installation, provide the package URL, optional expected MD5, system identity, license, account secrets, explicit installation and storage paths, and optional tools/settings. For removal, choose preserve or delete and specify the install root and retained paths.
3. **Review:** inspect targets and execution order. Confirm that you have completed the manual prerequisites and arranged active RDP sessions. Removal additionally requires typing `UNINSTALL`.
4. **Progress:** follow actual workflow stages, per-server progress, status, and redacted logs. Export the current operation log. The browser stores only the last batch ID to reconnect after a refresh.

Stage percentages measure completed stages, not elapsed time or the vendor wizard's internal percentage. Installation runs interactively and requires a matching RDP login. Answer its prompts and click Finish. Uninstallation uses the configured supplied script and quiet vendor removal, with no RDP wizard required. Do not interpret runner completion as system acceptance or completion of all site configuration.

## Topologies and execution

**Standalone:** each VM receives the single-server component flags. Run sequentially or with up to four concurrent VMs, maximum 30 targets. A failed VM does not stop independent targets.

**Distributed:** requires exactly one database, one master core, and one master DataLink. An optional slave core and slave DataLink can be included. Use each server's actual IPv4 address. Installation runs database → master core → slave core (if present) → master DataLink → slave DataLink (if present). Removal uses the reverse dependency order as a tool policy. Distributed operations run sequentially; a failure marks later servers blocked without starting them. Review the failed VM before creating another operation: vendor installers can detect an existing installation and switch to upgrade mode.

Component flags, master/slave flags, database address/port, core-master address, and Media service address are generated from topology. Shared response-file settings are merged with per-server settings; the latter occur last. Managed keys must be set using dedicated fields. Overlapping active operations for the same entered hostname are rejected. Hostname aliases pointing to the same machine are not resolved or deduplicated; enter each VM once using a consistent address.

## Manual used

Source: **DOC2954578-8EN, Revision 7, DoseWatch 3.4.3 Installation Manual**, supplied from the local DoseWatch deliverables documentation folder.

| Manual section | Implementation |
| --- | --- |
| §5, prerequisites | Visible prerequisite review; connection checks are only a subset. Vendor checks-engine and site review remain manual. |
| §6.2, response file | Role-specific components and master/slave flags, actual distributed IPs, consistent JMS/ESB paths, explicit drive/data paths, exact response-file/executable base-name and directory check. |
| §6.3, package staging | Download on target; when supplied, MD5 must match before extraction. With no expected checksum, the review and log explicitly show verification is skipped. |
| §§6.5, 6.7, 6.8 | Database/core/DataLink installation order and supported roles. |
| §§6.10–6.11 | Post-install checklist: review vendor logs, installed documentation, and current dictionaries. |
| §§7.1, 7.16 | Post-install checklist: controlled reboot order and master/slave verification. |

The supplied document covers installation, not removal. Uninstallation uses the configured `scripts/uninstall-dosewatch-complete.ps1` adapted from your Downloads script. Reboot/readiness and dictionary updates are separate, explicitly selected workflows. Endpoint protection and site/clinical integration remain coordinated operator tasks.

## Remote installation details

WinRM must already be configured, with administrative access and a suitable authentication/trust configuration. An active RDP session for the same account is required for the temporary interactive scheduled task. The tool does not automatically alter TrustedHosts or firewall rules.

Installation creates a unique subfolder under the staging directory, downloads the ZIP, checks MD5 when supplied, extracts it, validates the response file, applies settings, and opens the vendor wizard. It updates or creates staged `secrets.json` after the vendor process exits. Optional SQL root grants are a development convenience inherited from the existing tool, off in the new UI, and only execute on standalone/database targets. Optional WinGet tools are also off in the new UI.

Response-file D:/E: path references map to C: by default, with an option to disable mapping; comments, password/secret/token/license settings, and identifiers are preserved. Dedicated path fields then take precedence. Additional package paths such as Media, RabbitMQ, observability, and service directories must be reviewed in the package response file and set through advanced overrides where necessary. `general.installLocation` is the drive containing the top-level `SerphyDose` root. Database data/my.ini paths use forward slashes.

## Configured uninstall script and recovery

The tool embeds `scripts/uninstall-dosewatch-complete.ps1` into its remote PowerShell call, so there is no helper to copy to each VM. The source script in Downloads is unchanged. Progress covers configuration discovery, service stopping, data retention, quiet vendor removal, selected component cleanup, selected environment cleanup, file/data restoration, and completion.

The script snapshots `.install4j/response.varfile` **before** any removal. Where OpenBao is present, it reconstructs the required config/service/TLS/OpenSSL variables and passes a supplemental response file to `uninstall.exe -q -varfile ...`. Older packages without OpenBao use quiet uninstall without that fix. Optional vendor/component failures are reported as warnings and selected cleanup continues; protected-path and restore-conflict checks remain fatal. Reboot-required MSI exit code 3010 is reported without initiating a reboot.

Removal is limited to a top-level `[drive]:\SerphyDose` root. The vendor uninstaller must be inside it. Preserve mode moves listed in-root paths to a unique temporary recovery folder and restores them, including on vendor failure. Retention protects the listed paths only, not every database or external file affected by the vendor uninstaller: take a suitable backup. Restore conflicts leave recovery files intact and fail the operation.

Optional UI choices:

- **Database components:** remove named MySQL/MariaDB database services and installed MariaDB 10.11 MSI entries.
- **Legacy components:** additionally remove only installed product GUIDs from the supplied script's MySQL/Workbench/Java allowlist. Requires the database-components option.
- **Machine environment:** remove the supplied script's DoseWatch variable list and dynamic OpenBao variables; remove `JAVA_HOME`/PATH entries only when they point into the selected product root. Values are never printed.
- **Additional folders:** remove only explicitly listed absolute folders, in Delete mode. Enter database, OpenBao, Media, or other product directories when needed. No blanket removal of all GE_Install/GE_Data or all MariaDB Program Files folders occurs. Protected system directories, drive roots, and approved folders that are themselves junctions or symlinks are rejected; junctions or symlinks found inside an approved folder are removed as links (their targets are never followed or deleted).

In a distributed uninstall, database/legacy-component removal and additional folder deletions apply **only to the database VM**, after core/link removal. Machine environment cleanup applies to every selected VM. Any per-host cleanup needed elsewhere should be handled separately after reviewing that host. Service cleanup uses the source script's exact service names, stops selected dependent services first, and refuses to force-stop unrelated dependencies. Only matching per-service Procrun/ErlSrv child keys are removed. Java process termination is limited to executable paths under the selected root. Monitoring-agent uninstall and Visual C++ cleanup remain manual.

The configured script also supports standalone use on the intended VM:

```powershell
# Read-only plan; no service, file, registry, or environment changes.
.\scripts\uninstall-dosewatch-complete.ps1 -InstallRoot C:\SerphyDose -PlanOnly

# Actual removal on the machine where you execute it; run elevated.
.\scripts\uninstall-dosewatch-complete.ps1 -InstallRoot C:\SerphyDose -DataDisposition Preserve -Confirmation UNINSTALL
```

The internal wiki page requested later could not be read because the browser origin-approval service timed out, despite the signed-in tab being present. No claim of compliance with unseen wiki content is made. Current source material is the supplied PDF and uninstall script.

## Credentials, logs, and lifetime

Windows credentials, license values, password fields, response-file override values, and full package URLs are redacted from runner output. They are passed to PowerShell over stdin. The UI clears install/uninstall secret fields after acceptance; connection checks retain credentials in the form so you can continue. No credentials are put in browser storage or batch history. Input remains in process memory while a job is queued/running. Optional local `defaults.json` is plaintext, ignored by Git, and may sync if this folder is in OneDrive. Existing matching-account defaults still apply to blank inputs.

To save passwords for several Windows accounts, add a `credentials` list to `defaults.json`; a blank password field uses the entry whose username matches the selected one (`.\` prefix and case ignored). The older single `password_username`/`password` pair still works when no list is present:

```json
"credentials": [
  { "username": ".\\Administrator", "password": "..." },
  { "username": ".\\vmadmin",       "password": "..." }
]
```

RDP launch temporarily stages a Windows credential with cmdkey and removes it when the client exits. The install runner temporarily stages the license in an ACL-restricted VM script and copies it to that VM session's clipboard; cleanup clears the clipboard and removes the runner. The response file and secrets.json on the VM may contain secrets and should be protected using your normal operational controls.

Jobs and logs are in memory and disappear on service restart. Each job retains the latest 3000 output lines. Connection checks time out after 45 seconds; vendor operations allow approximately four hours. A local timeout or service shutdown does not guarantee that a remote vendor process has stopped. Inspect the VM before retrying. There is deliberately no misleading cancel button or automatic rollback of completed installations.

## Connection remediation

Fixes found while connecting to a domain-joined VM by IP. Commands run in an **elevated** PowerShell on the machine named.

| Symptom in the check log | Cause | Fix |
| --- | --- | --- |
| `0x8009030e` ... "logon session does not exist" / TrustedHosts | This PC's WinRM client does not trust the VM address | On **this PC**: `New-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WSMAN\Client' -Name TrustedHosts -Value '<vm-ip>' -PropertyType String -Force`, then `Restart-Service WinRM -Force`. Do **not** create `HKLM:\SOFTWARE\Policies\Microsoft\Windows\WinRM\Client`: it stopped the WinRM service here (event error 1359). |
| Same error persists | HTTP/NTLM by IP not usable from this PC | The tool automatically retries once over HTTPS (5986) with certificate checks skipped. The retry only happens for this connect-time error, so no remote work is repeated. |
| `Access is denied` over HTTPS with a correct password | VM is domain-joined, so `Administrator` or `.\Administrator` is resolved against the domain | Save the login as `<VM-computer-name>\Administrator` (for example `INBLWYSTO132024\Administrator`) in Saved logins. Names not starting with `.\` are sent unchanged. |
| `An internal error occurred` from `Test-WSMan` | Local WinRM service not running or broken | On **this PC**: `Get-Service WinRM`; `Restart-Service WinRM -Force`. Check the `Microsoft-Windows-WinRM/Operational` log. |
| Check cannot connect at all | VM listener missing or service stopped | On the **VM**: `Restart-Service WinRM; winrm enumerate winrm/config/listener; Test-WSMan localhost`. If the listener list is empty, run `winrm quickconfig -q`. |

Useful VM-side diagnostics: `Get-CimInstance Win32_ComputerSystem | Select Name,PartOfDomain,Domain`; `secedit /export /cfg C:\sec.cfg /areas USER_RIGHTS` then look for `SeDenyNetworkLogonRight`; `(Get-PSSessionConfiguration microsoft.powershell).Permission`; and Security log event 4625 for the exact denial reason.

## Uninstall then install, fix popups, and skipped steps

- **Uninstall first, then install:** on the install form, tick *Uninstall the existing DoseWatch first*. After typing `UNINSTALL` on the review step, the tool runs four steps in order and shows them in a step line: uninstall (Delete mode, MariaDB components, machine variables, the data folder plus `C:\GE_Data` and `C:\GE_Install`), verify removed, install, verify installed. If the uninstall or its verify finds problems, the chain pauses with **Stop here** or **Skip and continue to install**.
- **Skip-and-continue inside the uninstall:** a step that fails for a genuine reason (a component absent in this version such as OpenBao, a missing `.install4j` folder from an earlier partial removal, a locked file) is logged as `[WARN] Skipped: ...` and the remaining cleanup still runs; a summary lists what was skipped. Services that ignore a stop request are ended after 45 seconds (never a shared `svchost`). Folders deeper than MAX_PATH are removed with a long-path fallback. Path-safety checks, the `UNINSTALL` confirmation and data-restore conflicts remain fatal.
- **Where files go on the VM:** the package is downloaded to the staging folder (default `C:\DWInstall`) in a unique `DoseWatch-<id>` subfolder: `dosewatch-installer.zip`, the extracted `package\` folder, the edited `.varfile` (with a `.bak-` copy of the original) and the installer. The job card shows these exact paths with copy buttons as soon as they exist, and they are kept after the install unless staging cleanup is ticked.
- **Package reuse:** each downloaded package folder gets a `package-info.json` (a hash of the source URL and the zip size). At the next install, if a complete package from the same source is already on the VM and the server still reports the same file size (the URL points at `lastSuccessfulBuild`, which can change), the tool skips the download and extraction, restores the original response file from its `.bak-` copy, and keeps that folder through cleanup. Tick *Download the package again* to force a fresh copy. A different source (for example 3.4.3 after 3.4.4) is downloaded normally and the older package is cleaned.
- **Reuse or fresh install is your choice:** when you start an install and a matching package is already on the VM, a dialog asks "Use the existing package" or "Clean fresh install (download again)". If nothing matches, the normal download runs. The same choice is available as the *Download the package again* checkbox.
- **Checkpoint retention:** installer staging folders and generated credentials are retained for resume. Automatic installs no longer delete older package folders. Use explicit staging cleanup only when their packages and passwords are no longer needed.
- **Clean up VM leftovers:** the button next to *Check connections* (on an idle VM) stops leftover installer tasks and processes and deletes old `DoseWatch-<id>` package folders in the staging folder, then shows the result in the job card. It matches processes by executable path only.
- **Automatic install:** runs the vendor installer with `-q -console -overwrite -varfile <response file>` for unattended execution with progress output. Console mode (`-c`) requires user input and can hang at overwrite prompts. MariaDB is installed first from the package MSI, using the edited response file. The tool then prepares and confirms the `serphydose` schema using the vendor's `CREATE DATABASE IF NOT EXISTS` statement; existing data is preserved. Existing installer files can be overwritten; vendor errors fail the job. The runner checks its deadline even when the installer emits no output. Credentials are never printed and the temporary MSI log is deleted.
- **Installation verification:** requires the role's listeners, successful application deployment markers, and successful DoseWatch/DataLink HTTP responses. A running Windows service alone does not pass application readiness. Ports can be supplied in the verification API for custom configurations.
- **Vendor service restart recovery:** during automatic installation, a DoseWatch/DataLink service stuck in Stop Pending gets 120 seconds to stop gracefully. The tool then verifies its dedicated process belongs to the selected installation before ending it, allowing the vendor restart to continue. It never stops an unrelated or shared Windows process. Automatic installation is selected by default; clear it to use the RDP wizard.
- **Fix popups:** when a job fails (or a service hangs) with a known signature, a dialog explains the cause and gives copyable commands for this PC, the VM, or the tool. Covered: TrustedHosts, VM account name on a domain-joined VM, local or VM WinRM problems, a service that will not stop, a package server certificate the VM does not trust, and a package server that requires login.
- **Package certificate:** if the VM does not trust the package server's certificate, prefer importing the company root CA on the VM. For one run only, *Allow untrusted certificate for the package download* (Advanced options, off by default) disables certificate validation for that single download; with no MD5 set the package is then unverified.

## Verify locally

```powershell
python -m pip install httpx
python -m unittest test_app -v
node --check static/app.js
powershell.exe -NoProfile -File scripts/test-uninstall.ps1
```

The API tests mock subprocesses and job dispatch. The PowerShell harness mocks filesystem, service discovery, registry discovery, and process execution; it checks PlanOnly, saved OpenBao paths, quiet arguments, preservation, explicit folder deletion, vendor-failure recovery, and protected-path rejection. These tests do not connect to real VMs or execute uninstallers. Live VM acceptance testing is still required using your package, credentials, and test environment.

## Installer version and manual selection

The header detects the version from the selected package filename (or the saved default URL when blank). ZIP filename detection is a hint: after extraction, the DoseWatch executable filename or DoseWatch product metadata is authoritative. Job status and newly generated secrets documents use that detected executable version, and no fixed 3.4.3 version is written. An unknown executable version clears any package-filename guess.

The verified manual registry currently maps exactly DW 3.4.3 to DOC2954578-8EN Revision 7. Other versions, including prerelease builds, show no matching manual until a version-specific reference is verified and registered. Build-directory numbers are not used as product versions. Uninstall does not infer an installed product version from an unrelated install ZIP selection.

Restart the application after backend changes, then refresh the browser to load the new interface.
## Jenkins release picker

Under Configure → Installation package, the release picker loads active `release/…` branches from the supplied `dosewatch-all` multibranch job. For the chosen branch, it discovers installer ZIPs in the latest successful builds of both `dosewatch-all` and `dosewatch-deliverables`. Branch URLs are copied from Jenkins without reconstructing their percent encoding. One available artifact is selected automatically; multiple artifacts require a choice. The filled ZIP URL is pinned to the numbered build, rather than a moving `lastSuccessfulBuild` alias, and the selected job/build link is displayed. The package-version header updates with that artifact.

Discovery uses the existing Jenkins tool's `.env` username/API token (or the equivalent `JENKINS_USER` / `JENKINS_API_TOKEN` environment variables) and corporate CA bundle. Credentials stay on the local backend. The picker performs read-only GET requests; it does not trigger builds. An inaccessible Jenkins server or missing artifact is reported and manual URL entry remains available. A release selection with no valid artifact cannot silently fall back to the saved default URL. Clear the release selection before using a manual override. Each target VM must independently have network and download access to the selected artifact; discovery does not copy local Jenkins credentials to VMs.

Live discovery verified nine release branches and `release/2026.3.0` → `dosewatch-deliverables` build 94 → `dwinstaller-2026.3.0-SNAPSHOT.zip` on 30 November 2026. Build availability can change.

Test the discovery endpoints with `python -m unittest test_jenkins_releases -v`. Install updated requirements and restart the tool to enable the new backend endpoints.
## Additional VM tools and command runner

Configure now includes **Additional tools** and **Run command**, independent of DoseWatch install/uninstall. Existing optional tool selections within a DoseWatch install remain available.

Additional tools installs the selected Google Chrome, HeidiSQL, and Notepad++ packages using their allowlisted WinGet IDs, in machine scope. WinGet and internet access must already be available for the remote account. The UI explicitly notes that source/package agreements are accepted. Each selected tool has its own progress step; unselected tools are shown as skipped. Installation failures are reported per package, and already-current status uses [Microsoft's documented WinGet return code](https://github.com/microsoft/winget-cli/blob/master/doc/windows/package-manager/winget/returnCodes.md). An overall per-VM timeout is configurable (30–7200 seconds; default 1800).

Run command accepts a PowerShell script or Command Prompt command, an absolute working directory on the VM, a 5–7200-second timeout (default 300), and optional values to redact from output. Review shows the command and all targets before execution. Commands run non-interactively with the entered Windows account's permissions, in a separate process. Output is returned on exit with periodic running messages while waiting. Nonzero exit codes fail the action. At timeout the runner attempts to kill that process tree; detached jobs, services or remote systems changed by the command are not rolled back. Partial output may be unavailable after a timeout.

Command text and redaction values are cleared from the input fields after acceptance, sent over the existing WinRM/stdin channel, and not added to batch history or browser storage. Explicitly redacted values and known credential values are masked in logs. Command output can still contain other confidential information; use appropriate commands and redaction values. No automatic install-state verification or DoseWatch deployment follows a maintenance action. Per-server logs remain exportable as with the other operations.

Local checks cover API validation, allowed packages, redaction, command isolation, and generated-script syntax. Harmless local process checks verified PowerShell output, Command Prompt output, exit code 7, and timeout cleanup. No live VM package installation was executed. Restart the server after updating the source and refresh the browser for the new actions.
## Install / Uninstall / Current status tabs

The primary navigation now exposes Install, Uninstall, and Current status directly. The existing guided server/configure/review/status workflow is retained, along with Additional tools and Run command. Current status lists the most recent 60 VM operations from this server session, including older installation records after automatic state verification becomes the active operation. These are operation results, not a continuous assertion about the VM's installed state.

Each new install reports its downloaded ZIP, extracted package directory, actual DW installer executable, and secrets.json path as structured metadata. By default secrets.json is created beside the extracted DW executable, including nested installer layouts. Explicit secrets-file paths still take precedence. Staging cleanup records whether the file was removed; removed or not-yet-created files cannot be revealed.

The status card offers Reveal secrets.json. Enter a Windows login for that VM (or use a matching saved login). A dedicated, read-only WinRM request reads only the installation job's recorded file, capped at 1 MiB, and returns JSON with no-store response headers. Plaintext file contents are not included in operation history, normal status polling, process-error messages, or exported logs. The UI uses text rendering, hides the file after 60 seconds, and clears displayed contents when changing tabs or hiding the page. A different VM cannot be substituted for the installation job. Credentials entered for this read are cleared from the password field immediately after submission.

Metadata/history are in memory and reset on application restart. Existing installs from before this update are not automatically discovered. New install runs populate these paths as they execute. Live VM file access still requires the correct Windows account, WinRM connectivity, and an existing recorded secrets.json file. Install dependencies if needed, restart the application after source updates, and refresh the browser.
## Persistent VM management and IP history

Open Manage VMs / IP history beside Current status. Each target IP/hostname is registered automatically when an operation is queued; the form also adds a VM and optional label before its first action. Search/filter VMs, select several (maximum 30), and prepare Install, Uninstall, or the Quick VM Setup side panel using those IPs. Install/uninstall selection prepares independent standalone VM targets for review; choose distributed topology and roles when deploying one multi-server system. Windows credentials remain in the existing login forms/defaults.

VM history survives server restarts in `data/history.sqlite3`, excluded from Git. It stores only operation IDs, VM addresses/labels, role, operation/result/progress, timestamps, exit code, version hints and recorded file paths. It does not persist passwords, raw process output, command text, redaction values, package URLs, or secret-file contents. Current-session live logs remain available through the existing status views. VM history lists up to 200 actions per VM; the recent status view lists 60. Earlier operations from before this feature are not reconstructed.

The inventory distinguishes the latest action from the last DoseWatch install/uninstall/verification result so a later Chrome installation does not replace the DoseWatch result. This is last-known operation state, not continuous Windows monitoring. Queued/running summaries left at startup become interrupted: a remote process may still be running, so inspect the VM before retrying. Saved secrets.json paths remain usable after restart via the separate on-demand authenticated file read if the VM file still exists.

The side panel is always visible beside the wizard on wide screens and above it on narrow screens. Chrome, HeidiSQL and Notepad++ can be installed directly by entering VM IPs and credentials there. Its independent progress/output view does not require DoseWatch configuration. Only its batch ID is kept in browser session storage while it runs.
## Default installation steps and navigation

The page heading is DoseWatch VM Manager. VM tool setup in the sidebar opens a dedicated tools view instead of only scrolling to the side panel. The saved VM/IP inventory loads automatically on page load and when opening that view. Empty targets are populated with saved IPs (up to the 30-VM action limit), while existing typed targets remain untouched. Use selected and Use all IPs provide explicit selection. Operation History is also available directly in the sidebar with per-VM and operation filters.

After package extraction, drive replacement is enabled by default. It maps D:/E: path references (including escaped Java-properties drive colons) to C:, leaving comments and password/secret/token/license values alone. Dedicated configuration fields override the package's mapped paths. The matching varfile/executable names and detected product version still apply.

The user-supplied license and requested root@% password are saved only in ignored local defaults.json. The root grant option is now selected by default; it applies the idempotent CREATE USER / ALTER USER / GRANT ALL PRIVILEGES WITH GRANT OPTION / FLUSH PRIVILEGES sequence already used by this tool, only on standalone/database targets. A provided current-root login takes precedence; otherwise the generated secrets.json root entry is used when present. No SQL or VM installation was run while configuring these defaults.

Vendor-generated Serphy/admin passwords are preserved by default, including the existing OpenBao entries in the document. The tool does not copy the example screenshot's account passwords or tokens to other VMs. The root entry is updated to the requested root@% password after the SQL succeeds. If the vendor does not produce the expected secrets.json, the default workflow reports that failure rather than fabricating generated credentials. Current status reveals the VM's actual file on demand. The license remains available on the VM clipboard for the interactive vendor wizard; prompts still require the matching RDP session.

Restart the application for backend changes and refresh the browser for the updated navigation, heading and UI defaults. Verification covers 77 backend tests, 7 side-panel logic tests, actual PowerShell drive-replacement checks, syntax, and UI element references. The browser approval service timed out during live click verification, so no claim of a completed visual browser check is made.
## Post-install VM access and local-setup integrations

Use VM access in the sidebar, Open / connect VM in the top navigation, or RDP / Web / DB on a VM inventory row or operation status card. The host is prefilled for row/card actions; the dialog also loads saved VM IPs.

- RDP first tries the matching saved host in the existing local-setup RDP Host Manager when no Windows override is entered. An explicit Windows login uses this project's existing native RDP launcher. When the manager/saved host is unavailable, local Windows defaults remain available. No new RDP profile is silently created.
- DoseWatch opens `http://VM:8080/DoseWatch` and DataLink opens `http://VM:9080/SerphyLink` by default. The dialog exposes HTTP/HTTPS and both ports so they can match the actual deployment. Opening a URL does not certify that the VM service or firewall is ready. For a distributed system, choose the corresponding core or DataLink VM.
- Save & connect DB reuses the existing `db/db_web.py` service and its connection store. It saves/updates the chosen login, tests the connection using DB Manager, and opens DB Manager with that profile selected through a password-free deep link. Root can use the configured local root password; other accounts need an entered password for a new profile. A matching saved profile can also be reused. This integration does not execute application SQL.
- DevHub is reached only at `127.0.0.1:7272`, and service URLs are restricted to loopback. Only stopped DB/RDP services are launched; running services are reused. Start `hub/start-hub.bat` if DevHub is unavailable. DB Manager continues to use its existing local plaintext connection store; these credentials are not copied into VM operation history.

The DB Manager HTML now accepts `?connection=profile-name` to preselect the matching connection across its tabs. Connection passwords are never added to browser URLs. Requires working local services, VPN/network access to the VM, matching credentials, and open RDP/web/database ports. No real RDP session or VM database connection was launched during this implementation verification.

## Requirements audit

| Requested capability | Implementation | Verification / remaining work |
| --- | --- | --- |
| Single and distributed DW install/uninstall | Implemented, with role settings and dependency ordering | API/script tests pass; actual VM acceptance pending |
| Visible steps, progress, status, and generated secret paths | Implemented, per VM | Structured metadata/reveal tests pass; live VM file access pending |
| Installer-version/manual matching | Implemented; unknown mappings remain explicit | Tested against matching, nonmatching, prerelease and unknown versions |
| Release branch to Jenkins installer ZIP | Implemented using dosewatch-all and matching deliverables job | Live branch/artifact discovery previously verified |
| Default license, drive mapping and requested DB grant | Implemented using ignored local defaults | Drive mapping/script tests pass; no real deployment/SQL performed |
| Chrome, HeidiSQL, Notepad++ side view, saved IPs and command runner | Implemented | UI logic/process smoke checks pass; VM package installation pending |
| VM/IP inventory, multiple selection and sidebar operation history | Implemented with local SQLite persistence | Persistence/filtering and credential-exclusion tests pass |
| Post-install RDP, DoseWatch, DataLink and DB access | Implemented using local-setup RDP/DB tools | Mock integration tests pass; live VM access pending |
| Exact wiki procedure comparison | Outstanding | Signed-in wiki tab exists but browser approval repeatedly timed out; page content has not been read |
| Full visual/browser acceptance | Outstanding | Browser approval timeout prevented a completed current visual check |

Restart the DoseWatch tool to load new backend routes, then refresh. The DB Manager deep-link HTML is read on page load and does not require a service restart. Current validation: 84 backend tests, 7 side-panel logic tests, JavaScript syntax, and UI element references pass.
## Other tool installation and component discovery

The sidebar Other tool installation view has Utilities and Dictionaries / HL7 sections, separate from the DoseWatch Install tab. The three duplicate header summary cards (target count, topology, selected action) have been removed; those controls already exist in the guided setup.

Jenkins discovery located the dictionary installer, Iguana channel scripts, Docker Iguana, Monitoring Agent and RSVP jobs. The component picker lists actual branches and pins successful-build artifact URLs. The live dictionary job for release/2026.3.0 returned build 28 and dwinstaller-dictionaries-2026.3.0-SNAPSHOT.zip. No Mirth job or Windows Iguana engine installer was found among 2,125 visible Jenkins entries scanned, or in that DW deliverables build's additional artifacts. Iguana script bundles and Docker images are labelled distinctly from a Windows engine installer.

Dictionary install/update is a separate single-server/master-core action following supplied manual section 6.11: download, require and verify MD5, extract, locate exactly one DWD_windows-x64 executable, run elevated in the matching RDP session without a varfile, and report results. Packages stay staged for inspection. Dictionary standalone uninstall is not enabled because that procedure has not been verified. Iguana, Mirth, Monitoring Agent and RSVP automatic install/uninstall remain unavailable pending verified compatible engine packages and procedures; discovering a job does not assert support for installing its artifacts as Windows software.

Live-testing audit: running-app health, saved VM inventory, Jenkins release discovery and component artifact discovery were checked with read-only calls. The running server was missing newer integration/history routes at the start of testing and reported an active install on 10.12.132.24; it was not restarted. Browser automation again timed out at approval, so no completed live browser click/visual check is claimed. No install, uninstall, SQL grant, or package installation was triggered during live testing. A disposable VM and explicit approval to remove its data are still required for destructive end-to-end tests. Automated verification currently passes 91 Python tests and 7 side-panel logic tests, plus script syntax/UI-reference checks.
## Restart and sidebar verification

The user-requested restart was performed through DevHub. The app moved from port 8096 to the DevHub-assigned port 59614. Sanitized summaries were preserved first; the existing 10.12.132.24 installation, which was waiting in the RDP vendor-wizard stage, is now recorded as interrupted. It must be inspected on the VM before retrying.

The restarted server passed health, inventory, operations, filtered history, credential-metadata and component API checks. The updated heading and removal of duplicate summary cards were confirmed in its served source. The current inventory returned seven saved VM addresses.

An isolated DOM regression test loads all actual frontend controllers and uses only read-only requests against the running APIs. It clicked Deployments, VM access, Operation History, Other tool installation and Installation guide, checked the resulting view/dialog states, and confirmed that all seven saved addresses populated the VM tool list and target field. It also checked Utilities / Dictionaries-HL7 switching. No installation, launch, SQL or credential-saving request is permitted in this test. This is controller/DOM verification, not a visual browser test: the browser approval service timed out again on both local UI origins.

Run with `DW_UI_TEST_URL` set to the current DevHub service URL and `node --test test_navigation_live.cjs`. Test-only dependency setup: `npm install --prefix .ui-test-deps --ignore-scripts --no-audit --no-fund linkedom@0.18.12`. Use the corporate CA through NODE_EXTRA_CA_CERTS when required; certificate verification remains enabled. The test dependencies are ignored by Git.
## Latest live test run: 30 November 2026

The current DevHub-managed server was found at port 8096. Seventeen actual API checks passed: health, VM inventory, current operations, filtered history, component catalog, credential metadata, validation rejection of invalid install/uninstall/tool/command/dictionary requests, temporary saved-login create/list/delete (cleaned up), live Jenkins release discovery, pinned DW artifact discovery, dictionary artifact discovery, and version/manual mapping. No install/uninstall process or SQL grant was started by these checks.

The local DB Manager was successfully started/reused through DevHub. It contained an existing profile matching 10.12.132.24. Its connection test failed because the database was unreachable; no credentials/profile were changed and no application SQL was run. The saved RDP Host Manager entry for that VM passed its live ping test. TCP connections to 3389, 5985 and 5986 succeeded. TCP connections to 3306, 8080 and 9080 failed, and the DoseWatch/DataLink HTTP endpoints did not respond. The application currently reports a running install on this VM, so it was not restarted or subjected to overlapping deployment work.

Full end-to-end acceptance is NOT complete. Actual DW install/uninstall, dictionary update, additional-tool installation, and modifying-command execution still require a specifically designated disposable VM and permission to remove its data. RDP desktop launch and vendor wizard interaction were not exercised. Visual browser testing remains blocked by the browser approval-service timeouts. Unverified Iguana/Mirth/agent procedures remain outside supported automatic execution. Passing API/DOM tests must not be represented as successful live VM deployments.
Final automated rerun on 30 November 2026: 98 Python tests and 8 frontend/DOM tests passed. These exercise application logic and read-only live navigation/API integration; they do not complete the pending VM deployment acceptance tests. Detailed local results are in tmp/python-test-results.log, tmp/ui-test-results.log and tmp/live-api-results.json.

The mocked PowerShell uninstall harness also passes after updating its fixture to include the vendor .install4j directory and testing the current warn-and-continue behavior. It verifies PlanOnly, explicit deletion, retention on vendor failure, partial-install cleanup, protected paths and vendor arguments without touching real services or files.

## Before and after installation (DW 3.4.3, Revision 7)

The deployment tabs now separate **Before installation**, **Install**, **Uninstall**, **After installation**, and **Current status**. VM access, VM management/history, additional utilities and component packages remain in the sidebar. Chrome, HeidiSQL and Notepad++ are independent actions under **Other tool installation** and are no longer selected by default during DW installation.

Before installation provides role-based readiness checks and vendor Checks Engine execution. Readiness inspects supported Windows Server builds, x64/GUI, CPU/RAM (including Noise Score sizing), locales, .NET, activation, addressing, time source, link speed, reboot state, storage and local port ownership. A DHCP reservation, site-specific sizing, firewall policy and endpoint-protection arrangements require operator review. Multi-server reports also compare time zones.

Checks Engine accepts an existing extracted VM directory or an HTTPS ZIP with a required matching MD5. The source package launcher was inspected: it forks an elevated interactive PowerShell and can show WinForms prompts. This integration runs its verified main/prechecks-main.ps1 entry point in the same account's active RDP session, tracks completion with a timeout, imports fresh PreCheck.xml and bounded HTML reports, and keeps HTML scripts, links and external resources disabled. Unsupported package layouts fail explicitly. Review individual results; process exit zero alone is not acceptance.

After installation provides:

- **Role and network audit:** inspect installed XML, slave flags, unique JMS IDs/names, ESB/database/optional GE Media communication, and application HTTP responses. Review proposed values before applying. A digest binds application to the inspected file and desired values; stale previews are rejected. Backups are saved beside edited files and only the corresponding running service is restarted. Conflicting proposed JMS identities across the inspected deployment prevent applying the plan. HTTPS probes use the supplied VM hostname, so use the name matching the server certificate.
- **Diagnostics:** preserve bounded log snapshots under a unique staging/Diagnostics directory restricted to administrators and SYSTEM. DW installation also snapshots vendor/application logs periodically while the wizard is running and on exit. Known entered credentials and labelled secret fields are redacted, but inspect exports before sharing because arbitrary application output can contain other confidential site information. Files, reports and preview data are session-only in the tool; export report ZIPs before restarting it. Raw/full logs remain on the VM. Documentation checks identify Service Manual/SOUP files by filename and flag unidentified documents for review.
- **Database capacity:** inspect my.ini and, where mysql.exe is available, query the running max_connections. Suggestions use the manual's topology formula and distributed-system guidance. Preview and type APPLY to save a backed-up mysqld-section edit. A later coordinated database restart is required; this action does not restart it immediately.
- **Manual Entry:** on a standalone/Core VM, type START to start its installed service and optionally set Automatic (Delayed Start). The report supplies an Open Manual Entry button using the configured port.
- **Reboot/readiness:** type REBOOT to restart exactly the selected deployment. The database goes first. A changed LastBootUpTime, running database service, listener and successful read-only SELECT 1 must be confirmed before later Core/DataLink reboots proceed. Supply mysql.exe and database login details in advanced settings where discovery/defaults are unsuitable. Web responses must then become successful. Failure blocks later servers. Independent standalone VMs do not share a database dependency.
- **Saved site checklist:** progress is stored by VM and version in data/manual.sqlite3. Expand items for instructions, manual page links and the appropriate Core/DataLink application link. License activation, listener/STOW choices, structures, clinical options, identity/TLS, email and site acceptance require the actual site information and operator completion; the tool does not invent clinical defaults or auto-certify a deployment.

All new workflows explicitly select the verified 3.4.3/Revision 7 reference; other product versions are rejected. This does not establish compatibility for an unverified installer version. Iguana engine, Mirth, Monitoring Agent and RSVP automatic installation/removal remain unavailable where compatible packages or their separate procedures are unverified; their existing component discovery entries explain the missing requirements.

New API endpoints: GET /api/manual/catalog, GET /api/manual/reference, POST /api/manual/run, GET/POST /api/manual/checklist, and GET /api/manual/jobs/{id}/report.zip. Reports have no-store download responses. Mutating actions share the existing per-VM write lock; read-only readiness and previews can inspect a VM without terminating an existing installation.

Testing uses isolated data/default files through DW_DATA_DIR and DW_DEFAULTS_FILE. It must not recover or mark the real history interrupted. Run the Python suite, test_manual_ui.cjs / test_quick_tools.cjs / test_navigation_live.cjs, and scripts/test-manual-workflows.ps1 plus scripts/test-uninstall.ps1. The PowerShell fixture harness changes only randomly named workspace fixture files; services, remoting, scheduled tasks and HTTP responses are mocked. Actual VM changes, installer dialogs and reboots still require a designated test VM/group. Visual browser verification remains pending because automatic browser approval review timed out.

Validation update (30 November 2026): 121 backend tests, 17 frontend/controller/DOM checks, 18 live API checks against the isolated server, and both mocked PowerShell fixture suites passed. JavaScript and generated/static PowerShell syntax checks passed. Live API checks verified manual reference serving, saved checklist round trips, temporary-login cleanup and rejection of all tested VM-changing actions in the isolated preview.

Live read-only readiness was attempted on 10.12.132.24. Testing identified and fixed two local runner problems: inherited PowerShell Core module paths and stdin setup errors continuing after failure. The runner now uses native Windows PowerShell module paths and stops immediately on setup errors. The latest live attempt progressed past module loading but failed during WinRM authentication with "A specified logon session does not exist"; no VM readiness report or successful VM acceptance is claimed.

The managed app was still running an installation on 10.12.132.24, so it was deliberately not restarted to load the update. The updated UI is available at the separate loopback preview on port 63014, with DW_PREVIEW_READONLY=1 and its own data/default store. The managed app needs reloading after its active operation ends. A designated disposable VM/group and working Windows login are still needed for live installation/uninstallation, configuration-apply, utility/Checks Engine/dictionary execution and reboot acceptance. Browser visual verification is also pending because automatic approval review timed out.

Final managed delivery: after the managed app became idle, it was reloaded through DevHub with the tested update at http://127.0.0.1:57117. All nine saved VM addresses were preserved. The 17 frontend/DOM checks also passed against this managed instance. The earlier pending-reload limitation is resolved; the separate preview is no longer needed for delivery.

A final read-only readiness request was attempted through the managed instance on 10.12.132.24. It attempted WinRM and the configured HTTPS fallback, but authentication/connection did not complete successfully and no VM readiness report was produced. No VM-changing test was run. Working access to a designated disposable VM/group remains necessary to complete deployment/reboot/uninstall acceptance.

Package-choice update: starting an install checks all selected VMs with a dedicated read-only package-inspection action and offers **Use existing package**, **Download fresh package**, or **Cancel** where a matching cache is found. Typed and per-VM Windows logins are honored. Escape/closing the dialog cancels; double clicks cannot launch a second lookup/install. A failed lookup requires an explicit fresh-download choice or cancellation. Changing targets/source during inspection requires a new review. A fresh-download choice is cleared after the server accepts that install, so the next retry can offer reuse again. This choice concerns package files; it does not implicitly uninstall existing DW data.

Cached ZIPs must still exist at their recorded size; a supplied MD5 is checked again before reuse, and junction candidates are excluded. The package-list parser reads ZIP bytes from the third record field and keeps the fourth field as the timestamp. Invalid/nonpositive sizes and invalid cache-folder names are rejected.

The additional-utilities path now also supports official standalone x64 installers when WinGet is absent (relevant to Server 2022). URLs and SHA256 values are resolved from Microsoft's official WinGet manifests, with vendor-origin restrictions and no Jenkins credentials in those requests. Chrome MSI, HeidiSQL Inno and Notepad++ NSIS installers use fixed silent switches. Download integrity/signature failures prevent execution. This fallback has manifest and mocked PowerShell execution tests; live utility installation is still pending while other user-requested VM operations continue. References: https://github.com/microsoft/winget-cli and https://github.com/microsoft/winget-pkgs.

Latest verification: 140 backend tests, 26 frontend/DOM checks, all three PowerShell fixture suites, and generated/static PowerShell syntax checks pass. The eight package-choice UI cases cover reuse, fresh download, Escape/cancel, multiple VMs, duplicate clicks, failed lookup, changed targets and one-shot fresh-download behavior. A safe cache-inspection attempt from the isolated preview failed at WinRM logon-session authentication, so live cache reuse is not claimed as passed. The user authorized full tests on 10.12.132.24, but then explicitly chose to keep other VM actions running; those actions were not stopped or restarted for this change. Full write/reboot acceptance remains pending an uninterrupted test window. The live readiness report obtained with the VM-qualified Administrator login also identified 16 GB RAM against the 20 GB single-server requirement and user locale en-IN (system locale en-US).

## WinRAR and live utility-sidebar validation

WinRAR is an optional checkbox under Other tool installation → Utilities. Its allowlisted ID is RARLab.WinRAR; its own progress step, single-package selection and four-package requests are supported. When WinGet is absent, the resolver pins the latest stable x64 machine installer and SHA256 from the Microsoft manifest, restricts the download to the official www.rarlab.com/rar origin, and requires the verified silent switch -s1. See the [Microsoft package manifest](https://github.com/microsoft/winget-pkgs/tree/master/manifests/r/RARLab/WinRAR). Installer artifacts are retained under C:\ProgramData\DoseWatchVmTools\Installers on the VM.

The user explicitly approved live administrator testing, DW data removal/reboots on 10.12.132.24, and then stopping the active DW download to prioritize utilities. The sidebar controller was exercised against actual APIs with that single target and its saved VM-qualified Administrator account. This was an isolated DOM/controller test, not a visual browser test. Saved IP population, install submission, progress rendering, failure reporting and the sidebar command mode were exercised end to end.

Verified from the target's installed-program registry: Google Chrome 158.0.8127.89 and WinRAR 7.23.0. Both vendor installers returned exit code 0 after SHA256/signature verification. HeidiSQL 12.22.0.7382 and Notepad++ 8.9.8 were already present; updating them initially failed HTTPS certificate validation. The user approved adding only GE HealthCare Root CA 1 and Root CA 2 to the Administrator account's CurrentUser trust store. Root CA 2 was already visible. Windows rejected direct imports through WinRM; the remaining Root CA 1 import requires confirmation in the Administrator desktop session. No machine-wide trust change or TLS-validation bypass was used for these utility downloads.

Testing also found and fixed long-command failures: scripts within the supported input limit could exceed Windows' command-line length after repeated base64 encoding. The maintenance runner now writes a private temporary script, executes it by filename and removes it afterward. scripts/test-maintenance.ps1 verifies long commands, nonzero exit handling and cleanup using bounded real child processes; host ACL mutation is mocked in the fixture. Actual VM command execution also passed.

Live artifacts are in ignored tmp/sidebar-*-live*.json files. The latest full backend rerun passed 142 tests. UI/controller and source syntax checks are recorded under tmp/extra-tools-final-*.log. Browser verification remains unverified because browser automation approval/navigation was blocked; the stopped-port tab must be replaced with the current URL from DevHub.


## Operation controls

The deployment toolbar exposes **Refresh current state** and **Terminate operation** on every deployment page, including Servers. Each installation step has a resume action; completed steps offer **Resume after this step**. Resume opens a target/step/settings review and uses fresh credentials or an existing saved Windows login. Credentials, licenses and custom response-file overrides are excluded from saved checkpoints.

- Termination cancels queued work before VM execution, or verifies and stops the exact tracked VM process tree. Scheduled installer tasks are matched against the operation record. Completed changes are not rolled back; a Windows Installer transaction may need time to settle. Unconfirmed termination keeps the VM locked.
- Refresh reconciles server history after restart, checks the tracked VM process and reads current DW/database service states and default listeners. A recovered running process blocks a new conflicting write. Older DW installer processes can be identified by a unique original executable and a pinned creation time; ambiguous or unrelated processes are never stopped.
- Resume supports connection, VM preparation, download, extraction, configuration, vendor installation, database configuration, password details and cleanup. Prerequisites are rechecked. Extraction checkpoints retain the downloaded ZIP, preserve previous extracted files and restore generated secrets when re-extracting. Database/password/cleanup retries bypass downloads and vendor installation and require the completed vendor installation plus the existing secrets file. The vendor installer itself remains one step; internal vendor actions cannot be individually skipped.
- Distributed resume reviews the complete server group and uses the existing dependency ordering. A changed or unknown package source must be entered explicitly. Cleanup is never enabled by the resume control on the user's behalf.

Live control verification on 10.12.132.24 (2 December 2026): the stalled DW 3.4.3 installer was stopped and its native process was confirmed absent. A separate harmless timed PowerShell command was launched through DW Manager, observed running through Refresh, terminated through the control API, and observed cancelled with no tracked process running. The VM's database remained running on 3306; GE_DoseWatch was stopped. This is validation of operation controls, not a successful DW deployment or application acceptance test.


### Existing installation upgrade

Upgrade configuration is now a three-step flow: inspect the existing VMs, choose the newer package, and record the current backup/snapshot before review. Review lists each VM's source and target version. Changing targets, roles, installation root or login invalidates the inspection. Switching back to Install restores its previous options. Upgrade honors the reuse/fresh-download choice and keeps the vendor wizard, existing data and configuration.

### Saved defaults and explicit overrides

Blank inputs inherit saved values, then built-in defaults. Explicit values, unchecked options and empty selections take precedence. Settings load before actions capture their request. Passwords and license values remain on the server; the UI only indicates when a saved value is available. A saved database password applies only to its matching database account, and its checkbox can disable that fallback.

The ignored local `defaults.json` supports workflow sections: `install`, `uninstall`, `manual`, `database`, `verify`, `tools`, `command`, and `ui`. Existing top-level installation defaults and saved Windows logins still work. For example, merge these preferences into the existing file without replacing its saved credentials:

```json
{
  "install": {"unattended": true, "force_download": false, "mysql_port": 3306},
  "database": {"user": "root", "port": 3306, "database": "serphydose", "use_default_password": true},
  "manual": {"use_saved_db_password": true, "profile": "lab"},
  "ui": {"prerequisites": false, "manual_checklist_open": false, "post_checks_open": false}
}
```

Site checklist completion remains saved per VM/version; unsaved items start Pending. The prerequisite review preference can be configured, but action confirmations, preview approvals, current backup references and reboot/removal confirmations must still describe the current action. A default does not mark clinical/site work complete.

### Upgrade execution

In Install, select **Upgrade existing DoseWatch**. Choose the newer Jenkins artifact (or supply its URL and MD5), enter its DW product version and a database/configuration backup or VM snapshot reference, then check the installed versions. Product versions are read from the vendor metadata; application release numbers such as 2026.2.0 are shown separately. Each VM is inspected again before staging; same-version targets, downgrades and a changed reviewed source version are blocked. The extracted installer must match the target product version.

Upgrade uses the vendor's interactive wizard in the selected Windows user's RDP session. Verify that the vendor summary says upgrade. The tool retains the existing installation, skips the fresh-install database bootstrap and drive/data/identity rewrites, does not reset the root grant, and retains staging. Only the existing install drive and server-role selection are set in the new package response file. The vendor owns configuration loading, migration and upgrade-path eligibility checks. Complete distributed systems retain dependency ordering and stop later servers after a failure. Installation manual DOC2954578 Rev. 7 references the separate upgrade procedure DOC2954582, which was not present in the supplied deliverables; this tool does not establish that every source/target combination is supported.

Live verification on 10.12.132.24: duplicate DW Java processes were removed using pinned process identities, DW service restarted, supplied Core license activated through the tool's command runner, and DW/DataLink pages and sampled script assets returned HTTP 200 from the controller. A retry from the credential step completed successfully without rerunning the installer or database grant. DW 3.4.3 and earlier do not require a generated secrets.json. Live upgrade inspection reported product 3.4.3 and application release 2026.2.0. No newer version was deployed: a newer target artifact has not been selected.

### Application login helper

Connect to VM has separate DW and DataLink logins. For DW 3.4.3 and earlier, enter the current application credentials; passwords cannot be recovered from a nonexistent export. For newer installations, choose the recorded installation and explicitly load its export. Entries are masked; accounts must be explicitly chosen for DW, DataLink or DB. Reading an export is authenticated, uncached and does not add its contents to history. App credentials never populate Windows/RDP credentials. Values clear when the VM/source changes, the view is left, or 60 seconds pass.

Chrome autofill requires the unpacked extension in `chrome-login-helper`. Its setup instructions appear in Connect to VM. The helper asks for access to each selected VM, keeps credentials in memory, validates application paths and origin before injection, and fills a single login form without submitting it. It does not fill password-reset forms or place credentials in URLs/storage. The helper has been exercised in DOM/controller tests; actual extension installation and a real browser login have not been tested. Without the helper, normal links remain available by disabling Fill login.

Validation for these changes: 175 Python contract/unit tests, 26 UI/controller tests (including the live read-only sidebar check), and the PowerShell upgrade-preflight fixtures passed. Browser extension enabling/autofill remains unverified in a real Chrome session.

Readiness remediation: duplicate verified DW JVMs now trigger one targeted recovery during install readiness checks. Stop-hang watchdog also cleans verified service Java instances before ending its wrapper. Manual recovery waits for deployment and HTTP readiness, with a 900-second operation limit. Recovery path normalization regression covered; live recovery on 10.12.132.24 returned DW and DataLink HTTP 200.
