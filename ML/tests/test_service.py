"""Tests for the AdaptiveDifficulty Random Forest inference service.

The HTTP tests start a *real* threaded server in the background on
``127.0.0.1:0`` (an OS-assigned free port), talk to it over real TCP sockets
with :mod:`urllib.request`, and shut it down cleanly via
``server.shutdown()`` + ``thread.join()`` in ``tearDownClass``.

Run from the project root::

    .venv\\Scripts\\python.exe -m unittest discover -s ML/tests -v
"""

from __future__ import annotations

import http.client
import json
import math
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ML.service import app as service  # noqa: E402

import joblib  # noqa: E402
import pandas as pd  # noqa: E402

MODEL_PATH = PROJECT_ROOT / "ML" / "models" / "random_forest.joblib"

FEATURES = [
    "health_percent",
    "damage_per_minute",
    "kills_per_minute",
    "accuracy",
    "enemies_nearby",
]
EXPECTED_LABELS = ("balanced", "too_easy", "too_hard")
UPPER_BOUNDS = {
    "health_percent": 100.0,
    "damage_per_minute": 60.0,
    "kills_per_minute": 15.0,
    "accuracy": 1.0,
    "enemies_nearby": 10.0,
}

#: Reference situations from ML/scripts/predict_model.py.
REFERENCE_SCENARIOS = {
    "easy": (
        {
            "health_percent": 90,
            "damage_per_minute": 4,
            "kills_per_minute": 9,
            "accuracy": 0.80,
            "enemies_nearby": 2,
        },
        "too_easy",
    ),
    "balanced": (
        {
            "health_percent": 60,
            "damage_per_minute": 18,
            "kills_per_minute": 5,
            "accuracy": 0.60,
            "enemies_nearby": 4,
        },
        "balanced",
    ),
    "hard": (
        {
            "health_percent": 25,
            "damage_per_minute": 35,
            "kills_per_minute": 2,
            "accuracy": 0.35,
            "enemies_nearby": 7,
        },
        "too_hard",
    ),
}

EASY = REFERENCE_SCENARIOS["easy"][0]
BALANCED = REFERENCE_SCENARIOS["balanced"][0]
HARD = REFERENCE_SCENARIOS["hard"][0]

