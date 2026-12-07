"""ضبط و پخش پاسخ سایت‌ها برای تست آفلاین جستجو در سایت‌ها.

RecordingSession پاسخ واقعی هر درخواست را نگه می‌دارد؛ ReplaySession همان پاسخ‌ها را بدون اینترنت برمی‌گرداند.
کلید هر درخواست: متد + آدرس + پارامترها/داده‌ها (مرتب‌شده)، تا ترتیب درخواست‌های موازی مهم نباشد.
"""
import json
from urllib.parse import urlencode

import requests

import site_search as ss


def request_key(method, url, params=None, data=None, json_body=None):
    def norm(d):
        return urlencode(sorted((str(k), str(v)) for k, v in (d or {}).items()))
    body = json.dumps(json_body, sort_keys=True, ensure_ascii=False) if json_body is not None else norm(data)
    return f"{method.upper()} {url} ?{norm(params)} #{body}"


class RecordingSession(requests.Session):
    def __init__(self, store):
        super().__init__()
        self.headers.update(ss.HEADERS)
        self.store = store

    def request(self, method, url, params=None, data=None, json=None, **kw):  # noqa: A002
        r = super().request(method, url, params=params, data=data, json=json, **kw)
        self.store[request_key(method, url, params, data, json)] = {
            "status": r.status_code, "url": r.url, "text": r.text,
            "content_type": r.headers.get("content-type", "")}
        return r


class FakeResponse:
    def __init__(self, rec):
        self.status_code, self.url, self.text = rec["status"], rec["url"], rec["text"]
        self.headers = {"content-type": rec.get("content_type", "")}

    def json(self):
        return json.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            err = requests.HTTPError(f"{self.status_code}")
            err.response = self
            raise err


class ReplaySession:
    def __init__(self, store):
        self.store = store
        self.headers = {}

    def request(self, method, url, params=None, data=None, json=None, **kw):  # noqa: A002
        key = request_key(method, url, params, data, json)
        if key not in self.store:
            raise requests.ConnectionError(f"no recorded response for {key}")
        return FakeResponse(self.store[key])

    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def post(self, url, **kw):
        return self.request("POST", url, **kw)
