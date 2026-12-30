# Starts the database and the web app. Run:  powershell -ExecutionPolicy Bypass -File run.ps1
$setup = $PSScriptRoot
$project = Join-Path (Split-Path $setup) "attendance system folder related project"

docker info *> $null
if ($LASTEXITCODE -ne 0) { Write-Host "Docker Desktop is not running. Start it, then run this again."; exit 1 }

function Get-Secret($file) {
    $path = Join-Path $setup $file
    if (-not (Test-Path $path)) { [guid]::NewGuid().ToString("N") | Set-Content $path -Encoding ascii }
    (Get-Content $path -Raw).Trim()
}
$env:MYSQL_PASSWORD = Get-Secret "mysql-password.txt"
$env:ADMIN_PASSWORD = Get-Secret "admin-password.txt"; $env:MYSQL_PORT = "3307"

if (docker ps -a --filter "name=^attendance-mysql$" --format "{{.Names}}") {
    docker start attendance-mysql | Out-Null
} else {
    docker run -d --name attendance-mysql -p 127.0.0.1:3307:3306 `
        -e MYSQL_ROOT_PASSWORD=$env:MYSQL_PASSWORD -v attendance-mysql-data:/var/lib/mysql mysql:8.4 | Out-Null
}

Write-Host "Waiting for MySQL..."
$ready = $false
foreach ($try in 1..240) {
    docker exec -e MYSQL_PWD=$env:MYSQL_PASSWORD attendance-mysql mysql '-h127.0.0.1' -uroot -e "SELECT 1" *> $null
    if ($LASTEXITCODE -eq 0) { $ready = $true; break }
    Start-Sleep -Seconds 2
}
if (-not $ready) { Write-Host "MySQL did not start. Check: docker logs attendance-mysql"; exit 1 }

Set-Location $project
$python = Join-Path $setup "venv\Scripts\python.exe"
& $python setup_database.py
if ($LASTEXITCODE -ne 0) { exit 1 }

Write-Host "Open http://127.0.0.1:5000   Password: see $setup\admin-password.txt   (Ctrl+C to stop)"
& $python app.py
