@echo off
rem Downloads the federal law (U.S. Code and Code of Federal Regulations sections) cited in
rem Nebraska definitions and adds its text to data\definitions.json. Run extract.bat first.
rem About 262 pages; takes about ten minutes. Safe to close and run again.
cd /d "%~dp0.."
python scripts\extract_definitions.py federal
echo.
python scripts\validate_definitions.py
echo.
pause
