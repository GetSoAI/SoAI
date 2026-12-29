Unicode true
XPStyle on
ManifestSupportedOS all
ManifestLongPathAware true
RequestExecutionLevel admin
SetCompressor lzma
SetCompressorDictSize 64

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "nsDialogs.nsh"
!include "WinVer.nsh"
!include "x64.nsh"
!include "WinMessages.nsh"
!include "FileFunc.nsh"

!define SOAI_NATIVE_POWERSHELL "$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe"

!ifndef PBM_SETPOS
  !define PBM_SETPOS 0x0402
!endif
!ifndef PBM_SETRANGE32
  !define PBM_SETRANGE32 0x0406
!endif
!define /ifndef PBS_MARQUEE 0x08

!ifndef PRODUCT_VERSION
  !error "PRODUCT_VERSION must be defined"
!endif
!ifndef PRODUCT_VERSION_QUAD
  !error "PRODUCT_VERSION_QUAD must be defined"
!endif
!ifndef PAYLOAD_DIR
  !error "PAYLOAD_DIR must be defined"
!endif
!ifndef PAYLOAD_MAX_RELATIVE_LENGTH
  !error "PAYLOAD_MAX_RELATIVE_LENGTH must be defined"
!endif
!ifndef OUTPUT_FILE
  !define OUTPUT_FILE "SoAI-Windows-x64-Setup.exe"
!endif
!ifndef ESTIMATED_SIZE_KB
  !define ESTIMATED_SIZE_KB "0"
!endif
!ifndef RUNTIME_FOOTPRINT_RESERVE_KB
  !define RUNTIME_FOOTPRINT_RESERVE_KB "0"
!endif
!ifndef PYTHON_VERSION
  !error "PYTHON_VERSION must be defined"
!endif
!ifndef PYTHON_URL
  !error "PYTHON_URL must be defined"
!endif
!ifndef PYTHON_SHA256
  !error "PYTHON_SHA256 must be defined"
!endif
!ifndef WEBVIEW2_BOOTSTRAPPER_URL
  !define WEBVIEW2_BOOTSTRAPPER_URL "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
!endif
!ifndef LICENSE_FILE
  !define LICENSE_FILE "${PAYLOAD_DIR}\LICENSE.md"
!endif

!define PRODUCT_NAME "SoAI"
!define PRODUCT_PUBLISHER "SoAI"
!define PRODUCT_REGKEY "Software\SoAI"
!define PRODUCT_UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\SoAI"

Name "${PRODUCT_NAME}"
OutFile "${OUTPUT_FILE}"
InstallDir "$PROGRAMFILES64\SoAI"
InstallDirRegKey HKLM "${PRODUCT_REGKEY}" "InstallDir"

VIProductVersion "${PRODUCT_VERSION_QUAD}"
VIAddVersionKey /LANG=1033 "ProductName" "${PRODUCT_NAME}"
VIAddVersionKey /LANG=1033 "CompanyName" "${PRODUCT_PUBLISHER}"
VIAddVersionKey /LANG=1033 "FileDescription" "SoAI Windows Installer"
VIAddVersionKey /LANG=1033 "FileVersion" "${PRODUCT_VERSION}"
VIAddVersionKey /LANG=1033 "ProductVersion" "${PRODUCT_VERSION}"
VIAddVersionKey /LANG=1033 "Comments" "SoAI installer supports /PrepareUpdate extraction without installation."
VIAddVersionKey /LANG=1033 "LegalCopyright" "SoAI"

