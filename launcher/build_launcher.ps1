$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Py = Join-Path $Root ".venv\Scripts\python.exe"
$IconScript = Join-Path $PSScriptRoot "generate_icon.py"
$IconFile = Join-Path $PSScriptRoot "nyx.ico"
$SrcFile = Join-Path $PSScriptRoot "NyxLauncher.cs"
$OutExe = Join-Path $Root "NYX.exe"
$Csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"

if (-not (Test-Path $Csc)) {
    throw "C# compiler not found at $Csc"
}

& $Py $IconScript
if ($LASTEXITCODE -ne 0) { throw "Icon generation failed" }

& $Csc `
    /nologo `
    /target:winexe `
    /platform:x64 `
    /optimize+ `
    /win32icon:$IconFile `
    /out:$OutExe `
    /r:System.dll `
    /r:System.Core.dll `
    /r:System.Drawing.dll `
    /r:System.Windows.Forms.dll `
    /r:System.Web.Extensions.dll `
    $SrcFile

if ($LASTEXITCODE -ne 0) { throw "Compilation of NYX.exe failed" }

Write-Host "Built $OutExe ($((Get-Item $OutExe).Length) bytes)"
