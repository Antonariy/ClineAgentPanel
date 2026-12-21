' Silent launcher for the watchdog (watchdog.ps1 next to this file).
' wscript.exe is a GUI-subsystem host, so no console window appears at all.
' It starts powershell with a hidden window and returns immediately.
Option Explicit

Dim shell, fso, dir, script, cmd
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
script = fso.BuildPath(dir, "watchdog.ps1")
cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & script & """"
shell.Run cmd, 0, False
Set shell = Nothing