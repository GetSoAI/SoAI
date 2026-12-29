; SoAI - Windows installer lifecycle [tools/windows-release/installer/includes/InstallLifecycle.nsh]
; SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

!define SOAI_RESTORE_UPGRADE_COMMAND '"${SOAI_NATIVE_POWERSHELL}" -NoProfile -ExecutionPolicy Bypass -NonInteractive -File "$PLUGINSDIR\Preserve-SoAIUpgrade.ps1" -InstallRoot "$INSTDIR" -Mode Restore -StageRoot "$InstallerCandidateStage" -CandidateManifestPath "$PLUGINSDIR\installed-files.txt" -ControlLauncherPath "$PLUGINSDIR\soai-control.exe"'
!define SOAI_REMOVE_FAILED_INSTALL_COMMAND '"${SOAI_NATIVE_POWERSHELL}" -NoProfile -ExecutionPolicy Bypass -NonInteractive -File "$PLUGINSDIR\Remove-SoAI.ps1" -InstallRoot "$INSTDIR" -Mode Uninstall -ControlLauncherPath "$PLUGINSDIR\soai-control.exe" -ManifestPath "$PLUGINSDIR\installed-files.txt"$InstallerFailureDataArgument -InstallerRollback'

!macro RemoveInstallerDataSkeleton PREFIX
  System::Call 'kernel32::DeleteFileW(w "$InstallerFilesystemRoot\data\locks\soai.installation.transaction.lock")'
  !insertmacro TryRemoveInstallerDirectory "${PREFIX}" "$INSTDIR\data\state\locks"
  !insertmacro TryRemoveInstallerDirectory "${PREFIX}" "$INSTDIR\data\state"
  !insertmacro TryRemoveInstallerDirectory "${PREFIX}" "$INSTDIR\data\locks"
  !insertmacro TryRemoveInstallerDirectory "${PREFIX}" "$INSTDIR\data"
!macroend

!macro TryRemoveInstallerDirectory PREFIX PATH
  Push "${PATH}"
  Call ${PREFIX}RemoveInstallerDirectory
  Pop $0
!macroend

Function .onInit
  StrCpy $InstallFailed 0
  StrCpy $InstallCanceled 0
  StrCpy $InstallFailureMessage ""
  StrCpy $InstallFailureSummary ""
  StrCpy $InstallRecoveryCompleted 0
  StrCpy $InstallMutationReverted 0
  StrCpy $InstallerCreatedRoot ""
  StrCpy $InstallerDiagnosticsRetained 0
  StrCpy $UpgradeFilesRestored 0
  StrCpy $IntegrationStage 0
  StrCpy $IntegrationServiceCreated 0
  StrCpy $RuntimePrepPhase ""
  StrCpy $RuntimeTaskState ""
  StrCpy $RuntimeAbortPrompt 0
  StrCpy $FinishPageTitle "Completing SoAI Setup"
  StrCpy $FinishPageText "SoAI has been installed on your computer.$\r$\n$\r$\nClick Finish to close Setup."
  StrCpy $InstFilesHeaderText "SoAI Files Installed"
  StrCpy $InstFilesHeaderSubtext "Setup will now prepare SoAI for first start."
  Call AdmitInstallerProcess
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP|MB_OK "SoAI for Windows requires 64-bit Windows."
    Abort
  ${EndIf}
  ${IfNot} ${AtLeastWin10}
    MessageBox MB_ICONSTOP|MB_OK "SoAI requires Windows 10 or later. Windows 11 is recommended."
    Abort
  ${EndIf}
  SetRegView 64
  StrCpy $UpgradePrepared 0
  StrCpy $InstallMutationStarted 0
  StrCpy $InstallerCandidateStage ""
  StrCpy $UpdateStageRoot ""
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/PrepareUpdate=" $UpdateStageRoot
  ${IfNot} ${Errors}
    ${If} $UpdateStageRoot == ""
    ${OrIfNot} ${Silent}
      SetErrorLevel 1
      Abort
    ${EndIf}
    Call ValidateUpdateStageRoot
  ${Else}
    Call PreflightInstallerLongPaths
  ${EndIf}
