@echo off
rem Starts the LiteLLM proxy (port 4000) with the settings it needs, read from the backend .env (one folder up).
rem   start_litellm.bat          start the proxy
rem   start_litellm.bat check    only show which settings were found (no values), do not start
setlocal EnableDelayedExpansion
cd /d "%~dp0"

if not exist "..\.env" (
  echo .env not found in the backend folder
  exit /b 1
)

rem Read the settings the proxy needs from .env (names on the left of = are .env names).
for /f "usebackq eol=# tokens=1,* delims==" %%a in ("..\.env") do (
  set "name=%%a"
  set "value=%%b"
  call :trim name
  call :trim value
  if /i "!name!"=="LITELLM_API_KEY" set "LITELLM_MASTER_KEY=!value!"
  if /i "!name!"=="ANTHROPIC_API_KEY" set "ANTHROPIC_API_KEY=!value!"
  if /i "!name!"=="DOMO_BASE_URL" set "DOMO_BASE_URL=!value!"
  if /i "!name!"=="DOMO_API_KEY" set "DOMO_API_KEY=!value!"
  if /i "!name!"=="DOMO_MODEL" set "DOMO_MODEL=!value!"
  if /i "!name!"=="MICROSOFT_MCP_URL" set "MICROSOFT_MCP_URL=!value!"
)

rem No Anthropic key yet: a placeholder lets the proxy start. Sonnet and Haiku then fail and Domo answers.
if not defined ANTHROPIC_API_KEY (
  set "ANTHROPIC_API_KEY=placeholder-not-a-real-key"
  echo ANTHROPIC_API_KEY not in .env: using a placeholder, Claude calls will fail and fall back to Domo.
)

rem C: can be full; keep uv's temporary files on E: when that folder exists.
if exist "E:\dev-cache\tmp" (
  set "TEMP=E:\dev-cache\tmp"
  set "TMP=E:\dev-cache\tmp"
)
set "PYTHONUTF8=1"

set "MISSING="
for %%v in (LITELLM_MASTER_KEY DOMO_BASE_URL DOMO_API_KEY DOMO_MODEL MICROSOFT_MCP_URL) do if not defined %%v set "MISSING=!MISSING! %%v"
if defined MISSING (
  echo Missing in .env:%MISSING%
  exit /b 1
)

if /i "%~1"=="check" (
  echo Found: LITELLM_MASTER_KEY DOMO_BASE_URL DOMO_API_KEY DOMO_MODEL ^(values not shown^)
  if defined ANTHROPIC_API_KEY echo ANTHROPIC_API_KEY is set
  exit /b 0
)

echo Starting LiteLLM on http://localhost:4000 ...
uvx --from "litellm[proxy]==1.112.1" --with prometheus_client litellm --config litellm_config.yaml --port 4000
exit /b 0

:trim
rem Remove spaces at both ends of the variable named in %1.
for /f "tokens=* delims= " %%t in ("!%1!") do set "%1=%%t"
:trimend
if defined %1 if "!%1:~-1!"==" " (
  set "%1=!%1:~0,-1!"
  goto trimend
)
exit /b 0
