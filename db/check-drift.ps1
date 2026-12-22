# Is the live database what the changelog says it should be?
#
# Builds a scratch database from db/changes/ in a throwaway Postgres container, dumps the
# schema of both, and lists every object that differs: something in the live database that
# no changeset made (a change made by hand) or a changeset the live database doesn't have.
# No output beyond "No drift." means they match. Data is never compared.
#
#   db\check-drift.ps1
param([string]$Live = 'cognate-db')
# Native commands' stderr must not stop the script (PowerShell 5.1); exit codes are checked.
$ErrorActionPreference = 'Continue'
$scratch = 'cognate-drift-scratch'

function Get-SchemaObjects([string]$container) {
    # One entry per object, keyed by pg_dump's "-- Name: ...; Type: ..." header.
    $dump = docker exec $container pg_dump -U tree -d tree --schema-only --no-owner `
        --no-privileges --exclude-schema=liquibase
    if ($LASTEXITCODE -ne 0) { throw "pg_dump failed on $container" }
    $text = ($dump -join "`n") -replace "`r", ''
    $parts = [regex]::Split($text, '\n--\n-- (Name: [^\n]*)\n--\n')
    $objs = @()
    for ($i = 1; $i -lt $parts.Count; $i += 2) {
        $body = (($parts[$i + 1] -split "`n") | Where-Object { $_ -notmatch '^\\' }) -join "`n"
        $body = ($body -split "`n" | ForEach-Object { $_.TrimEnd() }) -join "`n"
        $head = $parts[$i] -replace '; Owner: -$', ''
        $objs += "-- $head`n$($body.Trim())"
    }
    return $objs
}

docker rm -f $scratch *> $null
docker run -d --name $scratch -e POSTGRES_USER=tree -e POSTGRES_PASSWORD=x -e POSTGRES_DB=tree `
    postgres:17 | Out-Null
try {
    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        # On first start the image runs a socket-only server to create the database, then
        # restarts; TCP answering means the real server is up.
        docker exec $scratch pg_isready -q -h 127.0.0.1 -U tree -d tree *> $null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep 1
    }
    if (-not $ready) { throw 'scratch Postgres did not start' }

    $out = & "$PSScriptRoot\lb.ps1" -Container $scratch update 2>&1
    if ($LASTEXITCODE -ne 0) { $out | Out-String; throw 'the changelog did not apply to an empty database' }

    [string[]]$built = @(Get-SchemaObjects $scratch)
    [string[]]$live = @(Get-SchemaObjects $Live)
    $diff = Compare-Object $built $live -CaseSensitive
    if (-not $diff) { 'No drift.'; exit 0 }

    $onlyLive = $diff | Where-Object SideIndicator -eq '=>' | ForEach-Object InputObject
    $onlyBuilt = $diff | Where-Object SideIndicator -eq '<=' | ForEach-Object InputObject
    if ($onlyLive) { "==== In the live database, not made by any changeset ====`n"; $onlyLive | ForEach-Object { "$_`n" } }
    if ($onlyBuilt) { "==== In the changelog, not (or not like this) in the live database ====`n"; $onlyBuilt | ForEach-Object { "$_`n" } }
    'Also run db\lb.ps1 status: a changeset not yet applied shows up here too.'
    exit 1
} finally {
    docker rm -f $scratch *> $null
}
