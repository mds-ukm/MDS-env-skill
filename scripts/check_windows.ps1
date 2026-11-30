<#
  mds-env-setup: Windows readiness check for WSL2. READ-ONLY.
  It changes nothing and installs nothing; it reports what is done and what is left.
  Run in PowerShell (admin not needed):
    powershell -ExecutionPolicy Bypass -File scripts\check_windows.ps1
  Full guide: references\windows-wsl2.md
#>
$ErrorActionPreference = "SilentlyContinue"
$env:WSL_UTF8 = "1"   # make wsl.exe print UTF-8 instead of UTF-16
function Show($ok, $label, $detail) {
  $mark = if ($ok -eq $true) { "[ OK ]" } elseif ($ok -eq $false) { "[TODO]" } else { "[ -- ]" }
  Write-Host ("{0} {1}: {2}" -f $mark, $label, $detail)
}

# 1. Windows version
$os = Get-CimInstance Win32_OperatingSystem
$build = [int]$os.BuildNumber
Show ($build -ge 19041) "Windows build" ("{0} (build {1}); WSL2 needs 19041+" -f $os.Caption, $build)
Show ($build -ge 19044) "GPU + GUI support" "needs build 19044+ (Windows 10 21H2) or Windows 11"

# 2. Virtualization
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$hv = (Get-CimInstance Win32_ComputerSystem).HypervisorPresent
if ($hv) { Show $true "Virtualization" "hypervisor already running" }
else { Show ([bool]$cpu.VirtualizationFirmwareEnabled) "Virtualization" "VT-x/AMD-V enabled in BIOS/UEFI: $($cpu.VirtualizationFirmwareEnabled)" }

# 3. WSL itself
$wsl = Get-Command wsl.exe
if (-not $wsl) { Show $false "WSL" "not found. Step 1 of the guide: wsl --install -d Ubuntu-24.04" }
else {
  $status = (wsl.exe --status) -join " "
  $list = wsl.exe --list --verbose
  if (-not $list -or ($list -join " ") -match "no installed distributions|has no installed") {
    Show $false "WSL distro" "WSL present but no Linux installed. Run: wsl --install -d Ubuntu-24.04"
  } else {
    $rows = $list | Select-Object -Skip 1 | Where-Object { $_.Trim() }
    foreach ($r in $rows) {
      $parts = ($r -replace '^\*', '').Trim() -split '\s+'
      $name = $parts[0]; $ver = $parts[-1]
      Show ($ver -eq "2") "Distro $name" ("WSL version {0}{1}" -f $ver, $(if ($ver -ne "2") { " -> run: wsl --set-version $name 2" } else { "" }))
    }
  }
  Show ($status -match "Default Version: 2") "Default WSL version" ("{0}" -f $(if ($status -match "Default Version: 2") {"2"} else {"not 2 -> run: wsl --set-default-version 2"}))
}

# 4. NVIDIA driver (Windows side; this one driver also serves WSL)
$smi = Get-Command nvidia-smi.exe
if ($smi) {
  $drv = (nvidia-smi.exe --query-gpu=name,driver_version --format=csv,noheader) -join "; "
  $cuda = ((nvidia-smi.exe) -join " ") -replace '.*CUDA Version:\s*([\d.]+).*', '$1'
  $okCuda = $false; try { $okCuda = [version]$cuda -ge [version]"12.9" } catch {}
  Show $okCuda "NVIDIA driver" ("{0}, CUDA {1} (GPU GROMACS needs 12.9+)" -f $drv, $cuda)
} else { Show $null "NVIDIA GPU" "none found; GROMACS will use the CPU build (fine)" }

# 5. .wslconfig
$cfg = Join-Path $env:USERPROFILE ".wslconfig"
if (Test-Path $cfg) { Show $true ".wslconfig" ((Get-Content $cfg | Where-Object { $_ -match '^(memory|processors)' }) -join ", ") }
else { Show $null ".wslconfig" "not set; WSL uses up to half your RAM (step 4 of the guide is optional)" }

Write-Host ""
Write-Host "Next: follow references\windows-wsl2.md, then run the skill inside Ubuntu from your Linux home folder (~), not /mnt/c."
