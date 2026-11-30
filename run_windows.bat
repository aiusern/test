@echo off
REM First run installs the two required packages, then starts the app.
python -m pip install --quiet -r requirements.txt
start "" pythonw main.py
