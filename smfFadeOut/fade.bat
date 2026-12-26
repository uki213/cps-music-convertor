@echo off
chcp 65001 > nul
python "%~dp0smf_master_fade_batch.py" %*
