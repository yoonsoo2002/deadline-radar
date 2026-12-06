# Replace the running container with the new image and check /health.
# If the new version is not healthy in time, put the previous image back.
# Data lives in the Docker volume (deadline-radar_radar-data), so it survives the swap.
param(
    [Parameter(Mandatory = $true)][string]$Image,
    [Parameter(Mandatory = $true)][string]$ExpectedVersion,
    [string]$Port = "9090",
    [int]$TimeoutSeconds = 60
)
$ErrorActionPreference = "Stop"
$project = "deadline-radar"
$env:VOLUME_NAME = "deadline-radar-data"   # production data, separate from the dev volume
$health = "http://127.0.0.1:$Port/health"

function Get-RunningImage {
    $id = docker compose -p $project ps -q web 2>$null
    if (-not $id) { return $null }
    return (docker inspect --format '{{.Config.Image}}' $id).Trim()
}

function Wait-Healthy([string]$Version) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $h = Invoke-RestMethod -Uri $health -TimeoutSec 3
            if ($h.status -eq "ok" -and $h.version -eq $Version) { return $h }
        } catch { }
        Start-Sleep -Seconds 2
    }
    return $null
}

function Start-Web([string]$Img) {
    $env:IMAGE = $Img
    $env:PORT = $Port
    docker compose -p $project up -d --no-build --pull never web
    if ($LASTEXITCODE -ne 0) { throw "docker compose up failed" }
}

$previous = Get-RunningImage
Write-Host "Previous image: $(if ($previous) { $previous } else { '(none, first deployment)' })"

docker pull $Image
if ($LASTEXITCODE -ne 0) { Write-Host "::error::docker pull failed"; exit 1 }

Write-Host "Deploying $Image"
Start-Web $Image
$h = Wait-Healthy $ExpectedVersion
if ($h) {
    Write-Host "Healthy: status=$($h.status) db=$($h.db) llm=$($h.llm) version=$($h.version)"
    "### Deployed`n`n| Item | Value |`n|---|---|`n| Image | ``$Image`` |`n| /health | status=$($h.status), db=$($h.db), llm=$($h.llm) |`n| Version | ``$($h.version.Substring(0,7))`` |" |
        Out-File -FilePath $env:GITHUB_STEP_SUMMARY -Append -Encoding utf8
    exit 0
}

Write-Host "::error::New version did not become healthy within $TimeoutSeconds s."
docker compose -p $project logs --tail 50 web
if ($previous) {
    Write-Host "Rolling back to $previous"
    Start-Web $previous
    "### Rolled back to ``$previous``" | Out-File -FilePath $env:GITHUB_STEP_SUMMARY -Append -Encoding utf8
}
exit 1