Var RuntimeStatusPath
Var RuntimeExitPath
Var RuntimeErrorPath
Var RuntimeWrapperPath
Var RuntimeDiagnosticPath
Var LastRuntimeStatusMessage
Var RuntimeCurrentProgress
Var UninstallRemoveData
Var UninstallRemoveDataCheckbox
Var RuntimePageDialog
Var RuntimePageStatusLabel
Var RuntimePageProgress
Var RuntimePageDetailLabel
Var UpgradePrepared
Var InstallerMutexHandle
Var InstallMutationStarted
Var UpdateStageRoot
Var InstallerCandidateStage
Var InstallerRemoveDataArgument
Var InstallerSourceArgument
Var InstallerChildCommandLine
Var InstallerChildResultRoot
Var InstallerFilesystemRoot
Var InstallerRefreshResultRoot
Var InstallerIsRefreshWorker
Var InstallerPreflightRoot
Var InstallerTargetClassification
Var InstallerTransactionHandle
Var InstallerLockDirectory
Var InstallerLockToken
Var InstallerAncestorHandles
Var InstallerCreateDirectories
Var InstallerLockHandle
Var InstallerPayloadAncestorBoundary
Var InstallerPayloadExtractionStarted
Var InstallFailed
Var InstallCanceled
Var InstallFailureMessage
Var InstallFailureSummary
Var InstallRecoveryCompleted
Var InstallMutationReverted
Var InstallerFailureDataArgument
Var InstallStartTicks
Var InstallerCreatedRoot
Var InstallerDiagnosticsRetained
Var InstallerPayloadEntry
Var UpgradeFilesRestored
Var FinishPageTitle
Var FinishPageText
Var InstFilesHeaderText
Var InstFilesHeaderSubtext
Var RuntimePrepPhase
Var RuntimePrepStartSeconds
Var RuntimePrepTimedOut
Var RuntimeAbortPrompt
Var RuntimeElapsedText
Var LastRuntimeStatusDetail
Var RuntimeTaskState
Var RuntimeTaskExitCode
Var RuntimeTaskStopSeconds
Var RuntimeProcessHandle
Var RuntimeJobHandle
Var RuntimePageElapsedLabel
Var RuntimePageInfoLabel
Var IntegrationStage
Var IntegrationServiceCreated
Var RuntimeExistingInstallationArgument
Var IntegrationRegularFontExisted
Var IntegrationItalicFontExisted
Var IntegrationPriorRegularFont
Var IntegrationPriorItalicFont
Var RegistrationProductKeyExisted
Var RegistrationUninstallKeyExisted
Var RegistrationPriorInstallDir
Var RegistrationPriorVersion
Var RegistrationPriorDisplayName
Var RegistrationPriorDisplayVersion
Var RegistrationPriorPublisher
Var RegistrationPriorInstallLocation
Var RegistrationPriorDisplayIcon
Var RegistrationPriorUninstallString
Var RegistrationPriorQuietUninstallString
Var RegistrationPriorRecoveryDirectory
Var RegistrationPriorEstimatedSize
Var RegistrationPriorNoModify
Var RegistrationPriorNoRepair
Var UninstallSupportRoot

!define MUI_CUSTOMFUNCTION_ABORT AbortSoAIInstall
!define MUI_ICON "assets\soai-installer.ico"
!define MUI_UNICON "assets\soai-installer.ico"
!define MUI_HEADERIMAGE
!define MUI_HEADERIMAGE_BITMAP "assets\header.bmp"
!define MUI_WELCOMEFINISHPAGE_BITMAP "assets\welcome.bmp"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP "assets\welcome.bmp"
!define MUI_WELCOMEPAGE_TEXT "Setup will guide you through the installation of SoAI.$\r$\n$\r$\nAn internet connection is required. Installation can take several minutes while Setup downloads and prepares the components SoAI needs.$\r$\n$\r$\nClick Next to continue."

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "${LICENSE_FILE}"
!insertmacro MUI_PAGE_DIRECTORY
!define MUI_INSTFILESPAGE_FINISHHEADER_TEXT "$InstFilesHeaderText"
!define MUI_INSTFILESPAGE_FINISHHEADER_SUBTEXT "$InstFilesHeaderSubtext"
!define MUI_INSTFILESPAGE_ABORTHEADER_TEXT "SoAI Setup Failed"
!define MUI_INSTFILESPAGE_ABORTHEADER_SUBTEXT "Setup could not finish copying SoAI. Click Cancel to undo its changes and close Setup."
!insertmacro MUI_PAGE_INSTFILES
Page custom RuntimePrepPageCreate RuntimePrepPageLeave
!define MUI_FINISHPAGE_TITLE "$FinishPageTitle"
!define MUI_FINISHPAGE_TEXT "$FinishPageText"
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Start SoAI"
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchSoAIFromFinish
!define MUI_PAGE_CUSTOMFUNCTION_SHOW FinishPageShow
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
UninstPage custom un.UninstallOptionsPageCreate un.UninstallOptionsPageLeave
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"

!include "includes\InstallAdmission.nsh"
!include "includes\InstallLifecycle.nsh"
!include "includes\RuntimePreparation.nsh"
!include "includes\WindowsIntegration.nsh"