# urllib by default honours system proxy settings; talk to loopback directly.
_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http_request(
    base_url: str,
    method: str,
    path: str,
    *,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> tuple[int, object, bytes]:
    """Perform an HTTP request with urllib and return (status, headers, body).

    Non-2xx responses are returned like any other response (urllib raises
    ``HTTPError`` for them; it is caught and read here).
    """
    request = urllib.request.Request(
        base_url + path, data=data, headers=dict(headers or {}), method=method
    )
    try:
        with _DIRECT_OPENER.open(request, timeout=timeout) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, exc.headers, exc.read()
        finally:
            exc.close()


def raw_http_exchange(port: int, request_bytes: bytes, timeout: float = 10.0) -> bytes:
    """Send raw bytes over TCP and read the complete response until EOF."""
    chunks: list[bytes] = []
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
        sock.sendall(request_bytes)
        while True:
            try:
                chunk = sock.recv(65536)
            except ConnectionResetError:
                break
            if not chunk:
                break
            chunks.append(chunk)
    return b"".join(chunks)


def parse_raw_http_response(raw: bytes) -> tuple[int, dict[str, str], bytes]:
    """Parse a raw HTTP/1.x response into (status, lower-cased headers, body)."""
    head, separator, body = raw.partition(b"\r\n\r\n")
    if not separator:
        raise AssertionError(f"Incomplete raw HTTP response: {raw[:200]!r}")
    lines = head.decode("iso-8859-1").split("\r\n")
    match = re.match(r"HTTP/1\.[01] (\d{3})", lines[0])
    if not match:
        raise AssertionError(f"Bad raw HTTP status line: {lines[0]!r}")
    headers: dict[str, str] = {}
    for line in lines[1:]:
        name, _, value = line.partition(":")
        headers[name.strip().lower()] = value.strip()
    return int(match.group(1)), headers, body


class ServiceHTTPTestCase(unittest.TestCase):
    """Base class: one real background HTTP server per test class."""

    server: service.InferenceServer
    thread: threading.Thread

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.server = service.make_server("127.0.0.1", 0, model_path=MODEL_PATH)
        cls.port = int(cls.server.server_address[1])
        assert cls.port > 0, "the OS should assign a non-zero ephemeral port"
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(
            target=cls.server.serve_forever,
            kwargs={"poll_interval": 0.05},
            name=f"{cls.__name__}-http-server",
            daemon=True,
        )
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            cls.server.shutdown()        # stop serve_forever()
            cls.thread.join(timeout=10)  # wait for the background thread to finish
        finally:
            cls.server.server_close()    # release the listening socket
        if cls.thread.is_alive():
            raise AssertionError("background HTTP server thread did not stop after shutdown()")
        super().tearDownClass()

    # -- request helpers --------------------------------------------------- #

    def request_json(
        self,
        method: str,
        path: str,
        *,
        payload: object | None = None,
        raw: bytes | None = None,
        headers: dict[str, str] | None = None,
        expect_status: int = 200,
        timeout: float = 10.0,
    ) -> tuple[dict, object]:
        """Send a request, assert the status and JSON content type, decode body."""
        request_headers = dict(headers or {})
        data: bytes | None
        if raw is not None:
            data = raw
            request_headers.setdefault("Content-Type", "application/json")
        elif payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        else:
            data = None
        status, response_headers, body = http_request(
            self.base_url, method, path, data=data, headers=request_headers, timeout=timeout
        )
        content_type = str(response_headers.get("Content-Type", ""))
        self.assertTrue(
            content_type.lower().startswith("application/json"),
            f"{method} {path}: expected JSON Content-Type, got {content_type!r}; body={body[:200]!r}",
        )
        try:
            decoded = json.loads(body.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001 - report any decoding problem as a failure
            self.fail(f"{method} {path}: response is not valid UTF-8 JSON ({exc}); raw={body[:300]!r}")
        self.assertIsInstance(decoded, dict, f"{method} {path}: response must be a JSON object")
        self.assertEqual(
            status, expect_status, f"{method} {path}: expected {expect_status}, got {status}; body={decoded!r}"
        )
        return decoded, response_headers  # type: ignore[return-value]

    def assert_error(
        self,
        method: str,
        path: str,
        expected_status: int,
        *,
        payload: object | None = None,
        raw: bytes | None = None,
        headers: dict[str, str] | None = None,
        error_contains: str | list[str] | tuple[str, ...] | None = None,
    ) -> tuple[dict, object]:
        """Assert a JSON error response: ``{"error": "<non-empty text>"}``."""
        data, response_headers = self.request_json(
            method,
            path,
            payload=payload,
            raw=raw,
            headers=headers,
            expect_status=expected_status,
        )
        self.assertEqual(set(data.keys()), {"error"}, f"error response must contain only 'error': {data!r}")
        message = data["error"]
        self.assertIsInstance(message, str)
        self.assertTrue(message.strip(), "error message must not be empty")
        if error_contains is not None:
            needles = [error_contains] if isinstance(error_contains, str) else list(error_contains)
            for needle in needles:
                self.assertIn(needle.lower(), message.lower(), f"error {message!r} should mention {needle!r}")
        return data, response_headers

    def predict(self, payload: object, **kwargs) -> dict:
        data, _ = self.request_json("POST", "/predict", payload=payload, **kwargs)
        return data

    def assert_valid_prediction_shape(self, data: dict) -> dict[str, float]:
        self.assertEqual(set(data.keys()), {"label", "probabilities", "confidence", "input"})
        self.assertIn(data["label"], EXPECTED_LABELS)
        self.assertIsInstance(data["confidence"], float)
        self.assertNotIsInstance(data["confidence"], bool)
        probabilities = data["probabilities"]
        self.assertIsInstance(probabilities, dict)
        self.assertEqual(set(probabilities.keys()), set(EXPECTED_LABELS))
        for class_name, probability in probabilities.items():
            self.assertIsInstance(probability, float, f"probability for {class_name} must be a JSON float")
            self.assertNotIsInstance(probability, bool)
            self.assertTrue(math.isfinite(probability), f"probability for {class_name} must be finite")
            self.assertGreaterEqual(probability, 0.0)
            self.assertLessEqual(probability, 1.0)
        return probabilities


class HealthEndpointTests(ServiceHTTPTestCase):
    def test_health_returns_ok_json_contract(self) -> None:
        data, headers = self.request_json("GET", "/health")
        self.assertEqual(data, {"status": "ok", "model": "random_forest", "features": FEATURES})
        self.assertEqual(headers.get("Content-Type"), "application/json; charset=utf-8")
        self.assertEqual(headers.get("Content-Length"), str(len(json.dumps(data).encode("utf-8"))))
        self.assertEqual(headers.get("Connection", "").lower(), "close")

    def test_health_is_repeatable(self) -> None:
        first, _ = self.request_json("GET", "/health")
        second, _ = self.request_json("GET", "/health")
        self.assertEqual(first, second)
        self.assertEqual(first["status"], "ok")


class PredictionContractTests(ServiceHTTPTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        # Independently loaded copy of the persisted model to cross-check the API.
        cls.reference_model = joblib.load(MODEL_PATH)

    def test_reference_scenarios(self) -> None:
        """Three reference situations: easy -> too_easy, balanced -> balanced, hard -> too_hard."""
        for name, (payload, expected_label) in REFERENCE_SCENARIOS.items():
            with self.subTest(scenario=name):
                data = self.predict(payload)
                probabilities = self.assert_valid_prediction_shape(data)
                self.assertEqual(data["label"], expected_label)

                # Probabilities form a proper distribution over the three classes.
                self.assertAlmostEqual(sum(probabilities.values()), 1.0, places=9)
                for probability in probabilities.values():
                    self.assertGreaterEqual(probability, 0.0)
                    self.assertLessEqual(probability, 1.0)

                # Confidence is the probability of the reported label (the argmax).
                self.assertAlmostEqual(data["confidence"], probabilities[data["label"]], places=12)
                self.assertAlmostEqual(data["confidence"], max(probabilities.values()), places=12)
                self.assertGreaterEqual(data["confidence"], 1.0 / 3.0 - 1e-12)
                self.assertLessEqual(data["confidence"], 1.0)

                # The echoed (normalised) input: floats in the canonical feature set.
                expected_input = {name: float(value) for name, value in payload.items()}
                self.assertEqual(data["input"], expected_input)
                self.assertEqual(list(data["input"].keys()), FEATURES)
                for value in data["input"].values():
                    self.assertIsInstance(value, float)
                    self.assertNotIsInstance(value, bool)

    def test_reference_scenarios_are_confident_and_match_persisted_model(self) -> None:
        for name, (payload, expected_label) in REFERENCE_SCENARIOS.items():
            with self.subTest(scenario=name):
                data = self.predict(payload)
                frame = pd.DataFrame([[float(payload[feature]) for feature in FEATURES]], columns=FEATURES)
                expected_probabilities = self.reference_model.predict_proba(frame)[0]
                self.assertEqual(str(self.reference_model.predict(frame)[0]), expected_label)
                mapping = dict(zip([str(label) for label in self.reference_model.classes_], expected_probabilities))
                self.assertAlmostEqual(data["confidence"], 1.0, places=12)
                self.assertEqual(data["label"], expected_label)
                for class_name in EXPECTED_LABELS:
                    self.assertAlmostEqual(data["probabilities"][class_name], float(mapping[class_name]), places=12)

    def test_mixed_probabilities_match_model_and_sum_to_one(self) -> None:
        """Inputs that yield non-degenerate distributions (several classes get votes)."""
        cases = [
            {"health_percent": 100, "damage_per_minute": 0, "kills_per_minute": 0, "accuracy": 0, "enemies_nearby": 0},
            {"health_percent": 0, "damage_per_minute": 0, "kills_per_minute": 0, "accuracy": 0, "enemies_nearby": 0},
            {"health_percent": 100, "damage_per_minute": 60, "kills_per_minute": 15, "accuracy": 1, "enemies_nearby": 10},
            {"health_percent": 75, "damage_per_minute": 10, "kills_per_minute": 7, "accuracy": 0.7, "enemies_nearby": 3},
            {"health_percent": 50, "damage_per_minute": 20, "kills_per_minute": 4, "accuracy": 0.5, "enemies_nearby": 5},
            {"health_percent": 40, "damage_per_minute": 25, "kills_per_minute": 3, "accuracy": 0.45, "enemies_nearby": 6},
            {"health_percent": 62.5, "damage_per_minute": 17.25, "kills_per_minute": 5.5, "accuracy": 0.6125, "enemies_nearby": 3.75},
        ]
        observed_fractional_probability = False
        for payload in cases:
            with self.subTest(payload=payload):
                data = self.predict(payload)
                probabilities = self.assert_valid_prediction_shape(data)
                self.assertAlmostEqual(sum(probabilities.values()), 1.0, places=9)
                self.assertAlmostEqual(data["confidence"], max(probabilities.values()), places=12)
                self.assertAlmostEqual(data["confidence"], probabilities[data["label"]], places=12)

                frame = pd.DataFrame([[float(payload[feature]) for feature in FEATURES]], columns=FEATURES)
                expected_label = str(self.reference_model.predict(frame)[0])
                expected = dict(
                    zip(
                        [str(label) for label in self.reference_model.classes_],
                        (float(p) for p in self.reference_model.predict_proba(frame)[0]),
                    )
                )
                self.assertEqual(data["label"], expected_label)
                for class_name in EXPECTED_LABELS:
                    self.assertAlmostEqual(probabilities[class_name], expected[class_name], places=12)
                    if 0.0 < probabilities[class_name] < 1.0:
                        observed_fractional_probability = True
        self.assertTrue(observed_fractional_probability, "test cases should include fractional probabilities")

    def test_unknown_extra_fields_are_ignored(self) -> None:
        augmented = dict(HARD)
        augmented.update(
            {
                "player_id": 42,
                "session_id": "abc-123",
                "timestamp": "2026-12-22T12:00:00Z",
                "difficulty_level": "too_hard",  # not a feature: must not influence inference
                "nested": {"anything": [1, 2, 3]},
            }
        )
        with_extras = self.predict(augmented)
        without_extras = self.predict(HARD)
        self.assertEqual(with_extras, without_extras)
        self.assertEqual(list(with_extras["input"].keys()), FEATURES)
        self.assertEqual(set(with_extras["input"].keys()), set(FEATURES))


class ClippingAndBoundaryTests(ServiceHTTPTestCase):
    def test_upper_bounds_are_clipped_per_feature(self) -> None:
        base = dict(EASY)
        excesses = {
            "health_percent": 0.5,
            "damage_per_minute": 1e-6,
            "kills_per_minute": 3,
            "accuracy": 1e-9,
            "enemies_nearby": 2,
        }
        for field, maximum in UPPER_BOUNDS.items():
            with self.subTest(field=field):
                exact = dict(base)
                exact[field] = maximum
                over = dict(base)
                over[field] = maximum + excesses[field]
                self.assertGreater(over[field], maximum)

                exact_data = self.predict(exact)
                over_data = self.predict(over)
                self.assert_valid_prediction_shape(over_data)

                self.assertEqual(over_data["input"][field], float(maximum))
                self.assertIsInstance(over_data["input"][field], float)
                # Clipping happens before inference: same effective features, same result.
                self.assertEqual(over_data["input"], exact_data["input"])
                self.assertEqual(over_data["label"], exact_data["label"])
                self.assertEqual(over_data["probabilities"], exact_data["probabilities"])
                self.assertEqual(over_data["confidence"], exact_data["confidence"])

    def test_large_values_are_clipped_to_training_maxima(self) -> None:
        payload = {
            "health_percent": 250,
            "damage_per_minute": 1000,
            "kills_per_minute": 999,
            "accuracy": 3.5,
            "enemies_nearby": 12345,
        }
        data = self.predict(payload)
        self.assert_valid_prediction_shape(data)
        self.assertEqual(data["input"], UPPER_BOUNDS)
        for value in data["input"].values():
            self.assertIsInstance(value, float)

        # Equal to predicting the exact boundary values directly.
        boundary_data = self.predict(UPPER_BOUNDS)
        self.assertEqual(data["label"], boundary_data["label"])
        self.assertEqual(data["probabilities"], boundary_data["probabilities"])
        self.assertEqual(data["confidence"], boundary_data["confidence"])

        # ... and to the persisted model evaluated on the clipped vector.
        model = joblib.load(MODEL_PATH)
        frame = pd.DataFrame([[UPPER_BOUNDS[feature] for feature in FEATURES]], columns=FEATURES)
        expected = self._model_mapping(model, frame)
        self.assertEqual(data["label"], expected["label"])
        for class_name in EXPECTED_LABELS:
            self.assertAlmostEqual(data["probabilities"][class_name], expected["probabilities"][class_name], places=12)

    @staticmethod
    def _model_mapping(model, frame: pd.DataFrame) -> dict:
        probabilities = model.predict_proba(frame)[0]
        return {
            "label": str(model.predict(frame)[0]),
            "probabilities": dict(
                zip([str(label) for label in model.classes_], (float(p) for p in probabilities))
            ),
        }

    def test_zero_lower_bounds_are_accepted(self) -> None:
        payload = {feature: 0 for feature in FEATURES}
        data = self.predict(payload)
        self.assert_valid_prediction_shape(data)
        self.assertEqual(data["input"], {feature: 0.0 for feature in FEATURES})
        for value in data["input"].values():
            self.assertIsInstance(value, float)

    def test_values_at_training_maxima_are_unchanged(self) -> None:
        data = self.predict(dict(UPPER_BOUNDS))
        self.assert_valid_prediction_shape(data)
        self.assertEqual(data["input"], dict(UPPER_BOUNDS))

    def test_fractional_values_are_preserved(self) -> None:
        payload = {
            "health_percent": 62.5,
            "damage_per_minute": 17.25,
            "kills_per_minute": 5.5,
            "accuracy": 0.6125,
            "enemies_nearby": 3.75,
        }
        data = self.predict(payload)
        self.assertEqual(data["input"], payload)


class InputValidationTests(ServiceHTTPTestCase):
    def test_missing_each_required_field_is_rejected(self) -> None:
        for missing in FEATURES:
            with self.subTest(missing=missing):
                payload = dict(BALANCED)
                del payload[missing]
                self.assert_error(
                    "POST", "/predict", 400, payload=payload, error_contains=["missing", missing]
                )

    def test_empty_object_lists_all_missing_fields(self) -> None:
        self.assert_error("POST", "/predict", 400, payload={}, error_contains=["missing"] + FEATURES)

    def test_partial_object_lists_only_missing_fields(self) -> None:
        payload = {"health_percent": 50, "accuracy": 0.5}
        data, _ = self.assert_error(
            "POST", "/predict", 400, payload=payload, error_contains=["damage_per_minute", "kills_per_minute", "enemies_nearby"]
        )
        self.assertNotIn("health_percent", data["error"])
        self.assertNotIn("accuracy", data["error"])

    def test_non_numeric_values_are_rejected(self) -> None:
        invalid_values = ["90", "abc", "", "0.5", "NaN", "Infinity", None, True, False, [90], {"value": 90}]
        for field in FEATURES:
            for invalid in invalid_values:
                with self.subTest(field=field, invalid=invalid):
                    payload = dict(BALANCED)
                    payload[field] = invalid
                    self.assert_error("POST", "/predict", 400, payload=payload, error_contains=field)

    def test_boolean_is_not_accepted_as_number(self) -> None:
        for field in FEATURES:
            for boolean in (True, False):
                with self.subTest(field=field, boolean=boolean):
                    payload = dict(BALANCED)
                    payload[field] = boolean
                    self.assert_error(
                        "POST", "/predict", 400, payload=payload, error_contains=[field, "boolean"]
                    )

    def test_numeric_strings_are_rejected_strictly(self) -> None:
        for field in FEATURES:
            with self.subTest(field=field):
                payload = dict(BALANCED)
                payload[field] = str(payload[field])
                self.assert_error(
                    "POST", "/predict", 400, payload=payload, error_contains=[field, "number"]
                )

    def test_negative_values_are_rejected(self) -> None:
        for field in FEATURES:
            for negative in (-1, -0.000001, -1e-12):
                with self.subTest(field=field, negative=negative):
                    payload = dict(BALANCED)
                    payload[field] = negative
                    self.assert_error(
                        "POST", "/predict", 400, payload=payload, error_contains=[field, "non-negative"]
                    )

    def test_negative_values_are_not_silently_clipped_to_zero(self) -> None:
        for field in FEATURES:
            with self.subTest(field=field):
                payload = dict(BALANCED)
                payload[field] = -0.5
                self.assert_error("POST", "/predict", 400, payload=payload, error_contains=field)

    def test_nan_and_infinity_literals_are_rejected(self) -> None:
        for label, value in (("NaN", float("nan")), ("Infinity", float("inf")), ("-Infinity", float("-inf"))):
            for field in ("health_percent", "accuracy", "enemies_nearby"):
                with self.subTest(token=label, field=field):
                    payload = dict(BALANCED)
                    payload[field] = value
                    raw = json.dumps(payload).encode("utf-8")  # emits non-standard NaN / Infinity tokens
                    self.assertIn(label, raw.decode("utf-8"))
                    self.assert_error("POST", "/predict", 400, raw=raw, error_contains="non-finite")

    def test_numbers_that_overflow_to_infinity_are_rejected(self) -> None:
        for literal in ("1e400", "-1e400", "1e999999"):
            with self.subTest(literal=literal):
                raw = (
                    '{"health_percent": %s, "damage_per_minute": 18, "kills_per_minute": 5, '
                    '"accuracy": 0.6, "enemies_nearby": 4}' % literal
                ).encode("utf-8")
                self.assert_error("POST", "/predict", 400, raw=raw, error_contains=["health_percent", "finite"])

    def test_malformed_json_is_rejected(self) -> None:
        valid = json.dumps(BALANCED).encode("utf-8")
        cases = {
            "empty body": b"",
            "whitespace only": b"   \r\n\t ",
            "truncated object": valid[:-1],
            "trailing comma": b'{"health_percent": 90, "damage_per_minute": 4,}',
            "single quotes": b"{'health_percent': 90}",
            "plain text": b"not json at all",
            "missing colon": b'{"health_percent" 90}',
            "trailing garbage": valid + b" garbage",
            "two concatenated objects": valid + valid,
            "invalid utf-8": b'{"health_percent": 90, "player": "\xff\xfe"}',
        }
        for label, raw in cases.items():
            with self.subTest(case=label):
                self.assert_error("POST", "/predict", 400, raw=raw, error_contains="json")

    def test_json_body_must_be_an_object(self) -> None:
        for value in ([], [90, 4, 9, 0.8, 2], "string", 42, 0, -1.5, None, True, False):
            with self.subTest(value=value):
                raw = json.dumps(value).encode("utf-8")
                self.assert_error("POST", "/predict", 400, raw=raw, error_contains="object")

    def test_errors_are_json_and_service_keeps_working(self) -> None:
        self.assert_error("POST", "/predict", 400, raw=b"{broken", error_contains="json")
        self.assert_error("POST", "/predict", 400, payload={"health_percent": 50}, error_contains="missing")
        self.assert_error("GET", "/does-not-exist", 404, error_contains="not found")
        health, _ = self.request_json("GET", "/health")
        self.assertEqual(health["status"], "ok")
        data = self.predict(BALANCED)
        self.assertEqual(data["label"], "balanced")


class ContentTypeTests(ServiceHTTPTestCase):
    def test_application_json_with_charset_and_case_variants_is_accepted(self) -> None:
        for content_type in (
            "application/json",
            "application/json; charset=utf-8",
            "application/json;charset=UTF-8",
            "APPLICATION/JSON",
            "Application/Json; charset=utf-8",
        ):
            with self.subTest(content_type=content_type):
                data, _ = self.request_json(
                    "POST", "/predict", payload=BALANCED, headers={"Content-Type": content_type}
                )
                self.assertEqual(data["label"], "balanced")
                self.assertEqual(data["input"], {k: float(v) for k, v in BALANCED.items()})

    def test_wrong_content_type_is_rejected_with_415(self) -> None:
        for content_type in (
            "text/plain",
            "application/x-www-form-urlencoded",
            "text/json",
            "application/json-patch+json",
            "application/octet-stream",
            "multipart/form-data; boundary=xyz",
        ):
            with self.subTest(content_type=content_type):
                body = json.dumps(BALANCED).encode("utf-8")
                self.assert_error(
                    "POST",
                    "/predict",
                    415,
                    raw=body,
                    headers={"Content-Type": content_type},
                    error_contains=["content-type", "application/json"],
                )

    def test_missing_content_type_is_rejected_with_415(self) -> None:
        body = json.dumps(BALANCED).encode("utf-8")
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.putrequest("POST", "/predict")
            connection.putheader("Content-Length", str(len(body)))
            connection.endheaders(body)
            response = connection.getresponse()
            status = response.status
            content_type = response.getheader("Content-Type", "")
            raw_body = response.read()
        finally:
            connection.close()
        self.assertEqual(status, 415)
        self.assertTrue(content_type.lower().startswith("application/json"))
        data = json.loads(raw_body.decode("utf-8"))
        self.assertEqual(set(data.keys()), {"error"})
        self.assertIn("content-type", data["error"].lower())


class MethodAndRoutingTests(ServiceHTTPTestCase):
    def test_wrong_methods_return_405_json_with_allow_header(self) -> None:
        cases = [
            ("GET", "/predict", None, "POST"),
            ("PUT", "/predict", b"{}", "POST"),
            ("PATCH", "/predict", b"{}", "POST"),
            ("DELETE", "/predict", None, "POST"),
            ("POST", "/health", b"{}", "GET"),
            ("PUT", "/health", b"{}", "GET"),
            ("DELETE", "/health", None, "GET"),
        ]
        for method, path, raw, allowed in cases:
            with self.subTest(method=method, path=path):
                data, headers = self.request_json(method, path, raw=raw, expect_status=405)
                self.assertEqual(set(data.keys()), {"error"})
                self.assertIn("not allowed", data["error"].lower())
                self.assertEqual(headers.get("Allow"), allowed)

    def test_unknown_paths_return_404_json(self) -> None:
        cases = [
            ("GET", "/", None),
            ("GET", "/unknown", None),
            ("GET", "/health/", None),
            ("GET", "/predict/", None),
            ("POST", "/predict/extra", b'{"health_percent": 90}'),
            ("POST", "/unknown", json.dumps(BALANCED).encode("utf-8")),
            ("DELETE", "/models/random_forest", None),
        ]
        for method, path, raw in cases:
            with self.subTest(method=method, path=path):
                self.assert_error(method, path, 404, raw=raw, error_contains=["not found", path])

    def test_unknown_method_returns_json_error(self) -> None:
        raw = raw_http_exchange(
            self.port,
            b"BREW /health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n",
        )
        status, headers, body = parse_raw_http_response(raw)
        self.assertEqual(status, 501)
        self.assertIn("application/json", headers.get("content-type", ""))
        data = json.loads(body.decode("utf-8"))
        self.assertEqual(set(data.keys()), {"error"})
        self.assertTrue(data["error"].strip())


class BodyLimitAndFramingTests(ServiceHTTPTestCase):
    def test_oversized_body_returns_413_json(self) -> None:
        prefix = json.dumps(BALANCED).encode("utf-8")
        oversized = prefix + b" " * (service.MAX_BODY_BYTES + 1 - len(prefix))
        self.assertEqual(len(oversized), service.MAX_BODY_BYTES + 1)
        data, headers = self.request_json("POST", "/predict", raw=oversized, expect_status=413)
        self.assertEqual(set(data.keys()), {"error"})
        self.assertIn("too large", data["error"].lower())
        self.assertIn(str(service.MAX_BODY_BYTES), data["error"])
        self.assertEqual(headers.get("Connection", "").lower(), "close")

        # The server is still healthy and serves normal requests afterwards.
        health, _ = self.request_json("GET", "/health")
        self.assertEqual(health["status"], "ok")
        self.assertEqual(self.predict(EASY)["label"], "too_easy")

    def test_body_at_size_limit_is_not_rejected_by_size_guard(self) -> None:
        prefix = json.dumps(BALANCED).encode("utf-8")
        at_limit = prefix + b" " * (service.MAX_BODY_BYTES - len(prefix))
        self.assertEqual(len(at_limit), service.MAX_BODY_BYTES)
        # Send raw but valid JSON padded with whitespace exactly up to the limit.
        data, _ = self.request_json("POST", "/predict", raw=at_limit, expect_status=200)
        self.assertEqual(data["label"], "balanced")

    def test_huge_declared_content_length_is_rejected_without_reading_body(self) -> None:
        request = (
            b"POST /predict HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"Content-Type: application/json\r\n"
            b"Content-Length: 1000000000\r\n"
            b"\r\n"
        )
        started = time.monotonic()
        raw = raw_http_exchange(self.port, request, timeout=10.0)
        elapsed = time.monotonic() - started
        status, headers, body = parse_raw_http_response(raw)
        self.assertEqual(status, 413)
        self.assertIn("application/json", headers.get("content-type", ""))
        self.assertLess(elapsed, 5.0, "server should reject from Content-Length alone, without waiting for the body")
        data = json.loads(body.decode("utf-8"))
        self.assertIn("too large", data["error"].lower())
        self.assertEqual(self.predict(HARD)["label"], "too_hard")

    def test_missing_content_length_is_rejected(self) -> None:
        request = (
            b"POST /predict HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"Content-Type: application/json\r\n"
            b"Connection: close\r\n"
            b"\r\n"
        )
        status, headers, body = parse_raw_http_response(raw_http_exchange(self.port, request))
        self.assertEqual(status, 400)
        self.assertIn("application/json", headers.get("content-type", ""))
        data = json.loads(body.decode("utf-8"))
        self.assertEqual(set(data.keys()), {"error"})
        self.assertIn("content-length", data["error"].lower())

    def test_chunked_transfer_encoding_is_rejected(self) -> None:
        request = (
            b"POST /predict HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"Content-Type: application/json\r\n"
            b"Transfer-Encoding: chunked\r\n"
            b"Connection: close\r\n"
            b"\r\n"
        )
        status, headers, body = parse_raw_http_response(raw_http_exchange(self.port, request))
        self.assertEqual(status, 400)
        self.assertIn("application/json", headers.get("content-type", ""))
        data = json.loads(body.decode("utf-8"))
        self.assertEqual(set(data.keys()), {"error"})
        self.assertIn("transfer-encoding", data["error"].lower())

    def test_invalid_content_length_is_rejected(self) -> None:
        for bad_length in (b"abc", b"-5", b"1.5"):
            with self.subTest(content_length=bad_length):
                request = (
                    b"POST /predict HTTP/1.1\r\n"
                    b"Host: 127.0.0.1\r\n"
                    b"Content-Type: application/json\r\n"
                    b"Content-Length: " + bad_length + b"\r\n"
                    b"Connection: close\r\n"
                    b"\r\n"
                )
                status, headers, body = parse_raw_http_response(raw_http_exchange(self.port, request))
                self.assertEqual(status, 400)
                data = json.loads(body.decode("utf-8"))
                self.assertIn("content-length", data["error"].lower())


class ValidationFunctionTests(unittest.TestCase):
    """Fast in-process checks of the importable validation helpers."""

    def test_validate_payload_clips_and_returns_floats(self) -> None:
        payload = {
            "health_percent": 101,
            "damage_per_minute": 60,
            "kills_per_minute": 16,
            "accuracy": 1.25,
            "enemies_nearby": 11,
        }
        clipped = service.validate_payload(payload)
        self.assertEqual(
            clipped,
            {
                "health_percent": 100.0,
                "damage_per_minute": 60.0,
                "kills_per_minute": 15.0,
                "accuracy": 1.0,
                "enemies_nearby": 10.0,
            },
        )
        for value in clipped.values():
            self.assertIs(type(value), float)

    def test_negative_zero_is_normalised_to_positive_zero(self) -> None:
        clipped = service.validate_feature("accuracy", -0.0)
        self.assertEqual(clipped, 0.0)
        self.assertEqual(math.copysign(1.0, clipped), 1.0)

    def test_huge_integer_is_clipped_without_overflow(self) -> None:
        clipped = service.validate_feature("health_percent", 10**400)
        self.assertEqual(clipped, 100.0)

    def test_bool_is_rejected_before_int_check(self) -> None:
        for boolean in (True, False):
            with self.assertRaises(service.RequestValidationError):
                service.validate_feature("health_percent", boolean)

    def test_direct_infinite_values_are_rejected(self) -> None:
        for value in (float("inf"), float("-inf"), float("nan")):
            with self.subTest(value=value):
                with self.assertRaises(service.RequestValidationError):
                    service.validate_feature("accuracy", value)

    def test_parse_json_body_rejects_non_finite_constants(self) -> None:
        for token in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(token=token):
                with self.assertRaises(service.RequestValidationError):
                    service.parse_json_body(('{"x": %s}' % token).encode("utf-8"))

    def test_feature_ranges_match_training_contract(self) -> None:
        self.assertEqual(service.FEATURES, tuple(FEATURES))
        self.assertEqual(
            service.FEATURE_RANGES,
            {
                "health_percent": (0.0, 100.0),
                "damage_per_minute": (0.0, 60.0),
                "kills_per_minute": (0.0, 15.0),
                "accuracy": (0.0, 1.0),
                "enemies_nearby": (0.0, 10.0),
            },
        )
        self.assertEqual(service.DEFAULT_MODEL_PATH, MODEL_PATH)


class CliEntryPointTests(unittest.TestCase):
    """The service must start as a script from an arbitrary working directory."""

    def test_script_starts_from_foreign_cwd_and_serves_requests(self) -> None:
        script = service.SERVICE_DIR / "app.py"
        command = [sys.executable, str(script), "--host", "127.0.0.1", "--port", "0"]
        environment = os.environ.copy()
        environment["PYTHONUNBUFFERED"] = "1"
        environment["PYTHONIOENCODING"] = "utf-8"

        foreign_cwd = tempfile.gettempdir()
        # A separate process group lets the test deliver CTRL_BREAK_EVENT on
        # Windows without touching any other process (the service handles it
        # like Ctrl+C and shuts down gracefully).
        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
        process = subprocess.Popen(
            command,
            cwd=foreign_cwd,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creationflags,
        )
        lines: list[str] = []
        port_box: dict[str, int] = {}

        def _read_output() -> None:
            assert process.stdout is not None
            for line in process.stdout:
                lines.append(line.rstrip())
                match = re.search(r"http://127\.0\.0\.1:(\d+)", line)
                if match and "port" not in port_box:
                    port_box["port"] = int(match.group(1))

        reader = threading.Thread(target=_read_output, name="cli-output-reader", daemon=True)
        reader.start()
        try:
            deadline = time.monotonic() + 60.0
            while "port" not in port_box and process.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)
            if "port" not in port_box:
                self.fail(
                    f"Service did not report its listening address (exit code {process.poll()}). "
                    f"Output:\n" + "\n".join(lines)
                )
            port = port_box["port"]
            self.assertGreater(port, 0)
            base_url = f"http://127.0.0.1:{port}"

            health: dict | None = None
            last_error: Exception | None = None
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline:
                try:
                    status, _, body = http_request(base_url, "GET", "/health", timeout=2.0)
                    self.assertEqual(status, 200)
                    health = json.loads(body)
                    break
                except (urllib.error.URLError, OSError) as exc:
                    last_error = exc
                    time.sleep(0.1)
            if health is None:
                self.fail(f"Health endpoint never became reachable: {last_error!r}. Output:\n" + "\n".join(lines))
            self.assertEqual(health["status"], "ok")
            self.assertEqual(health["model"], "random_forest")

            status, _, body = http_request(
                base_url,
                "POST",
                "/predict",
                data=json.dumps(HARD).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                timeout=10.0,
            )
            self.assertEqual(status, 200)
            data = json.loads(body)
            self.assertEqual(data["label"], "too_hard")
            self.assertAlmostEqual(sum(data["probabilities"].values()), 1.0, places=9)
            self.assertIsNone(process.poll(), "service process exited unexpectedly")

            # Graceful stop: Ctrl+C / SIGTERM / CTRL_BREAK_EVENT are handled by
            # the service, which closes its socket and exits with code 0.
            if os.name == "nt":
                ctrl_break = getattr(signal, "CTRL_BREAK_EVENT", None)
                self.assertIsNotNone(ctrl_break)
                process.send_signal(ctrl_break)
            else:
                process.send_signal(signal.SIGTERM)
            try:
                returncode = process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.fail("Service did not stop within 15 s after the graceful stop signal")
            reader.join(timeout=10)
            self.assertEqual(returncode, 0, "Output:\n" + "\n".join(lines))
            self.assertTrue(
                any("Inference service stopped." in line for line in lines),
                "Expected graceful shutdown log line. Output:\n" + "\n".join(lines),
            )
            self.assertTrue(
                any("Interrupt received; shutting down..." in line for line in lines),
                "Expected interrupt log line. Output:\n" + "\n".join(lines),
            )
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
            reader.join(timeout=10)
            if process.stdout is not None:
                process.stdout.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
