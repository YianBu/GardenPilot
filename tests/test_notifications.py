"""Offline checks for Server酱³ notification formatting and sending."""

import json
import unittest
from unittest.mock import patch

from garden_pilot import notifications


SAMPLE_FAILED = {
    "label": "每日计划",
    "outcome": "failed",
    "task_results": [
        {"name": "二重螺旋每日", "outcome": "success", "game": "dna"},
        {
            "name": "异环每日",
            "outcome": "failed",
            "game": "nte",
            "error": "运通全城未完成",
        },
        {
            "name": "异环每日 · 运通全城",
            "outcome": "failed",
            "game": "nte",
            "key": "nte_claim_daily:step:1",
            "evidence": "运通全城未完成",
        },
    ],
}

SAMPLE_OK = {
    "label": "每日计划",
    "outcome": "success",
    "task_results": [
        {"name": "鸣潮每日", "outcome": "success", "game": "wuthering"},
        {"name": "异环每日", "outcome": "success", "game": "nte"},
    ],
}


class _FakeResponse:
    def __init__(self, payload, status_code=200, headers=None):
        self._payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _FakeSession:
    def __init__(self, response):
        self.response = response
        self.trust_env = True
        self.headers = {}
        self.closed = False

    def post(self, url, **kwargs):
        self.url = url
        self.kwargs = kwargs
        return self.response

    def close(self):
        self.closed = True


