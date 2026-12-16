# Delivers the finished game where the task asks for it.
param([string] $Export = 'C:\workspace\exports\project')
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (Test-Path $Export) { Remove-Item -Recurse -Force $Export }
New-Item -ItemType Directory -Force $Export | Out-Null
& robocopy "$here\project" $Export /E /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "copying the finished game failed: $LASTEXITCODE" }
if (-not (Test-Path "$Export\UEGame.uproject")) { throw 'UEGame.uproject is missing from solution\project' }
"delivered $Export\UEGame.uproject"
exit 0
