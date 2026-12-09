# Starts the project's own MongoDB server with config/mongod.cfg, in the background.
# Programmer: Michael Soto | Date: November 25, 2026 | Version: 2.5.3
# Intent: one command gives a developer the same locked-down server the tests and CI use.
# Decision: the newest mongod.exe under Program Files is found automatically, and the data folder
# defaults to a folder outside the repository and outside OneDrive, because a synced folder can
# lock database files while MongoDB is writing them. Stop the server with
# `python -m grazioso.admin stop`, which shuts it down cleanly.
# Both settings can be passed on the command line; the defaults suit this laptop.
param(
    [string]$DataPath = (Join-Path $HOME 'Dev\mongo-data\grazioso'),
    [string]$Mongod = ''
)
# Stop at the first error, and find the repository from this script's own folder.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
# Without -Mongod, pick the highest MongoDB version installed under Program Files.
if (-not $Mongod) {
    $found = Get-ChildItem 'C:\Program Files\MongoDB\Server\*\bin\mongod.exe' -ErrorAction SilentlyContinue |
        Sort-Object { [version]($_.Directory.Parent.Name + '.0') } -Descending | Select-Object -First 1
    if (-not $found) { throw 'mongod.exe was not found. Install MongoDB Community Server or pass -Mongod.' }
    $Mongod = $found.FullName
}
# Make the data folder if it is missing.
New-Item -ItemType Directory -Force $DataPath | Out-Null
# If something already listens on 27018, assume it is this server and leave it alone.
$listening = Get-NetTCPConnection -State Listen -LocalPort 27018 -ErrorAction SilentlyContinue
if ($listening) {
    Write-Output "A server is already listening on port 27018 (process $($listening[0].OwningProcess))."
    return
}
# Start mongod hidden, with the project's config file and the data and log paths quoted.
$arguments = @('--config', "`"$repo\config\mongod.cfg`"", '--dbpath', "`"$DataPath`"", '--logpath', "`"$DataPath\mongod.log`"")
$process = Start-Process -FilePath $Mongod -ArgumentList $arguments -WindowStyle Hidden -PassThru
# Check every half second for up to 15 seconds; stop early if the process has already exited.
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 500
    if (Get-NetTCPConnection -State Listen -LocalPort 27018 -ErrorAction SilentlyContinue) {
        Write-Output "MongoDB is running on 127.0.0.1:27018 (process $($process.Id)). Data: $DataPath"
        return
    }
    if ($process.HasExited) { break }
}
# It never started listening: point to the log, which says why.
throw "MongoDB did not start. See $DataPath\mongod.log"
