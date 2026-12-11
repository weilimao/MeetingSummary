Unicode true

!define PRODUCT_NAME "AI 会议笔记"
!define PRODUCT_ENG_NAME "TXHYMeetingSummary"
!define PRODUCT_PUBLISHER "TXHYMeetingSummary"
!define PRODUCT_EXE "TXHYMeetingSummary.exe"
!define BACKEND_EXE "txhy-server.exe"
!define UNINST_REG_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${PRODUCT_ENG_NAME}"

!ifndef PRODUCT_VERSION
  !define PRODUCT_VERSION "0.1.0.0"
!endif
!ifndef DISPLAY_VERSION
  !define DISPLAY_VERSION "0.1.0"
!endif
!ifndef DIST_OUT
  !define DIST_OUT "..\dist\TXHYMeetingSummary-amd64-installer.exe"
!endif
!ifndef DESKTOP_EXE_PATH
  !define DESKTOP_EXE_PATH "..\desktop\build\bin\TXHYMeetingSummary.exe"
!endif
!ifndef BACKEND_DIR_PATH
  !define BACKEND_DIR_PATH "..\build\pyinstaller_dist\txhy-server"
!endif
!ifndef ICON_PATH
  !define ICON_PATH "..\desktop\build\windows\icon.ico"
!endif

VIProductVersion "${PRODUCT_VERSION}"
VIFileVersion    "${PRODUCT_VERSION}"
VIAddVersionKey "CompanyName"      "${PRODUCT_PUBLISHER}"
VIAddVersionKey "FileDescription"  "${PRODUCT_NAME} 安装程序"
VIAddVersionKey "ProductVersion"   "${PRODUCT_VERSION}"
VIAddVersionKey "FileVersion"      "${PRODUCT_VERSION}"
VIAddVersionKey "ProductName"      "${PRODUCT_NAME}"

ManifestDPIAware true
RequestExecutionLevel admin

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"