Section "SoAI" SEC_SOAI
  SetShellVarContext all
  SetRegView 64
  AddSize ${RUNTIME_FOOTPRINT_RESERVE_KB}

  ${If} $UpdateStageRoot == ""
    Call BeginInstallation
    Call AdmitInstallerTarget
    StrCmp $InstallFailed 1 install_failed
    Call PrepareRuntimeDiagnosticRoot
    StrCmp $InstallFailed 1 install_failed
    Call PrepareInstallerTransactionTools
    StrCmp $InstallFailed 1 install_failed
    Call StopExistingSoAI
    StrCmp $InstallFailed 1 install_failed
    Call PrepareExistingInstallRoot
    StrCmp $InstallFailed 1 install_failed

    StrCpy $InstallMutationStarted 1
    ${If} $InstallerTargetClassification != "retained-data"
      ClearErrors
      FileOpen $0 "$InstallerFilesystemRoot\.soai-install-root" w
      FileWrite $0 "SoAI Windows Installer Root$\r$\n"
      FileWrite $0 "Version=${PRODUCT_VERSION}$\r$\n"
      FileClose $0
      ${If} ${Errors}
        Push "Setup could not write to the installation folder $INSTDIR."
        Call RecordInstallFailure
        Goto install_failed
      ${EndIf}
    ${EndIf}
  ${Else}
    Call ValidateUpdateStageRoot
    StrCpy $INSTDIR "$UpdateStageRoot"
    Push "$INSTDIR"
    Call InstallerFilesystemPath
    Pop $InstallerFilesystemRoot
  ${EndIf}
  StrCpy $OUTDIR "$InstallerFilesystemRoot"
  StrCpy $InstallerPayloadAncestorBoundary $InstallerAncestorHandles
  StrCpy $InstallerPayloadExtractionStarted 1
  !include "${PAYLOAD_FILES_INCLUDE}"
  Goto payload_extracted
  payload_file_failed:
    Push "Setup could not write $InstallerPayloadEntry to the installation folder $INSTDIR."
    Call RecordInstallFailure
  payload_extracted:
  SetDetailsPrint both
  StrCmp $InstallFailed 1 install_failed
  Call InstallCandidateLauncher
  StrCmp $InstallFailed 1 install_failed
  Call ReleaseInstallerPayloadDirectories
  ${If} $UpdateStageRoot != ""
    Goto done
  ${EndIf}
  Push 35
  Call SetInstallerProgress

  IfSilent 0 phase_complete
    Call RuntimePrepRunSilent
    Goto done
  install_failed:
    Call RecoverFailedInstallation
  phase_complete:
    Call WriteInstallDetailsLog
  done:

SectionEnd

Section "Uninstall"
  Call un.AdmitInstallerTarget
  SetShellVarContext all
  SetRegView 64

  ReadEnvStr $UninstallSupportRoot "SOAI_UNINSTALL_SUPPORT_ROOT"
  IfFileExists "$UninstallSupportRoot\Remove-SoAI.ps1" cleanup_script 0
    SetErrorLevel 1
    Abort
  cleanup_script:
    StrCpy $1 ""
    ${If} $UninstallRemoveData == 1
      DetailPrint "Removing SoAI runtime, application files, and application data..."
      StrCpy $1 " -RemoveApplicationData"
    ${Else}
      DetailPrint "Removing SoAI runtime and application files while retaining application data..."
    ${EndIf}
    SetOutPath "$TEMP"
    FileOpen $0 "$UninstallSupportRoot\selected-mode.txt" w
    ${If} $UninstallRemoveData == 1
      FileWrite $0 "all"
    ${Else}
      FileWrite $0 "retain"
    ${EndIf}
    System::Call 'kernel32::FlushFileBuffers(p r0) i .r2'
    FileClose $0
    ${If} $2 == 0
      SetErrorLevel 1
      Abort
    ${EndIf}
    nsExec::ExecToLog '"${SOAI_NATIVE_POWERSHELL}" -NoProfile -ExecutionPolicy Bypass -NonInteractive -File "$UninstallSupportRoot\Remove-SoAI.ps1" -InstallRoot "$INSTDIR" -Mode Uninstall -ControlLauncherPath "$UninstallSupportRoot\soai-control.exe" -ManifestPath "$UninstallSupportRoot\installed-files.txt"$1'
    Pop $0
    ${If} $0 != 0
      ${IfNot} ${Silent}
        MessageBox MB_ICONSTOP|MB_OK "SoAI cleanup did not complete. Close any running setup or launcher. If an update awaits recovery, reopen SoAI to complete it before retrying uninstall."
      ${EndIf}
      SetErrorLevel 1
      Abort
    ${EndIf}

  ReadRegStr $0 HKLM "${PRODUCT_UNINSTALL_KEY}" "InstallLocation"
  ${If} $0 == $INSTDIR
    Call un.RemoveSoAITypeFonts
  ${EndIf}
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  Call un.ReleaseInstallerTarget
  ${If} $UninstallRemoveData == 1
    !insertmacro RemoveInstallerDataSkeleton "un."
    !insertmacro TryRemoveInstallerDirectory "un." "$INSTDIR"
  ${EndIf}
SectionEnd