FunctionEnd
Function ValidateUpdateStageRoot
  System::Call 'kernel32::GetFullPathNameW(w "$UpdateStageRoot",i ${NSIS_MAX_STRLEN},w .r0,p 0) i .r1'
  ${If} $1 == 0
  ${OrIf} $1 >= ${NSIS_MAX_STRLEN}
    SetErrorLevel 1
    Abort
  ${EndIf}
  StrCpy $UpdateStageRoot $0
  Push "$UpdateStageRoot"
  Call InstallerFilesystemPath
  Pop $0
  StrLen $0 "$0"
  IntOp $0 $0 + ${PAYLOAD_MAX_RELATIVE_LENGTH}
  IntOp $0 $0 + 2
  ${If} $0 > ${NSIS_MAX_STRLEN}
    SetErrorLevel 1
    Abort
  ${EndIf}
  ${GetRoot} "$UpdateStageRoot" $0
  ${If} $UpdateStageRoot == "$0"
  ${OrIf} $UpdateStageRoot == "$0\"
    SetErrorLevel 1
    Abort
  ${EndIf}
  StrCpy $2 "$UpdateStageRoot"
  stage_parent:
    Push $2
    Call InstallerFilesystemPath
    Pop $3
    System::Call 'kernel32::GetFileAttributesW(w r3) i .r0'
    ${If} $0 == -1
      SetErrorLevel 1
      Abort
    ${EndIf}
    IntOp $1 $0 & 0x410
    ${If} $1 <> 0x10
      SetErrorLevel 1
      Abort
    ${EndIf}
    ${GetRoot} "$2" $1
    ${If} $2 == "$1"
    ${OrIf} $2 == "$1\"
      Goto stage_ancestors_validated
    ${EndIf}
    ${GetParent} "$2" $1
    ${If} $1 != ""
    ${AndIf} $1 != "$2"
      StrCpy $2 "$1"
      Goto stage_parent
    ${EndIf}
  stage_ancestors_validated:
  Push "$UpdateStageRoot"
  Call RetainInstallerAncestors
  Push "$UpdateStageRoot"
  Call InspectInstallerDirectory
  Pop $0
  ${If} $0 != "empty"
    SetErrorLevel 1
    Abort
  ${EndIf}
FunctionEnd
Function InspectInstallerDirectory
  Exch $0
  Push $1
  Push $2
  Push $3
  Push $4
  Push $0
  Call InstallerFilesystemPath
  Pop $0
  System::Call 'kernel32::GetFileAttributesW(w r0) i .r1'
  IntOp $1 $1 & 0x410
  ${If} $1 <> 0x10
    Goto unavailable
  ${EndIf}
  System::Call '*(i,l,l,l,i,i,i,i,&t260,&t14) p .r2'
  ${If} $2 == 0
    Goto unavailable
  ${EndIf}
  System::Call 'kernel32::FindFirstFile(t "$0\*", p r2) p .r0 ?e'
  Pop $4
  ${If} $0 == -1
    System::Free $2
    ${If} $4 == 2
      Goto empty
    ${EndIf}
    Goto unavailable
  ${EndIf}
  inspect_entry:
    System::Call '*$2(i,l,l,l,i,i,i,i,&t260 .r1,&t14)'
    ${If} $1 != "."
    ${AndIf} $1 != ".."
      System::Call 'kernel32::FindClose(p r0) i .r3'
      System::Free $2
      ${If} $3 == 0
        Goto unavailable
      ${EndIf}
      StrCpy $0 "nonempty"
      Goto done
    ${EndIf}
    System::Call 'kernel32::FindNextFile(p r0, p r2) i .r3 ?e'
    Pop $4
    ${If} $3 != 0
      Goto inspect_entry
    ${EndIf}
    System::Call 'kernel32::FindClose(p r0) i .r3'
    System::Free $2
    ${If} $3 != 0
    ${AndIf} $4 == 18
      Goto empty
    ${EndIf}
    Goto unavailable
  empty:
    StrCpy $0 "empty"
    Goto done
  unavailable:
    StrCpy $0 "unavailable"
  done:
    Pop $4
    Pop $3
    Pop $2
    Pop $1
    Exch $0
FunctionEnd
Function BeginInstallation
  System::Call 'kernel32::GetTickCount64() l .r0'
  StrCpy $InstallStartTicks $0
  InitPluginsDir
  System::Call 'kernel32::DeleteFileW(w "$PLUGINSDIR\${SOAI_FAILURE_REASON_FILE}")'
  System::Call 'kernel32::SetEnvironmentVariableW(w "SOAI_INSTALLER_FAILURE_PATH",w "$PLUGINSDIR\${SOAI_FAILURE_REASON_FILE}") i .r0'
FunctionEnd
Function .onInstFailed
  ${If} $InstallFailed != 1
    StrCpy $InstallFailed 1
    StrCpy $InstallFailureMessage "Setup could not finish copying the SoAI files to $INSTDIR."
    SetErrorLevel 1
  ${EndIf}
  Call RecoverFailedInstallation
  Call WriteInstallDetailsLog
  ${IfNot} ${Silent}
    MessageBox MB_ICONSTOP|MB_OK "$InstallFailureSummary"
  ${EndIf}
