@echo off
rem Grades C:\workspace\exports\project. Writes C:\logs\verifier\reward.json, reward.txt, status.json and C:\logs\artifacts\.
rem Exit code 2 and no reward files means the PC, Unreal or the checker failed: never a score.
setlocal
if not defined VERIFIER_LOGS set "VERIFIER_LOGS=C:\logs\verifier"
if not defined GRADER_ARTIFACTS set "GRADER_ARTIFACTS=C:\logs\artifacts"
if not exist "%VERIFIER_LOGS%" mkdir "%VERIFIER_LOGS%"
if not exist "%GRADER_ARTIFACTS%" mkdir "%GRADER_ARTIFACTS%"
if "%HARBOR_STAGE_C_BROKER%"=="1" if not defined HARBOR_JUDGE_REQUESTS_PATH set "HARBOR_JUDGE_REQUESTS_PATH=%VERIFIER_LOGS%\judge_requests.json"
if exist "%VERIFIER_LOGS%\reward.json" del /f /q "%VERIFIER_LOGS%\reward.json"
if exist "%VERIFIER_LOGS%\reward.txt" del /f /q "%VERIFIER_LOGS%\reward.txt"
if exist "%VERIFIER_LOGS%\score.json" del /f /q "%VERIFIER_LOGS%\score.json"
if exist "%VERIFIER_LOGS%\status.json" del /f /q "%VERIFIER_LOGS%\status.json"
if exist "%GRADER_ARTIFACTS%\score.json" del /f /q "%GRADER_ARTIFACTS%\score.json"
if exist "%VERIFIER_LOGS%\judge_requests.json" del /f /q "%VERIFIER_LOGS%\judge_requests.json"
for %%F in (reward.json reward.txt score.json status.json judge_requests.json) do if exist "%VERIFIER_LOGS%\%%F" exit /b 2
if exist "%GRADER_ARTIFACTS%\score.json" exit /b 2
if defined HARBOR_JUDGE_REQUESTS_PATH if /i not "%HARBOR_JUDGE_REQUESTS_PATH%"=="%VERIFIER_LOGS%\judge_requests.json" exit /b 2
"%~dp0python\python.exe" -I -X utf8 "%~dp0grader\grade.py" %* > "%GRADER_ARTIFACTS%\run.log" 2>&1
set "RC=%ERRORLEVEL%"
type "%GRADER_ARTIFACTS%\run.log"
if not "%RC%"=="0" goto failed
if defined HARBOR_JUDGE_REQUESTS_PATH if exist "%HARBOR_JUDGE_REQUESTS_PATH%" if exist "%VERIFIER_LOGS%\status.json" if not exist "%VERIFIER_LOGS%\reward.json" if not exist "%VERIFIER_LOGS%\reward.txt" exit /b 0
if not exist "%VERIFIER_LOGS%\judge_requests.json" if exist "%VERIFIER_LOGS%\reward.json" if exist "%VERIFIER_LOGS%\reward.txt" if exist "%VERIFIER_LOGS%\status.json" exit /b 0
set "RC=2"
:failed
if exist "%VERIFIER_LOGS%\reward.json" del /f /q "%VERIFIER_LOGS%\reward.json"
if exist "%VERIFIER_LOGS%\reward.txt" del /f /q "%VERIFIER_LOGS%\reward.txt"
if exist "%VERIFIER_LOGS%\score.json" del /f /q "%VERIFIER_LOGS%\score.json"
if exist "%VERIFIER_LOGS%\status.json" del /f /q "%VERIFIER_LOGS%\status.json"
if exist "%GRADER_ARTIFACTS%\score.json" del /f /q "%GRADER_ARTIFACTS%\score.json"
if exist "%VERIFIER_LOGS%\judge_requests.json" del /f /q "%VERIFIER_LOGS%\judge_requests.json"
for %%F in (reward.json reward.txt score.json status.json judge_requests.json) do (
  if exist "%VERIFIER_LOGS%\%%F" echo Failed to clean "%VERIFIER_LOGS%\%%F" 1>&2
)
if exist "%GRADER_ARTIFACTS%\score.json" echo Failed to clean "%GRADER_ARTIFACTS%\score.json" 1>&2
exit /b %RC%
