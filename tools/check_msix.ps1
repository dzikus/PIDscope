# dist\pidscope.msix installed the way Windows installs a Store package, then run: signed here with a throwaway
# certificate the machine is told to trust (the Store signs the real one), so on a machine of its own, as CI's
# runner. The CLI through its alias, the engine inside the package, then the window for 20 s; removed after.
#   tools\check_msix.ps1 [-Msix dist\pidscope.msix]
param([string]$Msix = 'dist\pidscope.msix')
$ErrorActionPreference = 'Stop'
# the certificate's subject must be the manifest's Publisher
$id = ([xml](Get-Content -Raw "$(Split-Path -Parent $PSScriptRoot)\packaging\msix\AppxManifest.xml")).Package.Identity
$Name = $id.Name
$Publisher = $id.Publisher
$bin = (Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\10.*\x64\signtool.exe" |
    Sort-Object { [version]$_.Directory.Parent.Name } | Select-Object -Last 1).DirectoryName
$tmp = Join-Path ([IO.Path]::GetTempPath()) "pidscope-msix-$PID"
New-Item -ItemType Directory -Force $tmp | Out-Null

$cert = New-SelfSignedCertificate -Type Custom -Subject $Publisher -KeyUsage DigitalSignature `
    -CertStoreLocation Cert:\CurrentUser\My -TextExtension @('2.5.29.37={text}1.3.6.1.5.5.7.3.3', '2.5.29.19={text}')
Export-Certificate -Cert $cert -FilePath "$tmp\test.cer" | Out-Null
Import-Certificate -FilePath "$tmp\test.cer" -CertStoreLocation Cert:\LocalMachine\TrustedPeople | Out-Null
Copy-Item $Msix "$tmp\pidscope.msix"
& "$bin\signtool.exe" sign /fd SHA256 /sha1 $cert.Thumbprint "$tmp\pidscope.msix"
if ($LASTEXITCODE) { throw 'signtool sign' }

Add-AppxPackage "$tmp\pidscope.msix"
$pkg = Get-AppxPackage -Name $Name
"installed: $($pkg.PackageFullName)"
try {
    $alias = "$env:LOCALAPPDATA\Microsoft\WindowsApps\pidscope.exe"
    & $alias -h
    if ($LASTEXITCODE) { throw "pidscope -h: exit $LASTEXITCODE" }
    $engine = Join-Path $pkg.InstallLocation 'pidscope-engine\pidscope-engine.exe'
    if (Test-Path $engine) {
        $out = "$env:PUBLIC\pidscope-engine-$PID.txt"
        $app = (Get-AppxPackageManifest $pkg).Package.Applications.Application.Id
        Invoke-CommandInDesktopPackage -PackageFamilyName $pkg.PackageFamilyName -AppId $app -PreventBreakaway `
            -Command cmd.exe -Args "/c `"`"$engine`" version > `"$out`" 2>&1`""
        for ($i = 0; $i -lt 60 -and -not ((Test-Path $out) -and (Get-Item $out).Length); $i++) { Start-Sleep 1 }
        $v = if (Test-Path $out) { "$(Get-Content -Raw $out)".Trim() }
        Remove-Item -Force -ErrorAction SilentlyContinue $out
        if ($v -notmatch 'advisor_version') { throw "pidscope-engine version: $v" }
        "engine: $v"
    } else { 'engine: not in the package' }
    # the window: Qt's plugins found inside the package, no crash in its first seconds
    $p = Start-Process $alias -PassThru
    Start-Sleep 20
    if ($p.HasExited) { throw "the window closed by itself: exit $($p.ExitCode)" }
    'window: running after 20 s'
    Get-Process pidscope -ErrorAction SilentlyContinue | Stop-Process -Force
} finally {
    Remove-AppxPackage $pkg.PackageFullName
    Remove-Item -Recurse -Force $tmp
}
