@echo off
REM Builds a stand-alone SitePOS.exe in the dist folder (Windows).
python -m pip install -r requirements.txt pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed --name SitePOS main.py
echo.
echo Done. Copy dist\SitePOS.exe to the shop computer. Data is stored in a "data" folder next to it.
pause
