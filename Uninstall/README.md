# DoseWatch Uninstall

Double-click `Uninstall-DoseWatch.bat` on the Windows machine or Windows VM that
hosts DoseWatch. It requests Administrator access, runs the registered
DoseWatch uninstaller(s), then removes leftover DoseWatch Windows services.

If it recognizes a DoseWatch install directory, it shows the exact path and
asks separately before deleting it. Deleting that folder also deletes local
data kept inside it. The tool targets the DoseWatch application and its
installation folder; it does not delete the VM, Windows, hypervisor, shared
database services, or DataLink.

The target machine must be Windows with Windows PowerShell 5.1. The helper may
not find installations with renamed services or nonstandard layouts that do
not have `servers\DWWildFly` under the install root; review any remaining
product files manually in that case.
