@echo off
rem Сборка ParserMaps: .exe (PyInstaller onedir) + установщик (Inno Setup).
rem Запускать из корня репозитория на Windows:  packaging\build.bat
setlocal enabledelayedexpansion
cd /d "%~dp0\.."
set ROOT=%CD%
set BROWSERS=%ROOT%\build\ms-playwright

echo === 1/5 Зависимости (основные + build) ===
uv sync --group build || goto :err

echo === 2/5 Справочник географии data\geo.sqlite ===
if exist "data\geo.sqlite" (
    echo    уже собран, пропускаю
) else (
    uv run python tools\build_geo.py || goto :err
)
rem Сборка использует уже подготовленный справочник. Полная загрузка OSM запускается отдельно,
rem чтобы повторная упаковка .exe не зависела от доступности внешних сервисов.
if "%PARSER_MAPS_BUILD_OSM%"=="1" (
    uv run python tools\build_osm_areas.py || echo    ВНИМАНИЕ: загрузка OSM неполная, сохранённые границы включены
) else (
    echo    Использую текущий справочник. Загрузка районов: uv run python tools\build_osm_areas.py
)

echo === 3/5 Встроенный Chromium -> %BROWSERS% ===
set PLAYWRIGHT_BROWSERS_PATH=%BROWSERS%
uv run python -m playwright install chromium || goto :err

echo === 4/5 PyInstaller (onedir) ===
set PARSER_MAPS_BROWSERS=%BROWSERS%
uv run pyinstaller --noconfirm --clean packaging\parser_maps.spec || goto :err
echo    готово: dist\ParserMaps\ParserMaps.exe

echo === 5/5 Установщик (Inno Setup) ===
where iscc >nul 2>nul
if errorlevel 1 (
    echo    ISCC не найден в PATH — пропускаю установщик.
    echo    Установите Inno Setup 6 и выполните:  iscc packaging\installer.iss
) else (
    iscc packaging\installer.iss || goto :err
    echo    готово: dist\ParserMaps-Setup.exe
)

echo.
echo === Сборка завершена ===
goto :eof

:err
echo.
echo !!! Ошибка сборки (код %errorlevel%) !!!
exit /b 1
