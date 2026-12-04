; Custom uninstall steps for WinColima, layered onto the electron-builder NSIS
; uninstaller via the "nsis.include" option. .
;
; Application removal keeps runtime data by default. A separate explicit
; confirmation allows complete deletion. Silent uninstall and upgrades keep data.
;
; Upgrades invoke the previous uninstaller with --updated; the guard below
; preserves runtime data during that process.
;
!include "WordFunc.nsh"

; Older releases ran destructive cleanup even when called with --updated.
; Replace only a recognized legacy WinColima uninstaller with this release's
; safe uninstaller before electron-builder invokes it. No runtime data moves.
!macro prepareLegacyUpgrade ROOT_KEY SUFFIX
  ReadRegStr $R0 ${ROOT_KEY} "${UNINSTALL_REGISTRY_KEY}" DisplayVersion
  StrCmp $R0 "" legacy_done_${SUFFIX}
  ${VersionCompare} $R0 "0.1.7" $R1
  StrCmp $R1 "2" 0 legacy_done_${SUFFIX}
  ReadRegStr $R0 ${ROOT_KEY} "${UNINSTALL_REGISTRY_KEY}" UninstallString
  StrCpy $R1 $R0 1
  StrCmp $R1 '"' 0 legacy_abort_${SUFFIX}
  StrCpy $R0 $R0 "" 1
  StrCpy $R2 ""
  StrCpy $R4 0
  legacy_parse_${SUFFIX}:
    StrCpy $R1 $R0 1 $R4
    StrCmp $R1 "" legacy_abort_${SUFFIX}
    StrCmp $R1 '"' legacy_path_${SUFFIX}
    StrCpy $R2 "$R2$R1"
    IntOp $R4 $R4 + 1
    Goto legacy_parse_${SUFFIX}
  legacy_path_${SUFFIX}:
    ${GetFileName} "$R2" $R1
    StrCmp $R1 "Uninstall WinColima.exe" legacy_check_${SUFFIX}
    StrCmp $R1 "Uninstall WinDock.exe" 0 legacy_abort_${SUFFIX}
  legacy_check_${SUFFIX}:
    ${GetParent} "$R2" $R3
    IfFileExists "$R3\resources\bin\wincolima.exe" 0 legacy_abort_${SUFFIX}
    ClearErrors
    CopyFiles /SILENT "$R2" "$R2.pre-0.1.7"
    IfErrors legacy_abort_${SUFFIX}
    CopyFiles /SILENT "$PLUGINSDIR\wincolima-safe-uninstaller.exe" "$R2"
    IfErrors legacy_abort_${SUFFIX}
    Goto legacy_done_${SUFFIX}
  legacy_abort_${SUFFIX}:
    MessageBox MB_ICONSTOP|MB_OK "WinColima could not prepare the older installation for a safe upgrade. Setup stopped before running its legacy cleanup. Close WinColima and retry with administrator access."
    Abort
  legacy_done_${SUFFIX}:
!macroend

!macro customInit
  InitPluginsDir
  File "/oname=$PLUGINSDIR\wincolima-safe-uninstaller.exe" "${UNINSTALLER_OUT_FILE}"
  !insertmacro prepareLegacyUpgrade HKEY_LOCAL_MACHINE machine
  !insertmacro prepareLegacyUpgrade HKEY_CURRENT_USER user
!macroend

; Let the normal user's first dashboard session provision WSL. This keeps
; installation quick and shows startup progress in the correct Windows profile.
!macro customInstall
  IfFileExists "$INSTDIR\resources\bin\wincolima.exe" cli_present
    MessageBox MB_ICONSTOP|MB_OK "The WinColima runtime tool is missing. Please rebuild or download the complete installer."
    Abort
  cli_present:
  IfFileExists "$INSTDIR\resources\bootstrap\packaged-bootstrap.ps1" bootstrap_present
    MessageBox MB_ICONSTOP|MB_OK "The WinColima setup helper is missing. Please rebuild or download the complete installer."
    Abort
  bootstrap_present:
  DetailPrint "WinColima is installed. Open it to check prerequisites and start your runtime."
!macroend

!macro customUnInstall
  ${If} ${isUpdated}
    Goto keep_wincolima_data
  ${EndIf}
  IfSilent keep_wincolima_data
  MessageBox MB_YESNO|MB_ICONEXCLAMATION|MB_DEFBUTTON2 "Also permanently delete WinColima's containers, images, volumes, WSL runtime, and saved preferences?$\r$\n$\r$\nChoose No to keep your data for a later installation. Choose Yes only for complete removal." IDNO keep_wincolima_data
  IfFileExists "$INSTDIR\resources\bin\wincolima.exe" 0 skip_wincolima_delete
    DetailPrint "Removing the managed WinColima WSL distribution..."
    nsExec::ExecToLog '"$INSTDIR\resources\bin\wincolima.exe" delete --force'
    Pop $0
  skip_wincolima_delete:

  DetailPrint "Removing the WinColima Docker context..."
  nsExec::ExecToLog 'docker.exe context rm --force wincolima'
  Pop $0

  DetailPrint "Removing WinColima's saved data..."
  RMDir /r "$LOCALAPPDATA\WinColima"
  keep_wincolima_data:
!macroend
