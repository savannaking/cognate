# EXPLORATORY: how the bundled Postgres behaves inside the package, for an ordinary user.
param([string]$Who)
$ProgressPreference = 'SilentlyContinue'
$d = "C:\t\$Who"; New-Item -ItemType Directory -Force $d | Out-Null
Start-Transcript "$d\transcript.txt" | Out-Null
whoami; "session $((Get-Process -Id $PID).SessionId)"; whoami /groups | Select-String 'Admin|Mandatory'
try { Add-AppxPackage C:\t\cognate.appx -ErrorAction Stop; 'installed' } catch { "install: $_" }
$p = Get-AppxPackage cognate.placeholder; "$($p.PackageFamilyName) $($p.InstallLocation)"
$pg = "$($p.InstallLocation)\app\resources\payload\postgres\bin"
icacls "$pg\postgres.exe"
function InPackage($name, $lines) {
  # a .cmd file run inside the package's context, as the app's own child programs are
  "== $name"
  $f = "$d\$name.cmd"; Set-Content $f (@('@echo off') + $lines + "echo done>$d\$name.done") -Encoding ascii
  try { Invoke-CommandInDesktopPackage -PackageFamilyName $p.PackageFamilyName -AppId cognate -Command "$env:SystemRoot\System32\cmd.exe" -Args "/c `"$f`" > `"$d\$name.log`" 2>&1" -PreventBreakaway -ErrorAction Stop } catch { "invoke: $_" }
  for ($i = 0; $i -lt 40 -and -not (Test-Path "$d\$name.done"); $i++) { Start-Sleep 1 }
  if (Test-Path "$d\$name.log") { Get-Content "$d\$name.log" -Tail 40 }
}
InPackage 'initdb-as-now' @("`"$pg\initdb.exe`" -D $d\db1 -U tree -A trust -E UTF8 --locale=C")
InPackage 'initdb-unrestricted' @('set PG_RESTRICT_EXEC=1', "`"$pg\initdb.exe`" -D $d\db2 -U tree -A trust -E UTF8 --locale=C")
if (Test-Path "$d\db2\PG_VERSION") {
  InPackage 'pg_ctl-start' @("`"$pg\pg_ctl.exe`" start -w -t 15 -D $d\db2 -l $d\ctl-server.log -o `"-p 5599`"")
  if (Test-Path "$d\ctl-server.log") { Get-Content "$d\ctl-server.log" -Tail 15 }
  InPackage 'pg_ctl-stop' @("`"$pg\pg_ctl.exe`" stop -w -t 15 -m fast -D $d\db2")
  InPackage 'direct-start' @("start `"`" /b `"$pg\postgres.exe`" -D $d\db2 -p 5598 1>$d\direct-server.log 2>&1", "ping -n 8 127.0.0.1 >nul", "`"$pg\..\..\python\python.exe`" -c `"import psycopg;print(psycopg.connect('postgresql://tree@127.0.0.1:5598/postgres').execute('select 1, version()').fetchone())`"", "`"$pg\pg_ctl.exe`" stop -w -t 15 -m fast -D $d\db2")
  if (Test-Path "$d\direct-server.log") { Get-Content "$d\direct-server.log" -Tail 15 }
}
'== the app itself'
try { Invoke-CommandInDesktopPackage -PackageFamilyName $p.PackageFamilyName -AppId cognate -Command "$($p.InstallLocation)\app\cognate.exe" -ErrorAction Stop } catch { "invoke: $_" }
Start-Sleep 25
Get-Process cognate* | ForEach-Object { "$($_.Id) $($_.ProcessName) $($_.MainWindowTitle)" }
Get-ChildItem "$env:USERPROFILE\cognate-data" -ErrorAction SilentlyContinue | ForEach-Object Name
Get-Content "$env:USERPROFILE\cognate-data\logs\initdb.log" -ErrorAction SilentlyContinue
Get-Process cognate* | Stop-Process -Force
Stop-Transcript | Out-Null
'done' | Set-Content "$d\all.done"
