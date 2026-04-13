import requests

class AdminApi:
    def __init__(self, base_url: str, token: str, timeout: int = 25):
        self.base_url = base_url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {token}"}
        self.timeout = timeout

    def _get(self, path: str, params: dict | None = None) -> dict:
        r = requests.get(self.base_url + path, headers=self.headers, params=params, timeout=self.timeout)
        ct = r.headers.get("content-type", "")
        js = r.json() if ct.startswith("application/json") else None
        return {"status": r.status_code, "json": js, "text": r.text}

    def _post(self, path: str, payload: dict) -> dict:
        r = requests.post(self.base_url + path, headers=self.headers, json=payload, timeout=self.timeout)
        ct = r.headers.get("content-type", "")
        js = r.json() if ct.startswith("application/json") else None
        return {"status": r.status_code, "json": js, "text": r.text}

    def user_tenant(self, tg_id: int) -> dict:
        return self._get("/api/bot/user-tenant", {"tg_id": tg_id})

    def tenant_config(self, tenant_id: int) -> dict:
        return self._get("/api/bot/tenant-config", {"tenant_id": tenant_id})

    def task_create(self, tenant_id: int, id_value: str, created_by_tg_id: int, sheet_id: str) -> dict:
        return self._post("/api/bot/task/create", {
            "tenant_id": tenant_id,
            "id_value": id_value,
            "created_by_tg_id": created_by_tg_id,
            "sheet_id": sheet_id,
        })

    def task_set_location(self, task_id: int, sheet_tab: str, row_num: int) -> dict:
        return self._post("/api/bot/task/set_location", {
            "task_id": task_id,
            "sheet_tab": sheet_tab,
            "row_num": row_num,
        })

    def task_get(self, task_id: int) -> dict:
        return self._get("/api/bot/task/get", {"task_id": task_id})