FunctionEnd
Function .onInstSuccess
  ${If} $InstallFailed == 1
    Return
  ${EndIf}
  Call ReleaseInstallerPayloadDirectories
  Call ReleaseInstallerTarget
  Call MarkInstallerDiagnosticsDisposable
FunctionEnd
Function .onGUIEnd
  ${If} $InstallerDiagnosticsRetained != 1
    Call MarkInstallerDiagnosticsDisposable
  ${EndIf}
FunctionEnd
Function AbortSoAIInstall
  ${If} $RuntimePrepPhase == ""
    MessageBox MB_YESNO|MB_ICONEXCLAMATION|MB_DEFBUTTON2 "Are you sure you want to quit SoAI Setup?" IDYES quit_setup
    Abort
    quit_setup:
    Return
  ${EndIf}
  ${If} $RuntimePrepPhase == "prepare"
  ${AndIf} $RuntimeTaskState == "running"
    StrCpy $RuntimeAbortPrompt 1
    ${If} $UpgradePrepared == 1
      StrCpy $0 "Setup will stop and restore the previous SoAI installation."
    ${Else}
      StrCpy $0 "Setup will stop and remove the incomplete installation."
    ${EndIf}
    MessageBox MB_YESNO|MB_ICONEXCLAMATION|MB_DEFBUTTON2 "Are you sure you want to cancel the SoAI installation?$\r$\n$\r$\n$0" IDNO keep_preparing
    ${If} $RuntimePrepPhase == "prepare"
    ${AndIf} $RuntimeTaskState == "running"
      Call CancelRuntimePreparation
    ${EndIf}
    keep_preparing:
    StrCpy $RuntimeAbortPrompt 0
  ${EndIf}
  Abort
FunctionEnd
Function RecoverFailedInstallation
  ${If} $InstallRecoveryCompleted == 1
    Return
  ${EndIf}
  SetDetailsPrint both
  Call BeginInstallationRecovery
  ${If} $UpgradePrepared == 1
    Call RestoreExistingInstallRoot
  ${ElseIf} $InstallMutationStarted == 1
    Call CleanupFailedFreshInstall
  ${EndIf}
  Call FinishInstallationRecovery
FunctionEnd
Function BeginInstallationRecovery
  StrCpy $InstallerFailureDataArgument " -RemoveApplicationData"
  ${If} $InstallerTargetClassification == "retained-data"
    StrCpy $InstallerFailureDataArgument ""
  ${EndIf}
  SetOutPath "$TEMP"
  Call ReleaseInstallerPayloadDirectories
  Call RevertWindowsIntegration
FunctionEnd
Function FinishInstallationRecovery
  Call ReleaseInstallerTarget
  Call RemoveFreshInstallSkeleton
  StrCpy $InstallRecoveryCompleted 1
  Call ComposeInstallFailurePage
FunctionEnd
Function RemoveFreshInstallSkeleton
  ${If} $InstallerTargetClassification != "fresh"
  ${OrIf} $InstallMutationStarted == 1
  ${OrIf} $InstallerFilesystemRoot == ""
    Return
  ${EndIf}
  Push $0
  Push $1
  Push $2
  !insertmacro RemoveInstallerDataSkeleton ""
  StrCpy $0 "$INSTDIR"
  StrLen $1 "$InstallerCreatedRoot"
  remove_created_directory:
    ${If} $1 == 0
      Goto skeleton_removed
    ${EndIf}
    StrCpy $2 $0 $1
    ${If} $2 != $InstallerCreatedRoot
      Goto skeleton_removed
    ${EndIf}
    StrCpy $2 $0 1 $1
    ${If} $2 != ""
    ${AndIf} $2 != "\"
      Goto skeleton_removed
    ${EndIf}
    Push $0
    Call RemoveInstallerDirectory
    Pop $2
    ${If} $2 != 1
    ${OrIf} $0 == $InstallerCreatedRoot
      Goto skeleton_removed
    ${EndIf}
    ${GetParent} "$0" $0
    Goto remove_created_directory
  skeleton_removed:
  Pop $2
  Pop $1
  Pop $0
