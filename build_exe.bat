@echo off
rem Builds a standalone UsernameSearch.exe (no Python needed to run it).
rem Requires Python and pip. Run this file from the project folder.

echo Installing dependencies...
python -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto :error

echo Building...
python -m PyInstaller --noconfirm --clean --windowed --onefile --name UsernameSearch --hidden-import socks gui.py
if errorlevel 1 goto :error

rem sites.json must lie NEXT TO the exe so you can edit it
copy /Y sites.json dist\sites.json >nul

echo.
echo Done: dist\UsernameSearch.exe
echo Keep dist\sites.json next to the exe. The WhatsMyName cache (wmn_sites.json)
echo will be created there too after pressing "Update database" in the app.
pause
exit /b 0

:error
echo.
echo Build failed. See the messages above.
pause
exit /b 1
