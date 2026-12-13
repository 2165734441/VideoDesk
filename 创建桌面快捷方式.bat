@echo off
setlocal
set "HERE=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws=New-Object -ComObject WScript.Shell; $lnk=$ws.CreateShortcut([Environment]::GetFolderPath('Desktop')+'\映格 VideoDesk Studio.lnk'); $lnk.TargetPath='%HERE%映格画质工作室.exe'; $lnk.WorkingDirectory='%HERE%'; $lnk.IconLocation='%HERE%映格画质工作室.exe,0'; $lnk.Description='映格 VideoDesk Studio 3.0'; $lnk.Save()"
if errorlevel 1 (
  echo 创建快捷方式失败，请右键手动发送到桌面。
) else (
  echo 已在桌面创建「映格 VideoDesk Studio」快捷方式。
)
pause
