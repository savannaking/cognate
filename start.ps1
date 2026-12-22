# Starts the whole stack in Docker (docker-compose.yml) and opens the app:
#   the cognate-db database, any Liquibase changesets not yet applied (db\changes), dna-api
#   and tree-app on http://localhost:3110. Everything keeps running, and restarts with Docker
#   Desktop, until `docker compose down` (the data stays in its volume either way). Only with
#   -Dev can the computer also reach dna-api (http://127.0.0.1:8010) and the database (port 5434).
#
#   powershell -File start.ps1            # rebuild what changed, then start the production app
#   powershell -File start.ps1 -NoBuild   # start the last build
#   powershell -File start.ps1 -Dev       # hot reload: app code changes show up without restarting
#
# dna-api reloads itself when its code changes, in either mode. Logs:
#   docker compose logs -f app      (or api, migrate, db)
param([switch]$NoBuild, [switch]$Dev)

# Native commands' stderr must not stop the script (PowerShell 5.1); exit codes are checked.
$ErrorActionPreference = 'Continue'
$root = $PSScriptRoot
$files = @("-f", (Join-Path $root "docker-compose.yml"))
if ($Dev) { $files += @("-f", (Join-Path $root "docker-compose.dev.yml")) }
# COGNATE_API_PORT / COGNATE_APP_PORT / COGNATE_DB_PORT move the published ports
# (docker-compose.yml reads them).
$apiPort = if ($env:COGNATE_API_PORT) { $env:COGNATE_API_PORT } else { 8010 }
$appPort = if ($env:COGNATE_APP_PORT) { $env:COGNATE_APP_PORT } else { 3110 }

docker info *> $null
if ($LASTEXITCODE -ne 0) { throw "Docker isn't running: start Docker Desktop first." }

$up = @("compose") + $files + @("up", "-d")
if (-not $NoBuild) { $up += "--build" }
Push-Location $root
try {
    & docker @up
    $failed = $LASTEXITCODE
    $migrate = docker compose @files ps -a migrate --format "{{.State}} {{.ExitCode}}" 2>$null
    if ($migrate -match "exited ([1-9]\d*)") {
        $log = (docker compose @files logs --no-log-prefix migrate) -join "`n"
        if ($log -match 'from before 0\.6\.0') {
            throw ("The tree in the Docker volume cognate_pgdata was made by a version of cognate from before 0.6.0, " +
                "and this version can't open it. Nothing in it has been changed. To start with an empty tree, run " +
                "'docker compose down -v' here (that deletes the old tree for good), then start.ps1 again.")
        }
        $log
        throw "A changeset failed to apply (the Liquibase output is above); dna-api and the app weren't started."
    }
    if ($failed) { throw "docker compose up failed (see above)" }

    # The dev server compiles on the first request, so give it time.
    $deadline = (Get-Date).AddMinutes(3)
    do {
        Start-Sleep -Seconds 2
        try { $ok = (Invoke-WebRequest -UseBasicParsing -TimeoutSec 60 "http://localhost:$appPort/").StatusCode -eq 200 }
        catch { $ok = $false }
    } until ($ok -or (Get-Date) -gt $deadline)
    if (-not $ok) {
        docker compose @files logs --tail 30 app
        throw "The app didn't answer on http://localhost:$appPort (its log is above)."
    }
    Write-Host "Running: the app on http://localhost:$appPort$(if ($Dev) { ", dna-api on http://127.0.0.1:$apiPort (hot reload)" })"
    Start-Process "http://localhost:$appPort"
} finally {
    Pop-Location
}
