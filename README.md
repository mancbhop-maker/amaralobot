Replace files in your VPS project:

/opt/lo-bot/app/bot/handlers.py   <- handlers.py
/opt/lo-bot/app/bot/google.py     <- google.py
/opt/lo-bot/app/bot/api.py        <- api.py  (unchanged, included for completeness)
/opt/lo-bot/app/bot/main_polling.py <- main_polling.py

Then (optional but recommended) install uvloop:
  source /opt/lo-bot/app/.venv/bin/activate
  pip install uvloop

Restart:
  systemctl restart lo-bot
  journalctl -u lo-bot -n 80 --no-pager

What changed:
- Instant callback UX: answer + message edit immediately, Sheets update in background.
- Parallel sending to blocks.
- tenant_config cached (60s).
- Parallel fallback row search (max 4 concurrent).
- GoogleSheets caches workbook/worksheet objects.
