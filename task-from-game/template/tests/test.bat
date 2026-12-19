@echo off
rem Grades C:\workspace\exports\project. Writes C:\logs\verifier\reward.json, reward.txt, status.json and C:\logs\artifacts\.
rem Exit code 2 and no reward files means the PC, Unreal or the checker failed: never a score.
setlocal
if not defined VERIFIER_LOGS set "VERIFIER_LOGS=C:\logs\verifier"
if not defined GRADER_ARTIFACTS set "GRADER_ARTIFACTS=C:\logs\artifacts"
if not exist "%VERIFIER_LOGS%" mkdir "%VERIFIER_LOGS%"
if not exist "%GRADER_ARTIFACTS%" mkdir "%GRADER_ARTIFACTS%"
for %%F in (reward.json reward.txt score.json status.json) do (
  if exist "%VERIFIER_LOGS%\%%F" del /f /q "%VERIFIER_LOGS%\%%F"
  if exist "%VERIFIER_LOGS%\%%F" (
    echo Failed to remove stale %VERIFIER_LOGS%\%%F
    exit /b 2
  )
)
if exist "%GRADER_ARTIFACTS%\score.json" del /f /q "%GRADER_ARTIFACTS%\score.json"
if exist "%GRADER_ARTIFACTS%\score.json" (
  echo Failed to remove stale %GRADER_ARTIFACTS%\score.json
  exit /b 2
)
if not exist "%~dp0python\python.exe" (
  echo tests\python\python.exe is missing
  exit /b 2
)
"%~dp0python\python.exe" -I -X utf8 "%~dp0grader\grade.py" %* > "%GRADER_ARTIFACTS%\run.log" 2>&1
set "RC=%ERRORLEVEL%"
type "%GRADER_ARTIFACTS%\run.log"
if "%RC%"=="0" if exist "%VERIFIER_LOGS%\reward.json" if exist "%VERIFIER_LOGS%\reward.txt" if exist "%VERIFIER_LOGS%\status.json" exit /b 0
for %%F in (reward.json reward.txt score.json status.json) do (
  if exist "%VERIFIER_LOGS%\%%F" del /f /q "%VERIFIER_LOGS%\%%F"
  if exist "%VERIFIER_LOGS%\%%F" (
    echo Failed to clean %VERIFIER_LOGS%\%%F after non-zero exit
    exit /b 2
  )
)
if exist "%GRADER_ARTIFACTS%\score.json" del /f /q "%GRADER_ARTIFACTS%\score.json"
if exist "%GRADER_ARTIFACTS%\score.json" (
  echo Failed to clean %GRADER_ARTIFACTS%\score.json after non-zero exit
  exit /b 2
)
exit /b 2
