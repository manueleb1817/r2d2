@echo off
wt -w new --title "NBA Props Analyzer" cmd /k "cd /d %~dp0 && python main.py --ui-internal"
