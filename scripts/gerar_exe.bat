@echo off
chcp 65001 >nul
cd /d "%~dp0\.."
call .venv\Scripts\activate.bat
python -m pip install -r requirements-dev.txt
pyinstaller --noconfirm --clean --windowed --name LFQMMiner ^
  --collect-all pdfplumber --collect-all pypdfium2 --collect-all pdfminer --collect-data tkinterdnd2 ^
  --hidden-import PIL.ImageTk --hidden-import lfqmminer.gui ^
  LFQMMiner.pyw
echo.
echo Pronto: a pasta dist\LFQMMiner contem o LFQMMiner.exe. Copie a pasta inteira para outro PC.
pause
