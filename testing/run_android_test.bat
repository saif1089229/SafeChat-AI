@echo off
rem Double click this file. It builds the Android app, starts the virtual phone and tests the app.
rem Close other SafeChat windows first. Do not use the virtual phone while the test runs.
cd /d "%~dp0.."
backend\.venv\Scripts\python.exe testing\run_android_test.py
pause
