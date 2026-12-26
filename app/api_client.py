"""
api_client.py
-------------
ScarFace API client — standalone, no other module depends on it.
Only imported by OTP-related UI / otp_core.

API docs: https://nexaotpservice.com/api/v1
"""
import requests


DEFAULT_BASE = "https://nexaotpservice.com/api/v1"


class ScarFaceClient:
    def __init__(self, api_key: str, base_url: str | None = None):
        self.api_key = api_key
        self.base_url = (base_url or DEFAULT_BASE).rstrip("/")
        self.headers = {
            "X-API-Key": api_key,
            "Content-Type": "application/json",
        }

    # ---------- low-level ----------
    def _get(self, path: str, params: dict | None = None) -> dict:
        try:
            r = requests.get(f"{self.base_url}{path}",
                             headers=self.headers, params=params, timeout=15)
            return r.json()
        except Exception as e:
            return {"error": str(e)}

    def _post(self, path: str, body: dict | None = None) -> dict:
        try:
            r = requests.post(f"{self.base_url}{path}",
                              headers=self.headers, json=body or {}, timeout=15)
            return r.json()
        except Exception as e:
            return {"error": str(e)}

    # ---------- system ----------
    def ping(self):
        return self._get("/test/ping")

    def account_overview(self):
        return self._get("")

    # ---------- wallet ----------
    def wallet_balance(self):
        return self._get("/wallet/balance")

    def wallet_transactions(self, page: int = 1, limit: int = 30):
        return self._get("/wallet/transactions", {"page": page, "limit": limit})

    # ---------- discovery ----------
    def services_catalog(self):
        return self._get("/numbers/services")

    def manual_pick_services(self):
        return self._get("/numbers/manual-pick/services")

    def manual_pick_countries(self, service: str | None = None):
        return self._get("/numbers/manual-pick/countries",
                         {"service": service} if service else None)

    def manual_pick_ranges(self, country: str, service: str):
        return self._get("/numbers/manual-pick/ranges",
                         {"country": country, "service": service})

    def range_info(self, prefix: str, service: str):
        return self._get("/numbers/range-info",
                         {"prefix": prefix, "service": service})

    # ---------- streams ----------
    def liveaccess(self):
        return self._get("/liveaccess")

    def live_traffic(self, limit: int = 50, country=None, service=None, q=None):
        params = {"limit": limit}
        if country: params["country"] = country
        if service: params["service"] = service
        if q: params["q"] = q
        return self._get("/live-traffic", params)

    def console(self, limit: int = 100):
        return self._get("/console", {"limit": limit})

    # ---------- numbers ----------
    def allocate(self, prefix: str = ""):
        return self._post("/numbers/allocate", {"prefix": prefix})

    def getnum(self, rid: str):
        return self._post("/getnum", {"rid": rid})

    def manual_pick(self, service: str, country: str, range_: str | None = None):
        body = {"service": service, "country": country}
        if range_:
            body["range"] = range_
        return self._post("/numbers/manual-pick", body)

    def active_numbers(self):
        return self._get("/numbers/active")

    def release(self, number_id: str):
        return self._post(f"/numbers/{number_id}/release", {})

    # ---------- OTPs ----------
    def batch_otps(self, ids: list[str] | None = None):
        return self._post("/numbers/batch-otps", {"ids": ids or []})

    def number_otps(self, number_id: str):
        return self._get(f"/numbers/{number_id}/otps")

    def multi_otps(self, ids: list[str]):
        return self._get("/numbers/otps", {"ids": ",".join(ids)})

    def success_otp(self, limit: int = 50):
        return self._get("/success-otp", {"limit": limit})