FunctionEnd
Function ComposeInstallFailurePage
  ${If} $InstallFailed != 1
    Return
  ${EndIf}
  Push $0
  Push $1
  StrCpy $InstallerDiagnosticsRetained 1
  ${If} $UpgradeFilesRestored == 1
    StrCpy $0 "The previous SoAI installation was restored, and user data was kept."
    ${If} $UpgradePrepared == 0
    ${AndIf} $InstallCanceled == 1
      StrCpy $InstallerDiagnosticsRetained 0
    ${EndIf}
  ${ElseIf} $UpgradePrepared == 1
  ${AndIf} $InstallMutationStarted == 1
    StrCpy $0 "Setup could not fully restore the previous SoAI installation. Restart Windows before running Setup again. User data was not removed."
  ${ElseIf} $InstallerTargetClassification == "retained-data"
    StrCpy $0 "Application data was kept. Run Setup again to complete the SoAI installation."
  ${ElseIf} $InstallerTargetClassification == "existing"
    StrCpy $0 "The existing SoAI installation was not changed."
    ${If} $InstallCanceled == 1
      StrCpy $InstallerDiagnosticsRetained 0
    ${EndIf}
  ${ElseIf} $InstallMutationStarted == 1
    StrCpy $0 "Setup could not fully remove the incomplete installation from $INSTDIR. Restart Windows, then run Setup again."
  ${ElseIf} $InstallMutationReverted == 1
    StrCpy $0 "Setup removed the incomplete installation."
    ${If} $InstallCanceled == 1
      StrCpy $InstallerDiagnosticsRetained 0
    ${EndIf}
  ${Else}
    StrCpy $0 "No changes were made to your computer."
    ${If} $InstallCanceled == 1
      StrCpy $InstallerDiagnosticsRetained 0
    ${EndIf}
  ${EndIf}
  StrCpy $1 "$InstallFailureMessage$\r$\n$\r$\n$0"
  ${If} $InstallerDiagnosticsRetained == 1
  ${AndIf} $InstallerIsRefreshWorker == 1
    StrCpy $1 "$1$\r$\n$\r$\nDiagnostic logs were kept in:$\r$\n$InstallerPreflightRoot"
  ${EndIf}
  StrCpy $InstallFailureSummary $1
  StrCpy $FinishPageText "$1$\r$\n$\r$\nClick Finish to close Setup."
  ${If} $InstallCanceled == 1
    StrCpy $FinishPageTitle "SoAI Installation Canceled"
  ${Else}
    StrCpy $FinishPageTitle "SoAI Installation Failed"
  ${EndIf}
  StrCpy $InstFilesHeaderText "Installation Failed"
  StrCpy $InstFilesHeaderSubtext "Setup could not install SoAI."
  Pop $1
  Pop $0
FunctionEnd
Function FinishPageShow
  GetDlgItem $0 $HWNDPARENT 3
  EnableWindow $0 0
  ${If} $InstallFailed != 1
    Return
  ${EndIf}
  SendMessage $mui.FinishPage.Run ${BM_SETCHECK} ${BST_UNCHECKED} 0
  EnableWindow $mui.FinishPage.Run 0
  ShowWindow $mui.FinishPage.Run ${SW_HIDE}
  System::Call '*(i 0,i 0,i 195,i 130) p .r0'
  System::Call 'user32::MapDialogRect(p $mui.FinishPage,p r0) i .r1'
  System::Call '*$0(i,i,i .r2,i .r3)'
  System::Free $0
  ${If} $1 != 0
    System::Call 'user32::SetWindowPos(p $mui.FinishPage.Text,p 0,i 0,i 0,i r2,i r3,i 0x16)'
  ${EndIf}
  ${NSD_AddStyle} $mui.FinishPage.Text ${SS_NOPREFIX}|${SS_EDITCONTROL}
  ${NSD_SetText} $mui.FinishPage.Text "$FinishPageText"
FunctionEnd
Function MarkInstallerDiagnosticsDisposable
  ${If} $InstallerIsRefreshWorker == 1
  ${AndIf} $InstallerPreflightRoot != ""
    ClearErrors
    FileOpen $0 "$InstallerPreflightRoot\${SOAI_DISPOSABLE_DIAGNOSTICS_MARKER}" w
    ${IfNot} ${Errors}
      FileClose $0
    ${EndIf}
  ${EndIf}
FunctionEnd
Function WriteInstallDetailsLog
  ${If} ${Silent}
  ${OrIf} $InstallerIsRefreshWorker != 1
    Return
  ${EndIf}
  Push $0
  Push $1
  Push $2
  Push $3
  Push $4
  Push $5
  Push $6
  FindWindow $0 "#32770" "" $HWNDPARENT
  GetDlgItem $0 $0 1016
  ${If} $0 == 0
    Goto details_written
  ${EndIf}
  ClearErrors
  FileOpen $1 "$InstallerPreflightRoot\install-details.log" w
  ${If} ${Errors}
    Goto details_written
  ${EndIf}
  FileWriteUTF16LE /BOM $1 ""
  SendMessage $0 ${LVM_GETITEMCOUNT} 0 0 $2
  IntOp $3 ${NSIS_MAX_STRLEN} * 2
  System::Alloc $3
  Pop $3
  System::Call '*(i 0,i 0,i 0,i 0,i 0,p r3,i ${NSIS_MAX_STRLEN},i 0,i 0,i 0,i 0,i 0,i 0,i 0,i 0) p .r4'
  StrCpy $5 0
  details_line:
    ${If} $5 < $2
      System::Call 'user32::SendMessageW(p r0,i ${LVM_GETITEMTEXTW},i r5,p r4) i .r6'
      System::Call '*$3(&w${NSIS_MAX_STRLEN} .r6)'
      FileWriteUTF16LE $1 "$6$\r$\n"
      IntOp $5 $5 + 1
      Goto details_line
    ${EndIf}
  System::Free $4
  System::Free $3
  FileClose $1
  details_written:
  Pop $6
  Pop $5
  Pop $4
  Pop $3
  Pop $2
  Pop $1
  Pop $0
