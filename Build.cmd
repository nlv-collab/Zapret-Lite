@echo off
setlocal
cd /d "%~dp0"
py -3.12 -m venv .venv || goto fail
set "PY=.venv\Scripts\python.exe"
"%PY%" -m pip install -r requirements.txt || goto fail
"%PY%" -m unittest discover -s tests -v || goto fail
"%PY%" app.py --selftest || goto fail
"%PY%" -m PyInstaller --clean --noconfirm --onedir --windowed --uac-admin --name ZapretSmooth --icon source\app.ico --add-data "interface.html;." --add-data "source\zapret_base;source\zapret_base" --add-data "source\templates;source\templates" --add-data "source\app.ico;source" --add-data "source\files.json;source" --collect-all webview --collect-submodules pystray --hidden-import=webview.platforms.edgechromium --hidden-import=webview.platforms.winforms app.py || goto fail
copy /Y README.md dist\ZapretSmooth\README.md >nul || goto fail
copy /Y README.txt dist\ZapretSmooth\README.txt >nul || goto fail
copy /Y START.txt dist\ZapretSmooth\START.txt >nul || goto fail
copy /Y LICENSE dist\ZapretSmooth\LICENSE >nul || goto fail
xcopy /E /I /Y screenshots dist\ZapretSmooth\screenshots >nul || goto fail
echo Ready: dist\ZapretSmooth\ZapretSmooth.exe
explorer "%CD%\dist\ZapretSmooth"
pause
exit /b 0
:fail
echo Build failed. Check Python 3.12 x64 and the messages above.
pause
exit /b 1
