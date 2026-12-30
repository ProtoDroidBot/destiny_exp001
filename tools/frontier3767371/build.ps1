param([string]$Baseline = "$PSScriptRoot/../../../build/frontier-3767371")
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot/../..").Path
$out = "$root/build/frontier3767371/Release"
$inc = (Resolve-Path "$Baseline/packages/x64-windows-145-release/include/python3.12").Path
$libs = (Resolve-Path "$Baseline/stock-sdk/lib").Path
$shaderCompiler = (Resolve-Path "$Baseline/vs/engine/shadercompiler/Release/ShaderCompiler.exe").Path
$shaderIncludes = (Resolve-Path "$Baseline/portal/trinity/shaders/include").Path
$vs = 'C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools'
$vars = & $env:ComSpec /d /s /c "call `"$vs\Common7\Tools\VsDevCmd.bat`" -no_logo -arch=x64 -host_arch=x64 -vcvars_ver=14.51 -winsdk=10.0.26100.0 >nul && set"
if ($LASTEXITCODE) { throw 'Cannot initialize VS 2026' }
foreach ($line in $vars) {
    if ($line -match '^([^=]+)=(.*)$') { [Environment]::SetEnvironmentVariable($Matches[1],$Matches[2],'Process') }
}
if ($env:VCToolsVersion -notlike '14.51.*' -or $env:VSCMD_ARG_TGT_ARCH -ne 'x64') { throw 'Wrong compiler or architecture' }
New-Item -ItemType Directory -Force $out | Out-Null
Push-Location $out
try {
    & cl.exe /nologo /std:c++17 /O2 /MD /DNDEBUG /DNOMINMAX /EHsc /W4 /LD "/I$inc" "$root/src/frontier3767371/PortalModule.cpp" /link "/LIBPATH:$libs" /OUT:_frontier_portal.pyd /MACHINE:X64 /INCREMENTAL:NO
    if ($LASTEXITCODE) { throw 'Portal build failed' }
    $scripts = @('frontier_portal.py','frontier_system_portal.py','frontier_portal_input.py')
    foreach ($script in $scripts) {
        Copy-Item -LiteralPath "$root/python/$script" -Destination $out -Force
    }
    $hashes = [ordered]@{}
    foreach ($name in (@('_frontier_portal.pyd') + $scripts)) {
        $hashes[$name] = (Get-FileHash -LiteralPath $name).Hash.ToLowerInvariant()
    }
    foreach ($api in 'dx11', 'dx12') {
        $platform = if ($api -eq 'dx11') { 2 } else { 6 }
        $folder = "res/graphics/effect.$api/managed/space/system"
        New-Item -ItemType Directory -Force $folder | Out-Null
        foreach ($tier in @(@('hi',4), @('lo',3), @('depth',5))) {
            $name = "$folder/portalsplit.sm_$($tier[0])"
            & $shaderCompiler /single /O3 /I $shaderIncludes /define SHADERMODEL $tier[1] /define PLATFORM $platform "$PSScriptRoot/PortalSplit.fx" $name
            if ($LASTEXITCODE) { throw "Portal split shader build failed: $name" }
            $hashes[$name] = (Get-FileHash -LiteralPath $name).Hash.ToLowerInvariant()
        }
    }
    $hashes | ConvertTo-Json | Set-Content -Encoding utf8NoBOM sha256.json
    Get-Content sha256.json
} finally { Pop-Location }
