# Text2Video-ForkyEdition one-click installer (Windows PowerShell).
# Steps: clone/update repo -> create config + venv -> install deps -> launch WebUI.

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [console]::InputEncoding = [console]::OutputEncoding = New-Object System.Text.UTF8Encoding

Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser -Force -ErrorAction SilentlyContinue

$PROJECT_NAME = "Text2Video-ForkyEdition"
$REPO_URL = "https://github.com/terryuuang/Text2Video-ForkyEdition.git"

Write-Host "====================================" -ForegroundColor Cyan
Write-Host "$PROJECT_NAME 自動安裝腳本" -ForegroundColor Yellow
Write-Host "====================================" -ForegroundColor Cyan

# 1. Clone or update the project.
if (Test-Path $PROJECT_NAME) {
    Write-Host "✓ 發現現有專案資料夾" -ForegroundColor Green
    $update = Read-Host "是否要更新現有專案？ (Y/N)"
    if ($update -match "^[Yy]") {
        Push-Location $PROJECT_NAME
        git pull origin main
        Pop-Location
    }
} else {
    try {
        git --version | Out-Null
    } catch {
        Write-Host "✗ 未安裝 Git，正在打開下載頁面..." -ForegroundColor Red
        Start-Process "https://git-scm.com/download/win"
        Read-Host "安裝 Git 後請重新執行此腳本，按Enter退出"
        exit 1
    }
    Write-Host "下載專案中..." -ForegroundColor Cyan
    git clone $REPO_URL
    if (-not (Test-Path $PROJECT_NAME)) {
        Write-Host "✗ 未找到專案資料夾，安裝中止" -ForegroundColor Red
        Read-Host "按Enter鍵退出"
        exit 1
    }
}

# 2. Check Python.
try {
    python --version | Out-Null
} catch {
    Write-Host "✗ 未檢測到 Python，正在打開下載頁面..." -ForegroundColor Red
    Start-Process "https://www.python.org/downloads/"
    Read-Host "安裝 Python 3.10+（勾選 Add Python to PATH）後重新執行此腳本"
    exit 1
}

# 3. Project setup: config file + virtualenv + dependencies.
Push-Location $PROJECT_NAME

if (-not (Test-Path "config.example.toml")) {
    Write-Host "✗ 專案檔案不完整" -ForegroundColor Red
    Read-Host "按Enter鍵退出"
    Pop-Location
    exit 1
}
if (-not (Test-Path "config.toml")) {
    Copy-Item "config.example.toml" "config.toml"
    Write-Host "✓ 已建立 config.toml（可直接啟動後在 WebUI 中設定）" -ForegroundColor Green
}

if (-not (Test-Path ".venv")) {
    Write-Host "建立虛擬環境..." -ForegroundColor Cyan
    python -m venv .venv
}
& ".\.venv\Scripts\Activate.ps1"

Write-Host "安裝 Python 依賴包..." -ForegroundColor Cyan
python -m pip install --upgrade pip --quiet
pip install -r requirements.txt --quiet
Write-Host "✓ 依賴安裝完成" -ForegroundColor Green

# 4. Launch the WebUI.
Write-Host "====================================" -ForegroundColor Cyan
Write-Host "安裝完成！正在啟動 Web 介面..." -ForegroundColor Green
Write-Host "====================================" -ForegroundColor Cyan
streamlit run .\webui\Main.py --browser.gatherUsageStats=False

Pop-Location
Read-Host "按Enter鍵退出"
