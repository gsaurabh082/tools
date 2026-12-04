# DevHub Windows installer

Build with `powershell -ExecutionPolicy Bypass -File packaging/build.ps1` from the workspace root, using Windows x64 Python 3.12, Node.js and the Windows .NET Framework 4.x compiler. Internet access is required only while resolving build dependencies.

The deliverable is `packaging/dist/DevHub-Setup.exe`. Double-click it and press **Install**. The default location is `%LOCALAPPDATA%\Programs\DevHub`; Browse accepts any empty writable folder, including paths with spaces. Installation needs no Python, Node.js, npm, administrator privileges or dependency downloads on the destination. Desktop and Start Menu shortcuts open `DevHub.exe`.

The payload includes **every file in the workspace**, including hidden files, `.git`, environments, existing node_modules, binaries, databases, logs, credentials and local configuration. Only generated packaging folders (`packaging/build`, `packaging/dist`) are omitted to avoid recursive inclusion. Keep the installer private. No settings are sanitized or reset. Files must remain unchanged while being read into the archive; an unreadable or changing file fails the build.

Additional relocatable Python, Node.js, Java, Git and dcm4che runtimes are bundled. Python dependencies remain isolated per project. Installed launches prefer these runtimes over the source machine's virtual environments. Source virtual environments are still included exactly as requested, even though their original absolute paths are not portable. The manifest inside the installation records each file's size and SHA-256. A SHA-256 and a compact build report accompany the EXE.

Byte-identical files are compressed once, then recreated at **every original path** during installation. This lossless deduplication keeps the single executable below Windows' executable size limit without excluding any project, data or dependency. The installed copies remain ordinary independent files. `devhub-payload-aliases.json` records this storage mapping.

Windows features (WSL2, Hyper-V, virtualization), VPN/network access, service accounts, source repository locations, Claude authentication and independently installed IDEs/viewers remain specific to the destination computer. Their setup scripts and available workspace binaries are included; merely installing DevHub does not enable Windows features or install unrelated system applications. Existing configuration can contain source-machine paths that need updating on another PC.

For validation without shortcuts or launching tools: `DevHub-Setup.exe --extract "C:\empty\test folder"`. This must target an empty folder. To upgrade, install into a new empty folder; existing installations and saved data are never overwritten. The installed directory is self-contained and can be moved while all its processes are stopped. Remove its folder and DevHub shortcuts to uninstall; separately stored user profiles/data are retained.

The installer is unsigned. Windows may show its publisher as unknown. This is a Windows x64 package, not a macOS or Linux executable.
