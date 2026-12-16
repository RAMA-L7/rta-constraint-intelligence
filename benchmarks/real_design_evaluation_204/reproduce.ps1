<#
.SYNOPSIS
  Re-runs the real-design evaluation recorded in this folder.
  Requires: rta-constraint-intelligence 2.0.4 (or newer) on PATH, PowerShell 5+.
#>
param(
  [string]$Rta = "rta",
  [string]$WorkDir = (Join-Path $PSScriptRoot "work")
)

$ErrorActionPreference = "Stop"
$base = "https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD-flow-scripts/master/flow/designs"
$designs = @{
  dynamic_node = @{ top = "dynamic_node_top_wrap"; src = @("dynamic_node.pickle.v") }
  tpu          = @{ top = "tpu";                   src = @("tpu.sv", "tpu_array.sv", "tpu_pe.sv") }
  tinyRocket   = @{ top = "RocketTile";             src = @("AsyncResetReg.v", "ClockDivider2.v", "ClockDivider3.v", "freechips.rocketchip.system.TinyConfig.v", "plusarg_reader.v") }
  jpeg         = @{ top = "jpeg_encoder";          src = @("dct.v", "dct_mac.v", "dctu.v", "dctub.v", "div_su.v", "div_uu.v", "fdct.v", "jpeg_encoder.v", "jpeg_qnr.v", "jpeg_rle.v", "jpeg_rle1.v", "jpeg_rzs.v", "zigzag.v") }
}

New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
& $Rta --version

foreach ($d in $designs.Keys) {
  $dir = Join-Path $WorkDir $d
  New-Item -ItemType Directory -Force -Path (Join-Path $dir "rtl"), (Join-Path $dir "out") | Out-Null
  Invoke-WebRequest -UseBasicParsing "$base/nangate45/$d/constraint.sdc" -OutFile (Join-Path $dir "constraint.sdc")
  foreach ($f in $designs[$d].src) {
    Invoke-WebRequest -UseBasicParsing "$base/src/$d/$f" -OutFile (Join-Path $dir "rtl\$f")
  }
  $top = $designs[$d].top
  $rtl = (Get-ChildItem (Join-Path $dir "rtl") -File | Select-Object -First 1).FullName
  Push-Location $dir
  try {
    "==== $d : rta check ===="
    & $Rta check constraint.sdc
    "exit=$LASTEXITCODE"
    "==== $d : rta check --netlist ===="
    & $Rta check constraint.sdc --netlist $rtl --top $top
    "exit=$LASTEXITCODE"

    $fileset = @{ source_files = $designs[$d].src | ForEach-Object { "rtl/$_" }; top_module = $top } | ConvertTo-Json -Depth 5
    [IO.File]::WriteAllText((Join-Path $dir "fileset.json"), $fileset, (New-Object System.Text.UTF8Encoding($false)))

    "==== $d : rta budget init-from-rtl --pad-block --sdc ===="
    & $Rta budget init-from-rtl --rtl-fileset fileset.json --pad-block --sdc constraint.sdc -o manifest.json
    "exit=$LASTEXITCODE"
    if ($LASTEXITCODE -eq 0) {
      & $Rta budget --manifest manifest.json --generate-sdcs out\sdcs --per-scenario | Out-Null
      "==== $d : rta budget ===="
      & $Rta budget --manifest out\sdcs\budget_manifest.json --require-scenarios standard
      "exit=$LASTEXITCODE"
    }
  } finally { Pop-Location }
}
