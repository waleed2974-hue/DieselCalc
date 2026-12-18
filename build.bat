@echo off
setlocal
cd /d "%~dp0"

echo Installing / checking dependencies...
python -m pip install -r requirements.txt
if errorlevel 1 goto :fail

echo.
echo Building single-file executable from the spec...
set QT_API=PySide6
python -m PyInstaller --noconfirm --clean "Driver Diesel Analyzer.spec"
if errorlevel 1 goto :fail

if not exist "dist\Driver Diesel Analyzer.exe" goto :missing

echo.
echo Done. Executable: dist\Driver Diesel Analyzer.exe
goto :end

:missing
echo.
echo Build FAILED: dist\Driver Diesel Analyzer.exe was not created.
exit /b 1

:fail
echo.
echo Build FAILED.
exit /b 1

:end
endlocal