!define MUI_ICON "${ICON_PATH}"
!define MUI_UNICON "${ICON_PATH}"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\${PRODUCT_EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "立即启动 ${PRODUCT_NAME}"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "SimpChinese"

Name "${PRODUCT_NAME}"
OutFile "${DIST_OUT}"
InstallDir "$PROGRAMFILES64\${PRODUCT_ENG_NAME}"
InstallDirRegKey HKLM "${UNINST_REG_KEY}" "InstallLocation"
ShowInstDetails show

; 去除字符串首尾成对或残余的双引号，供解析注册表路径使用
Function StripSurroundingQuotes
  Exch $0
  Push $1
  StrCpy $1 $0 1
  ${If} $1 == '"'
    StrCpy $0 $0 "" 1
  ${EndIf}
  StrCpy $1 $0 1 -1
  ${If} $1 == '"'
    StrCpy $0 $0 -1
  ${EndIf}
  Pop $1
  Exch $0
FunctionEnd

Function .onInit
  SetRegView 64

  ; 若命令行显式传入 /D=...，保留 NSIS 解析出的 $INSTDIR；否则从 64 位（及 32 位兼容）卸载注册表读取历史安装目录
  ${GetParameters} $0
  ${GetOptions} $0 "/D=" $1
  ${If} ${Errors}
    ReadRegStr $0 HKLM "${UNINST_REG_KEY}" "InstallLocation"
    ${If} $0 == ""
      SetRegView 32
      ReadRegStr $0 HKLM "${UNINST_REG_KEY}" "InstallLocation"
      SetRegView 64
    ${EndIf}
    ${If} $0 == ""
      ReadRegStr $1 HKLM "${UNINST_REG_KEY}" "UninstallString"
      ${If} $1 == ""
        SetRegView 32
        ReadRegStr $1 HKLM "${UNINST_REG_KEY}" "UninstallString"
        SetRegView 64
      ${EndIf}
      ${If} $1 != ""
        Push $1
        Call StripSurroundingQuotes
        Pop $1
        ${GetParent} $1 $0
      ${EndIf}
    ${EndIf}
    ${If} $0 != ""
      Push $0
      Call StripSurroundingQuotes
      Pop $0
      ${If} $0 != ""
        StrCpy $INSTDIR $0
      ${EndIf}
    ${EndIf}
  ${EndIf}
FunctionEnd

Var UnlockTries

; 循环检测桌面端主程序是否仍被占用（最长约 10 秒），用于等待旧版本优雅退出
Function WaitForAppUnlock
  StrCpy $UnlockTries 0
  ${DoWhile} $UnlockTries < 20
    ${IfNot} ${FileExists} "$INSTDIR\${PRODUCT_EXE}"
      Return
    ${EndIf}
    ClearErrors
    FileOpen $0 "$INSTDIR\${PRODUCT_EXE}" a
    ${IfNot} ${Errors}
      FileClose $0
      Return
    ${EndIf}
    Sleep 500
    IntOp $UnlockTries $UnlockTries + 1
  ${Loop}
FunctionEnd

; 强制结束后仍被占用时：交互安装提示重试，静默安装直接中止避免写入半完成文件
Function EnsureAppUnlocked
  check_locked:
  Call WaitForAppUnlock
  ${If} ${FileExists} "$INSTDIR\${PRODUCT_EXE}"
    ClearErrors
    FileOpen $0 "$INSTDIR\${PRODUCT_EXE}" a
    ${If} ${Errors}
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "${PRODUCT_NAME} 仍在运行，请先从系统托盘选择「退出程序」后点击重试。" /SD IDCANCEL IDRETRY check_locked
      Abort
    ${EndIf}
    FileClose $0
  ${EndIf}
FunctionEnd

Section "MainApplication" SEC01
  SetRegView 64
  SetShellVarContext all

  ; 静默升级（应用内更新 /S）时优先等待旧版桌面端优雅退出，确保本地服务完成 SQLite 落盘
  ${If} ${Silent}
    Call WaitForAppUnlock
  ${EndIf}

  ; 结束正在运行的桌面端与后端进程，避免文件占用
  nsExec::Exec 'taskkill /F /IM "${PRODUCT_EXE}"'
  nsExec::Exec 'taskkill /F /IM "${BACKEND_EXE}"'
  Sleep 500
  Call EnsureAppUnlocked

  SetOutPath "$INSTDIR"
  File "${DESKTOP_EXE_PATH}"

  ; 覆盖升级前清理旧版后端目录（仅含只读打包资源，用户数据位于 %APPDATA% 或自定义目录，不受影响）
  RMDir /r "$INSTDIR\backend"
  SetOutPath "$INSTDIR\backend"
  File /r "${BACKEND_DIR_PATH}\*"

  ; 检查 WebView2 Runtime（Win11 / 新版 Win10 通常已预装）
  ReadRegStr $0 HKLM "SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" "pv"
  ${If} $0 == ""
    ReadRegStr $0 HKCU "Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" "pv"
  ${EndIf}
  ${If} $0 == ""
    DetailPrint "提示：未检测到 Microsoft Edge WebView2 Runtime，如启动白屏请安装 Edge WebView2。"
  ${EndIf}

  CreateDirectory "$SMPROGRAMS\${PRODUCT_NAME}"
  CreateShortCut "$SMPROGRAMS\${PRODUCT_NAME}\${PRODUCT_NAME}.lnk" "$INSTDIR\${PRODUCT_EXE}"
  CreateShortCut "$SMPROGRAMS\${PRODUCT_NAME}\卸载 ${PRODUCT_NAME}.lnk" "$INSTDIR\uninstall.exe"
  CreateShortCut "$DESKTOP\${PRODUCT_NAME}.lnk" "$INSTDIR\${PRODUCT_EXE}"

  WriteUninstaller "$INSTDIR\uninstall.exe"

  WriteRegStr HKLM "${UNINST_REG_KEY}" "DisplayName" "${PRODUCT_NAME}"
  WriteRegStr HKLM "${UNINST_REG_KEY}" "DisplayIcon" "$INSTDIR\${PRODUCT_EXE}"
  WriteRegStr HKLM "${UNINST_REG_KEY}" "DisplayVersion" "${DISPLAY_VERSION}"
  WriteRegStr HKLM "${UNINST_REG_KEY}" "Publisher" "${PRODUCT_PUBLISHER}"
  WriteRegStr HKLM "${UNINST_REG_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${UNINST_REG_KEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegDWORD HKLM "${UNINST_REG_KEY}" "NoModify" 1
  WriteRegDWORD HKLM "${UNINST_REG_KEY}" "NoRepair" 1

  SetOutPath "$INSTDIR"
  ; 应用内静默升级完成后自动拉起新版本（交互安装由完成页「立即启动」控制）
  ${If} ${Silent}
    Exec '"$INSTDIR\${PRODUCT_EXE}"'
  ${EndIf}
SectionEnd

Section "Uninstall"
  SetRegView 64
  SetShellVarContext all

  nsExec::Exec 'taskkill /F /IM "${PRODUCT_EXE}"'
  nsExec::Exec 'taskkill /F /IM "${BACKEND_EXE}"'
  Sleep 500

  Delete "$DESKTOP\${PRODUCT_NAME}.lnk"
  Delete "$SMPROGRAMS\${PRODUCT_NAME}\${PRODUCT_NAME}.lnk"
  Delete "$SMPROGRAMS\${PRODUCT_NAME}\卸载 ${PRODUCT_NAME}.lnk"
  RMDir "$SMPROGRAMS\${PRODUCT_NAME}"

  RMDir /r "$INSTDIR\backend"
  Delete "$INSTDIR\${PRODUCT_EXE}"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"

  DeleteRegKey HKLM "${UNINST_REG_KEY}"
SectionEnd