FunctionEnd
Function un.onInit
  Call un.AdmitInstallerProcess
  SetShellVarContext all
  SetRegView 64
  ReadRegStr $0 HKLM "${PRODUCT_REGKEY}" "InstallDir"
  ReadEnvStr $1 "SOAI_UNINSTALL_ROOT"
  ${If} $1 != ""
    StrCpy $0 "$1"
  ${EndIf}
  ${If} $0 != ""
    StrCpy $INSTDIR "$0"
  ${Else}
    StrCpy $INSTDIR "$EXEDIR"
  ${EndIf}
  StrCpy $UninstallRemoveData 0
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/REMOVEAPPDATA" $1
  ${IfNot} ${Errors}
    StrCpy $UninstallRemoveData 1
  ${EndIf}
FunctionEnd
Function un.UninstallOptionsPageCreate
  IfSilent 0 +2
    Abort
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}
  ${NSD_CreateLabel} 0u 0u 100% 28u "Choose whether the application data stored inside this SoAI installation should also be removed."
  Pop $0
  ${NSD_CreateCheckbox} 0u 38u 100% 28u "Remove all SoAI application data, including accounts, configuration, chats, models, files, logs, and backups"
  Pop $UninstallRemoveDataCheckbox
  ${If} $UninstallRemoveData == 1
    ${NSD_Check} $UninstallRemoveDataCheckbox
  ${EndIf}
  nsDialogs::Show
FunctionEnd
Function un.UninstallOptionsPageLeave
  ${NSD_GetState} $UninstallRemoveDataCheckbox $0
  ${If} $0 == ${BST_CHECKED}
    StrCpy $UninstallRemoveData 1
  ${Else}
    StrCpy $UninstallRemoveData 0
  ${EndIf}
FunctionEnd
Function StopExistingSoAI
  IfFileExists "$INSTDIR\soai.exe" 0 done
    DetailPrint "Stopping any running SoAI instance..."
    nsExec::ExecToLog '"${SOAI_NATIVE_POWERSHELL}" -NoProfile -ExecutionPolicy Bypass -NonInteractive -File "$PLUGINSDIR\Remove-SoAI.ps1" -InstallRoot "$INSTDIR" -Mode Stop -ControlLauncherPath "$PLUGINSDIR\soai-control.exe"'
    Pop $0
    ${If} $0 != 0
      !insertmacro FailInstallerScript "" "SoAI could not be stopped safely" "Close SoAI and run Setup again."
    ${EndIf}
  done:
FunctionEnd
Function PrepareInstallerTransactionTools
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  ClearErrors
  SetOverwrite try
  File /oname=Remove-SoAI.ps1 "${PAYLOAD_DIR}\installer-support\Remove-SoAI.ps1"
  File /oname=Shared-SoAIResourceOwnership.ps1 "${PAYLOAD_DIR}\installer-support\Shared-SoAIResourceOwnership.ps1"
  File /oname=soai-control.exe "${PAYLOAD_DIR}\soai.exe"
  File /oname=Preserve-SoAIUpgrade.ps1 "${PAYLOAD_DIR}\installer-support\Preserve-SoAIUpgrade.ps1"
  File /oname=installed-files.txt "${PAYLOAD_DIR}\installer-support\installed-files.txt"
  SetOverwrite on
  ${If} ${Errors}
    !insertmacro FailInstallerStep "" "Setup could not prepare its installation tools in $PLUGINSDIR."
  ${EndIf}
