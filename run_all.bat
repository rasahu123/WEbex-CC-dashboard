@echo off
echo Starting Webex Status Notifier (background poller)...
start "Webex Notifier" cmd /k "py webex_notify.py"

echo Starting Webex Dashboard (Streamlit)...
start "Webex Dashboard" cmd /k "py -m streamlit run webex_dashboard.py"

echo Both services launched. Close their windows to stop them.
