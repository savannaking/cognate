# Runs Liquibase against the tree database, in Docker (no Java needed here).
#
#   db\lb.ps1 status --verbose      changesets not yet applied
#   db\lb.ps1 update                apply them
#   db\lb.ps1 history               what has been applied, and when
#
# Liquibase runs in a container that shares the database container's network, with this
# folder mounted as its working directory (so liquibase.properties and changelog.yaml are
# found). -Container picks another Postgres container (check-drift.ps1 uses a scratch one).
[CmdletBinding(PositionalBinding = $false)]
param(
    [string]$Container = 'cognate-db',
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$LiquibaseArgs
)
# Native commands' stderr must not stop the script (PowerShell 5.1); exit codes are checked.
$ErrorActionPreference = 'Continue'
$image = 'cognate-liquibase:5.0.5'

docker image inspect $image *> $null
if ($LASTEXITCODE -ne 0) {
    docker build -q -t $image $PSScriptRoot | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "could not build $image" }
}

# Liquibase creates its tables but not the schema they go in.
docker exec $Container psql -U tree -d tree -qc 'SET client_min_messages = warning; CREATE SCHEMA IF NOT EXISTS liquibase' | Out-Null
if ($LASTEXITCODE -ne 0) { throw "is the $Container container running?" }

$dir = (Resolve-Path $PSScriptRoot).Path -replace '\\', '/'
docker run --rm --network "container:$Container" -v "${dir}:/liquibase/changelog" `
    -w /liquibase/changelog $image --defaults-file=liquibase.properties --show-banner=false --log-level=WARNING @LiquibaseArgs
exit $LASTEXITCODE