FunctionEnd
Function ReadInstallerFileIdentity
  Exch $0
  Push $1
  Push $2
  Push $3
  Push $4
  Push $5
  Push $6
  System::Call 'kernel32::CreateFileW(w r0,i 0x80,i 7,p 0,i 3,i 0x02200000,p 0) p .r1'
  StrCpy $0 ""
  ${If} $1 != -1
    System::Call '*(i,l,l,l,i,i,i,i,i,i) p .r2'
    ${If} $2 != 0
      System::Call 'kernel32::GetFileInformationByHandle(p r1,p r2) i .r3'
      ${If} $3 != 0
        System::Call '*$2(i .r3,l,l,l,i .r4,i,i,i,i .r5,i .r6)'
        IntOp $3 $3 & 0x410
        StrCpy $0 "$4:$5:$6:$3"
      ${EndIf}
      System::Free $2
    ${EndIf}
    System::Call 'kernel32::CloseHandle(p r1)'
  ${EndIf}
  Pop $6
  Pop $5
  Pop $4
  Pop $3
  Pop $2
  Pop $1
  Exch $0
FunctionEnd
Function MoveInstallerFileWithSharingRetry
  Exch $R2
  Exch
  Exch $R1
  Exch 2
  Exch $R0
  Push $R3
  Push $R4
  Push $R5
  Push $R6
  Push $R7
  Push $R8
  Push $R9
  IntOp $R3 $R2 * 60000
  IntOp $R3 $R3 + 30000
  System::Call 'kernel32::GetTickCount64() l .R4'
  Push $R0
  Call ReadInstallerFileIdentity
  Pop $R5
  StrCpy $R6 250
  StrCpy $R9 0
  ${If} $R5 == ""
    Goto done
  ${EndIf}
  attempt:
    System::Call 'kernel32::MoveFileExW(w R0,w R1,i 9) i .R7 ?e'
    Pop $R8
    ${If} $R7 != 0
      StrCpy $R9 1
      Goto done
    ${EndIf}
    ${If} $R8 <> 32
    ${AndIf} $R8 <> 33
      Goto done
    ${EndIf}
    System::Call 'kernel32::GetTickCount64() l .R7'
    System::Int64Op $R7 - $R4
    Pop $R7
    IntOp $R7 $R3 - $R7
    ${If} $R7 <= 0
      Goto done
    ${EndIf}
    System::Call 'kernel32::GetTickCount() i .R8'
    IntOp $R8 $R8 & 0x7FFFFFFF
    IntOp $R2 $R6 / 10
    IntOp $R2 $R2 + 1
    IntOp $R8 $R8 % $R2
    IntOp $R8 $R8 + $R6
    ${If} $R8 > $R7
      StrCpy $R8 $R7
    ${EndIf}
    Sleep $R8
    IntOp $R6 $R6 * 2
    ${If} $R6 > 2000
      StrCpy $R6 2000
    ${EndIf}
    Push $R0
    Call ReadInstallerFileIdentity
    Pop $R8
    ${If} $R8 != $R5
      Goto done
    ${EndIf}
    Goto attempt
  done:
    StrCpy $R0 $R9
    Pop $R9
    Pop $R8
    Pop $R7
    Pop $R6
    Pop $R5
    Pop $R4
    Pop $R3
    Exch $R0
    Exch
    Pop $R2
    Exch
    Pop $R1
