@echo off
REM Chief of staff: runs the daily routine in Claude Code (see CHIEF_OF_STAFF.md)
cd /d "%~dp0"
claude "Read CHIEF_OF_STAFF.md and run the daily routine."
