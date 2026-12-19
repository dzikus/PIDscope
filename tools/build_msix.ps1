# The Microsoft Store package, dist\pidscope.msix, from the Windows program tools/build_exe_windows.sh made
# (dist\pidscope-windows\, unzipped): packaging\msix's manifest and images go in beside pidscope.exe, resources.pri
# says which image is for which scale, MakeAppx packs the folder. On Windows, with the Windows SDK (CI's runner has
# it). Unsigned: the Store signs what it publishes, under the identity the manifest names.
#   tools\build_msix.ps1 -Version 26.12.2
param(
    [Parameter(Mandatory)][string]$Version,
    [string]$Dir = 'dist\pidscope-windows',
    [string]$Out = 'dist\pidscope.msix'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
# a package version is four numbers and the Store wants the last one 0: no rc packages
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "version ${Version}: three numbers, as in the tag v26.12.2" }
$bin = (Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\10.*\x64\makeappx.exe" |
    Sort-Object { [version]$_.Directory.Parent.Name } | Select-Object -Last 1).DirectoryName
if (-not $bin) { throw 'no makeappx.exe: the Windows SDK is not installed' }

$m = (Get-Content -Raw "$root\packaging\msix\AppxManifest.xml").Replace('@VERSION@', "$Version.0")
Set-Content -NoNewline -Encoding utf8 "$Dir\AppxManifest.xml" $m
Copy-Item -Recurse -Force "$root\packaging\msix\assets" "$Dir\assets"

# resources.pri made from the images and the manifest alone: over the whole folder MakePri would index every one of
# the program's files as a resource
$pri = Join-Path ([IO.Path]::GetTempPath()) "pidscope-pri-$PID"
New-Item -ItemType Directory -Force "$pri\assets" | Out-Null
Copy-Item "$Dir\AppxManifest.xml" $pri
Copy-Item "$Dir\assets\*" "$pri\assets"
& "$bin\makepri.exe" createconfig /cf "$pri\priconfig.xml" /dq en-US /pv 10.0.0 /o
if ($LASTEXITCODE) { throw 'makepri createconfig' }
& "$bin\makepri.exe" new /pr $pri /cf "$pri\priconfig.xml" /mn "$pri\AppxManifest.xml" /of "$Dir\resources.pri" /o
if ($LASTEXITCODE) { throw 'makepri new' }
Remove-Item -Recurse -Force $pri

& "$bin\makeappx.exe" pack /d $Dir /p $Out /o
if ($LASTEXITCODE) { throw 'makeappx pack' }
Get-Item $Out | Format-Table Name, Length
