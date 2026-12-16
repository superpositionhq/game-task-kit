@echo off
rem Grades C:\workspace\exports\project. Writes C:\logs\verifier\reward.json and C:\logs\artifacts\.
rem Exit code 2 and no reward.json means the PC, Unreal or the checker failed: never a score.
setlocal
if not exist "C:\logs\verifier" mkdir "C:\logs\verifier"
if not exist "C:\logs\artifacts" mkdir "C:\logs\artifacts"
if exist "C:\logs\verifier\reward.json" del "C:\logs\verifier\reward.json"
if not exist "%~dp0python\python.exe" (
  echo tests\python\python.exe is missing
  exit /b 2
)
"%~dp0python\python.exe" -X utf8 "%~dp0grader\grade.py" > "C:\logs\artifacts\run.log" 2>&1
set RC=%ERRORLEVEL%
type "C:\logs\artifacts\run.log"
if "%RC%"=="0" if exist "C:\logs\verifier\reward.json" exit /b 0
if exist "C:\logs\verifier\reward.json" del "C:\logs\verifier\reward.json"
exit /b 2
