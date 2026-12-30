# Runs elevated, once per testing session. Records Windows' own frame events (DXGI Present) with logman.
# It only reacts to the files go_<digits>.txt and stop.txt / quit.txt in the frames folder; their contents are never read.
param([double]$Hours = 6)
$dir = Join-Path $PSScriptRoot 'bench_results\frames'; $log = "$dir\session.log"; $n = 'SkyrimFrames'
Get-ChildItem $dir -Filter *.txt | Remove-Item; "start $(Get-Date)" | Set-Content $log
logman stop $n -ets 2>&1 | Out-Null
'ok' | Set-Content "$dir\ready.flag"; $end = (Get-Date).AddHours($Hours)
while ((Get-Date) -lt $end -and -not (Test-Path "$dir\quit.txt")) {
  $go = Get-ChildItem $dir -Filter 'go_*.txt' | Select-Object -First 1
  if ($go -and $go.BaseName -match '^go_(\d+)$') {
    $etl = "$dir\$($Matches[1]).etl"; Remove-Item $go.FullName
    $r = logman start $n -ets -p '{CA11C036-0102-4A2D-A6AD-F03CFED5D3C9}' 0x2 4 -o $etl -bs 64 -nb 32 64 -ct perf 2>&1
    "$etl start: $LASTEXITCODE $r" | Add-Content $log; 'on' | Set-Content "$dir\on.flag"
    while ((Get-Date) -lt $end -and -not (Test-Path "$dir\stop.txt")) { Start-Sleep -Milliseconds 200 }
    $r = logman stop $n -ets 2>&1; "stop: $LASTEXITCODE $r" | Add-Content $log
    Remove-Item "$dir\stop.txt","$dir\on.flag" -ErrorAction SilentlyContinue
  }
  Start-Sleep -Milliseconds 200
}
Remove-Item "$dir\ready.flag" -ErrorAction SilentlyContinue; "end $(Get-Date)" | Add-Content $log
