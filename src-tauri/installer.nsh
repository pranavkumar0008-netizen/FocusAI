; The default folder is %LOCALAPPDATA%\FocusAI, which already holds the user's
; history. Keep the program apart from it, so removing one never touches the other.
!macro KEEP_APART_FROM_DATA
  ${If} $INSTDIR == "$LOCALAPPDATA\FocusAI"
    StrCpy $INSTDIR "$LOCALAPPDATA\Programs\FocusAI"
  ${EndIf}
!macroend

; Before the folder page is shown.
!define MUI_CUSTOMFUNCTION_GUIINIT KeepApartFromData
Function KeepApartFromData
  !insertmacro KEEP_APART_FROM_DATA
FunctionEnd

; Silent installs show no pages.
!macro NSIS_HOOK_PREINSTALL
  !insertmacro KEEP_APART_FROM_DATA
  SetOutPath $INSTDIR
!macroend
