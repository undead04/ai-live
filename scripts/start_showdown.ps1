param(
    [string]$Dir = "c:\UIT\Lab\game\pokemon-showdown"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $Dir)) {
    Write-Host "[Showdown] Đang tải mã nguồn pokemon-showdown về $Dir..." -ForegroundColor Cyan
    git clone --depth 1 https://github.com/smogon/pokemon-showdown.git $Dir
}

Push-Location $Dir
try {
    if (-not (Test-Path "node_modules")) {
        Write-Host "[Showdown] Đang cài đặt dependencies (npm install)..." -ForegroundColor Cyan
        npm install
    }
    if (-not (Test-Path "config\config.js") -and (Test-Path "config\config-example.js")) {
        Copy-Item "config\config-example.js" "config\config.js"
    }

    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Green
    Write-Host " Đang khởi chạy Pokémon Showdown local tại http://localhost:8000" -ForegroundColor Green
    Write-Host " Mở trình duyệt vào http://localhost:8000 để xem hoặc thách đấu AI!" -ForegroundColor Yellow
    Write-Host "============================================================" -ForegroundColor Green
    Write-Host ""

    node pokemon-showdown start --no-security
}
finally {
    Pop-Location
}