FunctionEnd
!define SOAI_LAUNCHER_INSTALL_FAILURE "Setup could not install the SoAI launcher in $INSTDIR."
Function InstallCandidateLauncher
  ClearErrors
  DetailPrint "Extract: soai.exe"
  SetDetailsPrint none
  SetOverwrite try
  ${If} $UpdateStageRoot != ""
    Push "$INSTDIR"
    Call InstallerFilesystemPath
    Pop $0
    File "/oname=$0\soai.exe" "${PAYLOAD_DIR}\soai.exe"
    SetDetailsPrint both
    ${If} ${Errors}
      !insertmacro FailInstallerStep "" "${SOAI_LAUNCHER_INSTALL_FAILURE}"
    ${EndIf}
    Return
  ${EndIf}
  File "/oname=$InstallerFilesystemRoot\installer-support\.soai-launcher.pending" "${PAYLOAD_DIR}\soai.exe"
  SetOverwrite on
  SetDetailsPrint both
  ${If} ${Errors}
    !insertmacro FailInstallerStep "" "${SOAI_LAUNCHER_INSTALL_FAILURE}"
  ${EndIf}
  System::Call 'kernel32::CreateFile(w "$InstallerFilesystemRoot\installer-support\.soai-launcher.pending", i 0x40000000, i 1, p 0, i 3, i 0x80, p 0) p .r0'
  ${If} $0 == -1
    !insertmacro FailInstallerStep "" "${SOAI_LAUNCHER_INSTALL_FAILURE}"
  ${EndIf}
  System::Call 'kernel32::FlushFileBuffers(p r0) i .r1'
  System::Call 'kernel32::CloseHandle(p r0) i .r2'
  ${If} $1 == 0
  ${OrIf} $2 == 0
    !insertmacro FailInstallerStep "" "${SOAI_LAUNCHER_INSTALL_FAILURE}"
  ${EndIf}
  Push "$InstallerFilesystemRoot\installer-support\.soai-launcher.pending"
  Push "$InstallerFilesystemRoot\soai.exe"
  Push 1
  Call MoveInstallerFileWithSharingRetry
  Pop $0
  ${If} $0 == 0
    !insertmacro FailInstallerStep "" "${SOAI_LAUNCHER_INSTALL_FAILURE}"
  ${EndIf}
  System::Call 'kernel32::CopyFileW(w "$InstallerFilesystemRoot\installer-support\soai.exe.config", w "$InstallerFilesystemRoot\installer-support\.soai-launcher-config.pending", i 1) i .r0'
  ${If} $0 == 0
    !insertmacro FailInstallerStep "" "${SOAI_LAUNCHER_INSTALL_FAILURE}"
  ${EndIf}
  System::Call 'kernel32::CreateFileW(w "$InstallerFilesystemRoot\installer-support\.soai-launcher-config.pending",i 0x40000000,i 1,p 0,i 3,i 0x80,p 0) p .r0'
  ${If} $0 == -1
    !insertmacro FailInstallerStep "" "${SOAI_LAUNCHER_INSTALL_FAILURE}"
  ${EndIf}
  System::Call 'kernel32::FlushFileBuffers(p r0) i .r1'
  System::Call 'kernel32::CloseHandle(p r0) i .r2'
  ${If} $1 == 0
  ${OrIf} $2 == 0
    !insertmacro FailInstallerStep "" "${SOAI_LAUNCHER_INSTALL_FAILURE}"
  ${EndIf}
  Push "$InstallerFilesystemRoot\installer-support\.soai-launcher-config.pending"
  Push "$InstallerFilesystemRoot\soai.exe.config"
  Push 0
  Call MoveInstallerFileWithSharingRetry
  Pop $0
  ${If} $0 == 0
    !insertmacro FailInstallerStep "" "${SOAI_LAUNCHER_INSTALL_FAILURE}"
  ${EndIf}
FunctionEnd
Function CopyStagedInstallerPayloadFile
  Push $0
  Push $1
  Push $2
  Push $3
  Push $4
  Push $5
  Push $6
  Push "$InstallerCandidateStage\$InstallerPayloadEntry"
  Call InstallerFilesystemPath
  Pop $0
  StrCpy $4 "failed"
  System::Call 'kernel32::CreateFileW(w r0,i 0x80000000,i 1,p 0,i 3,i 0x02200000,p 0) p .r1'
  ${If} $1 != -1
    System::Call '*(i 0,i 0) p .r2'
    ${If} $2 != 0
      System::Call 'kernel32::GetFileInformationByHandleEx(p r1,i 9,p r2,i 8) i .r3'
      ${If} $3 != 0
        System::Call '*$2(i .r5,i)'
      ${Else}
        StrCpy $5 -1
      ${EndIf}
      System::Free $2
      IntOp $3 $5 & 0x410
      ${If} $5 != -1
      ${AndIf} $3 == 0
        System::Call 'kernel32::GetFileAttributesW(w "$InstallerFilesystemRoot\$InstallerPayloadEntry") i .r3 ?e'
        Pop $6
        ${If} $3 == -1
        ${AndIf} $6 == 2
          IntOp $3 $5 & 0x4000
          ${If} $3 == 0
            System::Call 'kernel32::CopyFileW(w r0,w "$InstallerFilesystemRoot\$InstallerPayloadEntry",i 1) i .r3'
            ${If} $3 != 0
              StrCpy $4 "copied"
            ${EndIf}
          ${Else}
            StrCpy $4 "extract"
          ${EndIf}
        ${ElseIf} $3 != -1
          System::Call 'kernel32::CreateFileW(w "$InstallerFilesystemRoot\$InstallerPayloadEntry",i 0x80,i 3,p 0,i 3,i 0x02200000,p 0) p .r2'
          ${If} $2 != -1
            System::Call '*(i,l,l,l,i,i,i,i,i,i) p .r6'
            ${If} $6 != 0
              System::Call 'kernel32::GetFileInformationByHandle(p r2,p r6) i .r3'
              ${If} $3 != 0
                System::Call '*$6(i .r3,l,l,l,i,i,i,i .r5,i,i)'
                IntOp $3 $3 & 0x410
                ${If} $3 == 0
                ${AndIf} $5 == 1
                  StrCpy $4 "extract"
                ${EndIf}
              ${EndIf}
              System::Free $6
            ${EndIf}
            System::Call 'kernel32::CloseHandle(p r2) i .r3'
            ${If} $3 == 0
              StrCpy $4 "failed"
            ${EndIf}
          ${EndIf}
        ${EndIf}
      ${EndIf}
    ${EndIf}
    System::Call 'kernel32::CloseHandle(p r1) i .r3'
    ${If} $3 == 0
      StrCpy $4 "failed"
    ${EndIf}
  ${EndIf}
  ClearErrors
  StrCpy $0 $4
  Pop $6
  Pop $5
  Pop $4
  Pop $3
  Pop $2
  Pop $1
  Exch $0
