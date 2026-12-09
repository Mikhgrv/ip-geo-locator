@echo off
chcp 65001 >nul
rem Build Windows executables: run tests, then PyInstaller in a temporary venv.
setlocal
cd /d "%~dp0.."

echo ==^> 1/5 Перевірка Python
set "PY="
py -3 --version >nul 2>&1 && set "PY=py -3"
if not defined PY python --version >nul 2>&1 && set "PY=python"
if not defined PY (
  echo ПОМИЛКА: Python не знайдено. Встановіть Python 3.8+ з python.org
  exit /b 1
)
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)"
if errorlevel 1 (
  echo ПОМИЛКА: потрібен Python 3.8 або новіший
  exit /b 1
)
%PY% --version

echo.
echo ==^> 2/5 Тести
%PY% -m unittest discover -s tests
if errorlevel 1 (
  echo ПОМИЛКА: тести не пройшли
  exit /b 1
)

echo.
echo ==^> 3/5 PyInstaller у тимчасовому середовищі .venv-build
if not exist .venv-build\Scripts\python.exe (
  %PY% -m venv .venv-build
  if errorlevel 1 (
    echo ПОМИЛКА: не вдалося створити .venv-build
    exit /b 1
  )
)
.venv-build\Scripts\python.exe -m pip install --upgrade pip pyinstaller
if errorlevel 1 (
  echo ПОМИЛКА: не вдалося встановити PyInstaller
  exit /b 1
)

echo.
echo ==^> 4/5 Збірка dist\ip_geo_locator.exe і dist\ip_geo_locator_gui.exe
if exist dist rmdir /s /q dist
.venv-build\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --console --name ip_geo_locator --paths src --distpath dist --workpath build ip_geo_locator.py
if errorlevel 1 (
  echo ПОМИЛКА: збірка CLI не вдалася
  exit /b 1
)
.venv-build\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name ip_geo_locator_gui --paths src --distpath dist --workpath build ip_geo_locator_gui.pyw
if errorlevel 1 (
  echo ПОМИЛКА: збірка GUI не вдалася
  exit /b 1
)

echo.
echo ==^> 5/5 Копіювання config.ini, keys.example.ini, data\, examples\
copy /y config.ini dist\ >nul
copy /y keys.example.ini dist\ >nul
xcopy /e /i /y data dist\data >nul
xcopy /e /i /y examples dist\examples >nul
del /q *.spec 2>nul

echo.
echo Готово. Запуск: dist\ip_geo_locator.exe examples\ips.txt  або подвійний клік по dist\ip_geo_locator_gui.exe
endlocal
