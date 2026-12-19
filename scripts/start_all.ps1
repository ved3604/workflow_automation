# Starts Mock Portal (:5001), Backend API (:8000), and Dashboard (:5173) locally on Windows.
Write-Host "Starting Mock Portal on http://localhost:5001 ..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PSScriptRoot\..'; .\venv\Scripts\python.exe mock-portal\app.py"

Write-Host "Starting FastAPI Backend on http://localhost:8000 ..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PSScriptRoot\..\backend'; ..\venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000"

Write-Host "Starting React Dashboard on http://localhost:5173 ..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PSScriptRoot\..\dashboard'; npm run dev"

Write-Host "All 3 services launched in separate windows!" -ForegroundColor Green
Write-Host "Load Chrome Extension unpacked from: $PSScriptRoot\..\extension" -ForegroundColor Yellow
