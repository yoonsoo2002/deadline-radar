# Replace the running container with the new image and check /health.
# If the new version is not healthy in time, put the previous image back and check it too.
# Data lives in the Docker volume "deadline-radar-data", so it survives the swap.
#
# Review fixes (docs/review.md D2-D5):
#  - native commands run with ErrorActionPreference=Continue and are checked with $LASTEXITCODE
#  - a failing "compose up" goes to the rollback path instead of ending the script
#  - the previous image is pinned by tagging its image ID (deadline-radar:rollback), not by a movable tag
#  - the rolled-back container is health-checked as well
#  - the step summary is written without a BOM and only when GITHUB_STEP_SUMMARY exists
param(
    [Parameter(Mandatory = $true)][string]$Image,
    [Parameter(Mandatory = $true)][string]$ExpectedVersion,
    [string]$Port = "9090",
    [int]$TimeoutSeconds = 60,
    [string]$Project = "deadline-radar",          # override only for local rehearsal
    [string]$Volume = "deadline-radar-data",      # production data, separate from the dev volume
    [switch]$SkipPull                              # local rehearsal with a locally built image
)
$ErrorActionPreference = "Continue"
$project = $Project
$env:VOLUME_NAME = $Volume
$env:PORT = $Port
$health = "http://127.0.0.1:$Port/health"
$rollbackTag = "${Project}:rollback"

function Write-Summary([string]$Text) {
    Write-Host $Text
    if ($env:GITHUB_STEP_SUMMARY) {
        [IO.File]::AppendAllText($env:GITHUB_STEP_SUMMARY, $Text + "`n", (New-Object Text.UTF8Encoding $false))
    }
}

function Get-RunningImageId {
    $id = (docker compose -p $project ps -a -q web | Select-Object -First 1)
    if (-not $id) { return $null }
    $img = (docker inspect --format '{{.Image}}' $id)
    if ($LASTEXITCODE -ne 0 -or -not $img) { return $null }
    return $img.Trim()
}

function Wait-Healthy([string]$Version) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $h = Invoke-RestMethod -Uri $health -TimeoutSec 3
            if ($h.status -eq "ok" -and ((-not $Version) -or $h.version -eq $Version)) { return $h }
        } catch { }
        Start-Sleep -Seconds 2
    }
    return $null
}

function Start-Web([string]$Img) {
    $env:IMAGE = $Img
    # Docker Desktop on Windows can hold the old port binding for a few seconds after the old
    # container stops ("Only one usage of each socket address"). Retry before giving up.
    for ($try = 1; $try -le 4; $try++) {
        docker compose -p $project up -d --no-build --pull never --force-recreate web | Out-Host
        if ($LASTEXITCODE -eq 0) { return $true }
        Write-Host "compose up failed (try $try of 4); waiting for the port to be released..."
        Start-Sleep -Seconds 5
    }
    return $false
}

# 1. Remember what is running now (by image ID, so later rebuilds of a tag cannot change it).
$previousId = Get-RunningImageId
if ($previousId) {
    docker tag $previousId $rollbackTag
    Write-Host "Previous image pinned as $rollbackTag ($previousId)"
} else {
    Write-Host "No previous container: this is the first deployment."
}

# 2. Get the new image. If this fails, nothing has been touched yet.
if (-not $SkipPull) { docker pull $Image }
if ($LASTEXITCODE -ne 0) { Write-Host "::error::docker pull failed; the running version was not touched."; exit 1 }

# 3. Swap and wait until /health reports the new commit.
Write-Host "Deploying $Image"
$started = Start-Web $Image
$h = $null
if ($started) { $h = Wait-Healthy $ExpectedVersion }
if ($h) {
    docker tag $Image "${Project}:last-good"
    Write-Summary ("### Deployed`n`n| Item | Value |`n|---|---|`n| Image | ``$Image`` |`n| /health | status=$($h.status), db=$($h.db), llm=$($h.llm) |`n| Version | ``$($h.version.Substring(0, 7))`` |")
    exit 0
}

# 4. Roll back.
Write-Host "::error::New version did not become healthy within $TimeoutSeconds s (compose up ok: $started)."
docker compose -p $project logs --tail 50 web
if (-not $previousId) {
    docker compose -p $project stop web
    Write-Summary "### Deployment failed (first deployment, nothing to roll back to; container stopped)"
    exit 1
}
Write-Host "Rolling back to $rollbackTag"
if ((Start-Web $rollbackTag) -and (Wait-Healthy $null)) {
    Write-Summary "### Deployment failed, rolled back to the previous image ($($previousId.Substring(7, 12)))"
} else {
    Write-Summary "### Deployment failed AND rollback did not become healthy. Check Docker Desktop on the runner PC."
}
exit 1