FunctionEnd
Function StageInstallerCandidate
  StrCpy $InstallerCandidateStage "$PLUGINSDIR\candidate"
  CreateDirectory "$InstallerCandidateStage"
  Push '"$EXEPATH" /S /PrepareUpdate="$InstallerCandidateStage"'
  Push "$PLUGINSDIR"
  Call RunInstallerChild
  Pop $0
  ${If} $0 != 0
    !insertmacro FailInstallerScript "" "The candidate application could not be staged" "The previous installation has been retained."
  ${EndIf}
  Push "$InstallerCandidateStage"
  Call RetainInstallerAncestors
FunctionEnd
Function PrepareExistingInstallRoot
  ${If} $InstallerTargetClassification == "fresh"
    Return
  ${EndIf}
  ${If} $InstallerTargetClassification == "retained-data"
    Return
  ${EndIf}
  ${If} $InstallerTargetClassification != "existing"
    !insertmacro FailInstallerStep "" "Setup could not classify the installation folder $INSTDIR."
  ${EndIf}
  SetOutPath "$TEMP"
  Call PreserveExistingInstallRoot
  ${If} $InstallFailed == 1
    Return
  ${EndIf}
  DetailPrint "Cleaning files from the previous SoAI installation..."
  StrCpy $InstallMutationStarted 1
  nsExec::ExecToLog '"${SOAI_NATIVE_POWERSHELL}" -NoProfile -ExecutionPolicy Bypass -NonInteractive -File "$PLUGINSDIR\Remove-SoAI.ps1" -InstallRoot "$INSTDIR" -Mode Upgrade -ControlLauncherPath "$PLUGINSDIR\soai-control.exe"'
  Pop $0
  ${If} $0 != 0
    !insertmacro FailInstallerScript "" "The previous SoAI installation could not be cleaned" "Close SoAI, wait for any previous setup window to finish, and run Setup again."
  ${EndIf}
FunctionEnd
Function PreserveExistingInstallRoot
  DetailPrint "Protecting the current SoAI installation in its update transaction..."
  nsExec::ExecToLog '"${SOAI_NATIVE_POWERSHELL}" -NoProfile -ExecutionPolicy Bypass -NonInteractive -File "$PLUGINSDIR\Preserve-SoAIUpgrade.ps1" -InstallRoot "$INSTDIR" -StageRoot "$InstallerCandidateStage" -Mode Prepare -ControlLauncherPath "$PLUGINSDIR\soai-control.exe"'
  Pop $0
  ${If} $0 != 0
    !insertmacro FailInstallerScript "" "The original installation could not be protected before replacement" "The previous installation has been retained."
  ${EndIf}
  StrCpy $UpgradePrepared 1
FunctionEnd
Function RestoreExistingInstallRoot
  DetailPrint "Restoring the previous SoAI application files..."
  nsExec::ExecToLog '${SOAI_RESTORE_UPGRADE_COMMAND}'
  Pop $0
  Call CompleteUpgradeRestore
FunctionEnd
Function CompleteUpgradeRestore
  ${If} $0 == 0
    StrCpy $UpgradeFilesRestored 1
    StrCpy $UpgradePrepared 0
  ${Else}
    SetErrorLevel 1
  ${EndIf}
FunctionEnd
Function CleanupFailedFreshInstall
  DetailPrint "Removing the incomplete SoAI installation..."
  nsExec::ExecToLog '${SOAI_REMOVE_FAILED_INSTALL_COMMAND}'
  Pop $0
  Call CompleteFailedFreshInstallCleanup
FunctionEnd
Function CompleteFailedFreshInstallCleanup
  ${If} $0 == 0
    StrCpy $InstallMutationStarted 0
    StrCpy $InstallMutationReverted 1
  ${Else}
    SetErrorLevel 1
  ${EndIf}
FunctionEnd
Function LaunchSoAIFromFinish
  ${If} $InstallFailed == 1
    Return
  ${EndIf}
  ${If} $InstallerIsRefreshWorker == 1
    ClearErrors
    FileOpen $0 "$InstallerRefreshResultRoot\launch-root.txt" w
    FileWrite $0 "$INSTDIR"
    FileClose $0
    ${If} ${Errors}
      SetErrorLevel 1
    ${EndIf}
    Return
  ${EndIf}
  Exec '"$INSTDIR\soai.exe"'
FunctionEnd