class TestApiUrl(unittest.TestCase):
    def test_max_sendkey_kept_and_resolved_to_v1_send(self):
        key = "scx-1234-AbCdEfGhIjKlMnOpQrStUvWx"
        self.assertEqual(notifications.normalize_api_url(key), key)
        self.assertEqual(notifications.validate_api_url(key), key)
        target = notifications.resolve_endpoint(key)
        self.assertEqual(target.mode, "max")
        self.assertEqual(target.url, "https://1234.max.ft07.com/v1/send")
        self.assertEqual(target.sendkey, key)
        self.assertFalse(notifications.is_max_sendkey(key.upper()))

    def test_sc3_sendkey_converted_to_documented_url(self):
        self.assertEqual(
            notifications.normalize_api_url("sctp1234tAbCd"),
            "https://1234.push.ft07.com/send/sctp1234tAbCd.send",
        )

    def test_turbo_sendkey_converted_to_turbo_url(self):
        self.assertEqual(
            notifications.normalize_api_url("SCT123Tabc"),
            "https://sctapi.ftqq.com/SCT123Tabc.send",
        )

    def test_full_url_kept_and_sc3_detected(self):
        url = "https://1234.push.ft07.com/send/sctp1234tAbCd.send"
        self.assertEqual(notifications.validate_api_url(url), url)
        self.assertTrue(notifications.is_sc3_url(url))
        self.assertFalse(
            notifications.is_sc3_url("https://sctapi.ftqq.com/SCT123Tabc.send")
        )

    def test_invalid_urls_rejected(self):
        for bad in (
            "",
            "not a url",
            "http://example.com/send/abc.send",
            "sctp1234",
            "scx-1234-short",
            "https://1234.max.ft07.com/v1/send",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    notifications.validate_api_url(bad)

    def test_settings_normalizes_sendkey(self):
        settings = notifications.ServerChanSettings(
            enabled=True, api_url="sctp1234tAbCd"
        )
        self.assertEqual(
            settings.api_url,
            "https://1234.push.ft07.com/send/sctp1234tAbCd.send",
        )


class TestRequestParams(unittest.TestCase):
    def test_sc3_params_include_short_and_tags(self):
        url = "https://1234.push.ft07.com/send/sctp1234tAbCd.send"
        params = notifications.build_request_params(SAMPLE_FAILED, url)
        title, desp = notifications.build_payload(SAMPLE_FAILED)
        self.assertEqual(params["title"], title)
        self.assertEqual(params["desp"], desp)
        self.assertEqual(params["tags"], notifications.SC3_TAG)
        self.assertEqual(
            params["short"],
            "二重螺旋：已完成；异环：异环每日 失败\n"
            "异环每日 · 运通全城：运通全城未完成",
        )
        self.assertNotIn("**", params["short"])

    def test_short_shows_game_completion(self):
        self.assertEqual(
            notifications.build_short(SAMPLE_OK),
            "鸣潮：已完成；异环：已完成",
        )

    def test_turbo_params_omit_sc3_only_tags(self):
        params = notifications.build_request_params(
            SAMPLE_OK, "https://sctapi.ftqq.com/SCT123Tabc.send"
        )
        self.assertNotIn("tags", params)
        self.assertEqual(params["short"], notifications.build_short(SAMPLE_OK))


class TestSendServerchan(unittest.TestCase):
    MAX_KEY = "scx-1234-AbCdEfGhIjKlMnOpQrStUvWx"

    def _send(self, settings, summary, response):
        session = _FakeSession(response)
        with patch.object(notifications.requests, "Session", return_value=session):
            result = notifications.send_serverchan(settings, summary)
        return result, session

    def test_max_posts_bearer_json_to_exclusive_domain(self):
        settings = notifications.ServerChanSettings(
            enabled=True, api_url=self.MAX_KEY
        )
        response = _FakeResponse({"pushid": "401", "message_id": "401"})
        (ok, message), session = self._send(settings, SAMPLE_FAILED, response)
        self.assertTrue(ok, message)
        self.assertEqual(session.url, "https://1234.max.ft07.com/v1/send")
        self.assertFalse(session.trust_env)
        self.assertEqual(
            session.kwargs["headers"]["Authorization"], f"Bearer {self.MAX_KEY}"
        )
        self.assertIn("application/json", session.kwargs["headers"]["Content-Type"])
        body = json.loads(session.kwargs["data"].decode("utf-8"))
        self.assertEqual(
            body["title"], "GardenPilot 运行失败：异环每日 · 运通全城"
        )
        self.assertEqual(body["short"], notifications.build_short(SAMPLE_FAILED))
        self.assertLessEqual(len(body["short"]), notifications.MAX_SHORT_CHARS)
        self.assertIn("**各游戏完成情况**", body["desp"])
        self.assertEqual(body["tags"], ["GardenPilot"])
        self.assertTrue(session.closed)

    def test_max_429_includes_retry_after_and_keeps_key_secret(self):
        settings = notifications.ServerChanSettings(
            enabled=True, api_url=self.MAX_KEY
        )
        response = _FakeResponse(
            {"code": "rate_limited", "error": "too_many_requests", "scope": "sendkey"},
            status_code=429,
            headers={"Retry-After": "30"},
        )
        (ok, message), _session = self._send(settings, SAMPLE_OK, response)
        self.assertFalse(ok)
        self.assertIn("429", message)
        self.assertIn("30", message)
        self.assertNotIn(self.MAX_KEY, message)

    def test_max_429_with_empty_body(self):
        settings = notifications.ServerChanSettings(
            enabled=True, api_url=self.MAX_KEY
        )
        response = _FakeResponse(ValueError("no json"), status_code=429)
        (ok, message), _session = self._send(settings, SAMPLE_OK, response)
        self.assertFalse(ok)
        self.assertIn("429", message)

    def test_max_403_host_mismatch_message(self):
        settings = notifications.ServerChanSettings(
            enabled=True, api_url=self.MAX_KEY
        )
        response = _FakeResponse(
            {"code": "host_mismatch", "message": "这把 Key 请使用你的专属入口"},
            status_code=403,
        )
        (ok, message), _session = self._send(settings, SAMPLE_OK, response)
        self.assertFalse(ok)
        self.assertIn("host_mismatch", message)
        self.assertNotIn(self.MAX_KEY, message)

    def test_posts_documented_json_with_short(self):
        settings = notifications.ServerChanSettings(
            enabled=True, api_url="sctp1234tAbCd"
        )
        (ok, message), session = self._send(
            settings, SAMPLE_FAILED, _FakeResponse({"code": 0, "message": "ok"})
        )
        self.assertTrue(ok, message)
        self.assertEqual(
            session.url, "https://1234.push.ft07.com/send/sctp1234tAbCd.send"
        )
        self.assertFalse(session.trust_env)
        self.assertIn("application/json", session.kwargs["headers"]["Content-Type"])
        body = json.loads(session.kwargs["data"].decode("utf-8"))
        self.assertEqual(body["title"], "GardenPilot 运行失败：异环每日 · 运通全城")
        self.assertEqual(body["short"], notifications.build_short(SAMPLE_FAILED))
        self.assertIn("**各游戏完成情况**", body["desp"])
        self.assertEqual(body["tags"], "GardenPilot")
        self.assertTrue(session.closed)

    def test_api_error_message_returned_without_url(self):
        settings = notifications.ServerChanSettings(
            enabled=True,
            api_url="https://1234.push.ft07.com/send/sctp1234tAbCd.send",
        )
        response = _FakeResponse({"code": 40001, "message": "sendkey 无效"})
        (ok, message), _session = self._send(settings, SAMPLE_OK, response)
        self.assertFalse(ok)
        self.assertEqual(message, "sendkey 无效")
        self.assertNotIn("sctp1234", message)

    def test_legacy_turbo_response_pushid_supported(self):
        settings = notifications.ServerChanSettings(
            enabled=True, api_url="https://sctapi.ftqq.com/SCT123Tabc.send"
        )
        response = _FakeResponse({"code": 0, "data": {"pushid": "42"}})
        (ok, message), _session = self._send(settings, SAMPLE_OK, response)
        self.assertTrue(ok)
        self.assertIn("42", message)


if __name__ == "__main__":
    unittest.main()
