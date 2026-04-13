import time
import gspread
from oauth2client.service_account import ServiceAccountCredentials


class GoogleSheets:
    """
    Lightweight caching to reduce open_by_key / worksheet overhead.
    Heavy operations are still done by the caller in threads.
    """
    def __init__(self, service_account_file: str, cache_ttl: int = 120):
        scope = [
            "https://spreadsheets.google.com/feeds",
            "https://www.googleapis.com/auth/drive",
        ]
        creds = ServiceAccountCredentials.from_json_keyfile_name(service_account_file, scope)
        self.gc = gspread.authorize(creds)
        self._cache_ttl = cache_ttl
        self._wb_cache: dict[str, tuple[float, object]] = {}           # sheet_id -> (exp, wb)
        self._ws_cache: dict[tuple[str, str], tuple[float, object]] = {}  # (sheet_id, tab) -> (exp, ws)

    def _wb(self, sheet_id: str):
        now = time.time()
        exp, wb = self._wb_cache.get(sheet_id, (0.0, None))
        if wb is not None and exp > now:
            return wb
        wb = self.gc.open_by_key(sheet_id)
        self._wb_cache[sheet_id] = (now + self._cache_ttl, wb)
        return wb

    def _ws(self, sheet_id: str, tab: str):
        key = (sheet_id, tab)
        now = time.time()
        exp, ws = self._ws_cache.get(key, (0.0, None))
        if ws is not None and exp > now:
            return ws
        wb = self._wb(sheet_id)
        ws = wb.worksheet(tab)
        self._ws_cache[key] = (now + self._cache_ttl, ws)
        return ws

    def find_row(self, sheet_id: str, tab: str, col_id: int, id_value: str) -> int | None:
        ws = self._ws(sheet_id, tab)

        # Note: ws.col_values reads the whole column; ok because we run in background threads
        values = ws.col_values(col_id)
        target = str(id_value).strip()
        for i, v in enumerate(values, start=1):
            if str(v).strip() == target:
                return i
        return None

    def update_status(
        self,
        sheet_id: str,
        tab: str,
        row: int,
        col_status: int,
        col_fio: int,
        col_date: int,
        status_text: str,
        fio: str,
        date_str: str
    ) -> None:
        ws = self._ws(sheet_id, tab)
        ws.batch_update([
            {"range": gspread.utils.rowcol_to_a1(row, col_status), "values": [[status_text]]},
            {"range": gspread.utils.rowcol_to_a1(row, col_fio),    "values": [[fio]]},
            {"range": gspread.utils.rowcol_to_a1(row, col_date),   "values": [[date_str]]},
        ])
