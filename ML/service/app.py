#!/usr/bin/env python3
"""Local HTTP inference service for the AdaptiveDifficulty Random Forest model.

The service exposes two endpoints on a local HTTP server:

* ``GET  /health``  -- liveness probe and model metadata;
* ``POST /predict`` -- difficulty prediction for one game session.

Run it from the project virtual environment (from any working directory)::

    .venv\\Scripts\\python.exe ML\\service\\app.py [--host 127.0.0.1] [--port 8765]

The module is also importable: :func:`load_predictor`, :func:`make_server`,
:func:`validate_payload` and :func:`parse_json_body` are used by the tests.
Only the Python standard library plus the already installed joblib / numpy /
pandas (and the scikit-learn model loaded through joblib) are required.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import signal
import sys
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import joblib
import numpy as np
import pandas as pd

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

LOGGER_NAME = "adaptive_difficulty.service"
logger = logging.getLogger(LOGGER_NAME)

SERVICE_DIR = Path(__file__).resolve().parent
ML_DIR = SERVICE_DIR.parent
PROJECT_ROOT = ML_DIR.parent
#: Model location is anchored to this file, never to the current working dir.
DEFAULT_MODEL_PATH = ML_DIR / "models" / "random_forest.joblib"

MODEL_NAME = "random_forest"

#: Class labels the service knows how to report (the model may order them
#: differently in ``classes_``; probabilities are always emitted by name).
EXPECTED_CLASSES = ("balanced", "too_easy", "too_hard")

#: Feature order used to build the DataFrame passed to the model.  It matches
#: ``model.feature_names_in_`` and avoids scikit-learn feature-name warnings.
FEATURES = (
    "health_percent",
    "damage_per_minute",
    "kills_per_minute",
    "accuracy",
    "enemies_nearby",
)

#: Training ranges (min, max).  Values below the lower bound are rejected;
#: values above the upper bound are clipped to the training range.
FEATURE_RANGES: dict[str, tuple[float, float]] = {
    "health_percent": (0.0, 100.0),
    "damage_per_minute": (0.0, 60.0),
    "kills_per_minute": (0.0, 15.0),
    "accuracy": (0.0, 1.0),
    "enemies_nearby": (0.0, 10.0),
}

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765

#: Maximum accepted request body (bytes).  A valid /predict body is < 300 B.
MAX_BODY_BYTES = 64 * 1024
#: Oversized bodies up to this size are drained (discarded in chunks) before
#: answering 413, so that well-behaved clients reliably receive the response.
_MAX_DRAIN_BYTES = 1024 * 1024
_DRAIN_CHUNK_BYTES = 16 * 1024

#: Per-connection socket timeout (seconds) so a stalled client cannot pin a
#: worker thread forever.
REQUEST_TIMEOUT_SECONDS = 30.0


# --------------------------------------------------------------------------- #
# Errors
# --------------------------------------------------------------------------- #


class ModelLoadError(RuntimeError):
    """Raised when the joblib model is missing, unreadable or incompatible."""


class RequestValidationError(ValueError):
    """Raised when a request body is not valid JSON or fails feature validation."""


# --------------------------------------------------------------------------- #
# JSON parsing and feature validation
# --------------------------------------------------------------------------- #


def _json_type_name(value: Any) -> str:
    """Human-readable JSON type name for error messages."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _reject_non_finite_constant(token: str) -> Any:
    """``json.loads`` hook: reject the non-standard NaN/Infinity literals."""
    raise ValueError(f"non-finite number {token} is not allowed")


def parse_json_body(raw: bytes) -> Any:
    """Decode a UTF-8 JSON request body strictly.

    * invalid UTF-8, malformed JSON, trailing data and the non-standard
      ``NaN`` / ``Infinity`` literals are rejected with
      :class:`RequestValidationError`;
    * duplicate keys are accepted with the usual "last one wins" semantics;
    * the caller is responsible for checking that the result is an object.
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RequestValidationError("Request body must be valid UTF-8 encoded JSON") from exc
    if not text.strip():
        raise RequestValidationError("Request body is empty; expected a JSON object")
    try:
        return json.loads(text, parse_constant=_reject_non_finite_constant)
    except json.JSONDecodeError as exc:
        raise RequestValidationError(
            f"Malformed JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})"
        ) from exc
    except (ValueError, RecursionError) as exc:
        raise RequestValidationError(f"Invalid JSON: {exc}") from exc


def validate_feature(name: str, raw: Any) -> float:
    """Validate one feature value and return its clipped ``float`` value.

    Only finite, non-negative JSON numbers are accepted.  Booleans, numeric
    strings, ``null``, arrays and objects are rejected (strict validation).
    Values above the training maximum are clipped to that maximum.
    """
    lower, upper = FEATURE_RANGES[name]

    # bool is a subclass of int in Python: reject it explicitly first.
    if isinstance(raw, bool):
        raise RequestValidationError(f"Field '{name}' must be a number, not a boolean")
    if not isinstance(raw, (int, float)):
        raise RequestValidationError(
            f"Field '{name}' must be a number, got {_json_type_name(raw)}"
        )
    if isinstance(raw, float) and not math.isfinite(raw):
        raise RequestValidationError(
            f"Field '{name}' must be a finite number (NaN and Infinity are not allowed)"
        )
    if raw < lower:
        raise RequestValidationError(f"Field '{name}' must be non-negative")
    if raw > upper:
        return float(upper)

    value = float(raw)
    if value == 0.0:
        # Normalise -0.0 (JSON "-0.0") to a plain 0.0.
        value = 0.0
    return value


def validate_payload(payload: Any) -> dict[str, float]:
    """Validate a decoded JSON payload and return clipped feature values.

    The payload must be a JSON object containing all five required features.
    Unknown extra fields are ignored.  ``RequestValidationError`` is raised
    with a user-facing message for any violation.
    """
    if not isinstance(payload, dict):
        raise RequestValidationError(
            "JSON body must be an object with feature fields, got "
            f"{_json_type_name(payload)}"
        )

    missing = [name for name in FEATURES if name not in payload]
    if missing:
        raise RequestValidationError("Missing required field(s): " + ", ".join(missing))

    return {name: validate_feature(name, payload[name]) for name in FEATURES}


# --------------------------------------------------------------------------- #
# Model wrapper
# --------------------------------------------------------------------------- #


class Predictor:
    """Thread-safe inference wrapper around the fitted classifier.

    The model is loaded once and shared by all request-handling threads.
    A lock serialises calls into scikit-learn / joblib so that concurrent
    requests cannot oversubscribe the model's internal thread pool.
    """

    def __init__(self, model: Any, model_path: Path | None = None) -> None:
        if not hasattr(model, "predict_proba") or not hasattr(model, "classes_"):
            raise ModelLoadError(
                "Loaded object is not a fitted classifier with predict_proba() and classes_"
            )

        classes = [str(label) for label in np.asarray(model.classes_).ravel().tolist()]
        if len(classes) != len(set(classes)) or set(classes) != set(EXPECTED_CLASSES):
            raise ModelLoadError(
                f"Unexpected model classes {classes!r}; expected exactly {list(EXPECTED_CLASSES)!r}"
            )

        n_features = getattr(model, "n_features_in_", None)
        if n_features != len(FEATURES):
            raise ModelLoadError(
                f"Model expects {n_features!r} features, but the service provides {len(FEATURES)}"
            )

        # Respect the model's training column order (and verify it is the
        # same set of features) so scikit-learn never warns about names.
        feature_names = getattr(model, "feature_names_in_", None)
        if feature_names is not None:
            names = tuple(str(name) for name in np.asarray(feature_names).tolist())
            if len(names) != len(FEATURES) or set(names) != set(FEATURES):
                raise ModelLoadError(
                    f"Model feature names {list(names)!r} do not match service features {list(FEATURES)!r}"
                )
            self.model_features: tuple[str, ...] = names
        else:
            self.model_features = FEATURES

        self.model = model
        self.model_path = model_path
        self.classes: tuple[str, ...] = tuple(classes)
        self._lock = threading.Lock()

    def health(self) -> dict[str, Any]:
        """Payload for ``GET /health``."""
        return {"status": "ok", "model": MODEL_NAME, "features": list(FEATURES)}

    def predict(self, clipped: dict[str, float]) -> dict[str, Any]:
        """Predict difficulty for already validated/clipped feature values."""
        row = {name: float(clipped[name]) for name in self.model_features}
        frame = pd.DataFrame([row], columns=list(self.model_features))

        with self._lock:
            probabilities = np.asarray(self.model.predict_proba(frame), dtype=float)

        if probabilities.ndim != 2 or probabilities.shape != (1, len(self.classes)):
            raise RuntimeError(
                f"Model returned probabilities with unexpected shape {probabilities.shape!r}"
            )
        row_probabilities = probabilities[0]
        if not np.all(np.isfinite(row_probabilities)):
            raise RuntimeError("Model returned non-finite probabilities")

        best_index = int(np.argmax(row_probabilities))
        label = self.classes[best_index]

        return {
            "label": label,
            "probabilities": {
                class_name: float(probability)
                for class_name, probability in zip(self.classes, row_probabilities)
            },
            "confidence": float(row_probabilities[best_index]),
            "input": {name: float(clipped[name]) for name in FEATURES},
        }


def load_predictor(model_path: str | Path | None = None) -> Predictor:
    """Load and validate the Random Forest model.

    ``model_path=None`` uses :data:`DEFAULT_MODEL_PATH`, which is resolved
    relative to this module, not to the current working directory.
    """
    path = Path(model_path).expanduser() if model_path is not None else DEFAULT_MODEL_PATH
    try:
        path = path.resolve()
    except OSError:
        pass
    if not path.is_file():
        raise ModelLoadError(f"Model file not found: {path}")
    try:
        model = joblib.load(path)
    except Exception as exc:  # corrupt file, missing sklearn, unpickling error, ...
        raise ModelLoadError(f"Could not load model from {path}: {exc}") from exc
    return Predictor(model, model_path=path)


# --------------------------------------------------------------------------- #
# HTTP layer
# --------------------------------------------------------------------------- #


class RequestHandler(BaseHTTPRequestHandler):
    """HTTP/1.1 handler implementing the JSON API.

    Responses always carry ``Content-Length`` and ``Connection: close``; the
    server handles one request per connection, which keeps malformed or
    oversized requests from desynchronising a persistent connection.
    """

    protocol_version = "HTTP/1.1"
    server_version = "AdaptiveDifficultyInference/1.0"
    timeout = REQUEST_TIMEOUT_SECONDS

    # -- small helpers ----------------------------------------------------- #

    def version_string(self) -> str:
        return self.server_version

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 (stdlib signature)
        # Route the stdlib's own request/error logging to our logger at DEBUG.
        # Concise access logs are emitted by _send_json at INFO.
        logger.debug("%s - %s", self.address_string(), format % args)

    @property
    def predictor(self) -> Predictor:
        return self.server.predictor  # type: ignore[attr-defined]

    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> None:
        """Serialise ``payload`` as JSON and send it with the given status."""
        # Serialise first: if this raises, nothing has been written yet.
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")

        self._response_started = True
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
                self.wfile.flush()
        except OSError:
            # Client went away (broken pipe / reset): nothing sensible to send.
            logger.debug("Client disconnected before the response was delivered")
            self.close_connection = True
            return

        try:
            reason = HTTPStatus(status).phrase
        except ValueError:
            reason = ""
        logger.info(
            '%s "%s %s" %d %s',
            self.address_string(),
            self.command or "-",
            self.path or "-",
            status,
            reason,
        )

    # -- JSON errors for protocol-level failures --------------------------- #

    def send_error(
        self,
        code: int,
        message: str | None = None,
        explain: str | None = None,
    ) -> None:
        """Replace the stdlib HTML error pages with ``{"error": "..."}``."""
        try:
            default_message = self.responses[code][0]
        except (KeyError, AttributeError):
            default_message = "Error"
        text = message or default_message
        logger.debug("Protocol-level error %s: %s", code, text)
        self.close_connection = True
        try:
            self._send_json(int(code), {"error": str(text)})
        except Exception:  # pragma: no cover - last-resort safety net
            logger.debug("Could not send JSON error response", exc_info=True)

    # -- routing ----------------------------------------------------------- #

    def do_GET(self) -> None:  # noqa: N802 (stdlib naming)
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def do_PUT(self) -> None:  # noqa: N802
        self._dispatch("PUT")

    def do_PATCH(self) -> None:  # noqa: N802
        self._dispatch("PATCH")

    def do_DELETE(self) -> None:  # noqa: N802
        self._dispatch("DELETE")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._dispatch("OPTIONS")

    def do_HEAD(self) -> None:  # noqa: N802
        self._dispatch("HEAD")

    def _dispatch(self, method: str) -> None:
        self._response_started = False
        # One request per connection: any unread request body can never be
        # mistaken for the next request line.
        self.close_connection = True
        try:
            try:
                path = urlsplit(self.path).path
            except ValueError:
                self._send_json(400, {"error": "Invalid request path"})
                return

            if path == "/health":
                if method != "GET":
                    self._discard_small_body()
                    self._send_json(
                        405,
                        {"error": f"Method {method} is not allowed for /health; use GET"},
                        {"Allow": "GET"},
                    )
                    return
                self._send_json(200, self.predictor.health())
                return

            if path == "/predict":
                if method != "POST":
                    self._discard_small_body()
                    self._send_json(
                        405,
                        {"error": f"Method {method} is not allowed for /predict; use POST"},
                        {"Allow": "POST"},
                    )
                    return
                self._handle_predict()
                return

            shown_path = path if len(path) <= 200 else path[:200] + "..."
            self._discard_small_body()
            self._send_json(404, {"error": f"Path not found: {shown_path}"})
        except Exception:
            logger.exception("Unhandled error while processing %s %s", method, self.path)
            if not self._response_started:
                self._send_json(500, {"error": "Internal server error"})
            else:
                self.close_connection = True

    # -- POST /predict ----------------------------------------------------- #

    def _handle_predict(self) -> None:
        # 1. Media type: must be application/json (parameters such as
        #    charset=utf-8 are allowed and ignored).
        content_type = self.headers.get("Content-Type")
        media_type = (content_type or "").split(";", 1)[0].strip().lower()
        if media_type != "application/json":
            self._discard_small_body()
            self._send_json(
                415,
                {
                    "error": "Unsupported Content-Type: expected application/json "
                    f"(got {content_type!r})"
                },
            )
            return

        # 2. Framing: only a single, valid Content-Length body is supported.
        if self.headers.get("Transfer-Encoding"):
            self._send_json(
                400,
                {"error": "Transfer-Encoding is not supported; send a Content-Length request body"},
            )
            return

        length_values = self.headers.get_all("Content-Length") or []
        if len(length_values) == 0:
            self._send_json(400, {"error": "Content-Length header is required"})
            return
        if len(length_values) > 1:
            self._send_json(400, {"error": "Multiple Content-Length headers are not allowed"})
            return
        raw_length = length_values[0].strip()
        try:
            content_length = int(raw_length, 10)
        except ValueError:
            self._send_json(400, {"error": f"Invalid Content-Length header: {raw_length!r}"})
            return
        if content_length < 0:
            self._send_json(400, {"error": f"Invalid Content-Length header: {raw_length!r}"})
            return

        # 3. Size guard: refuse oversized bodies before reading them into memory.
        if content_length > MAX_BODY_BYTES:
            self._drain_oversized_body(content_length)
            self._send_json(
                413,
                {
                    "error": f"Request body too large: {content_length} bytes "
                    f"exceeds the limit of {MAX_BODY_BYTES} bytes"
                },
            )
            return

        # 4. Read the body and run strict validation.
        body = self.rfile.read(content_length)
        if len(body) != content_length:
            self._send_json(400, {"error": "Incomplete request body"})
            return

        try:
            payload = parse_json_body(body)
            clipped = validate_payload(payload)
        except RequestValidationError as exc:
            self._send_json(400, {"error": str(exc)})
            return

        # 5. Inference.
        result = self.predictor.predict(clipped)
        self._send_json(200, result)

    def _discard_small_body(self) -> None:
        """Best-effort discard of a small body before an early error response.

        When an error (404/405/415) is returned without consuming the request
        body, closing the socket with unread data can reset the connection and
        make the client lose the error response.  Reading and discarding a
        bounded Content-Length body first lets well-behaved clients reliably
        receive the JSON error.  Anything unusual (chunked encoding, missing or
        ambiguous/invalid/oversized length) is left alone and simply closed.
        """
        if self.headers.get("Transfer-Encoding"):
            return
        length_values = self.headers.get_all("Content-Length") or []
        if len(length_values) != 1:
            return
        try:
            length = int(length_values[0].strip(), 10)
        except ValueError:
            return
        if length <= 0 or length > MAX_BODY_BYTES:
            return
        remaining = length
        try:
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, _DRAIN_CHUNK_BYTES))
                if not chunk:
                    break
                remaining -= len(chunk)
        except OSError:
            logger.debug("Connection error while discarding a small request body")

    def _drain_oversized_body(self, content_length: int) -> None:
        """Discard a modestly oversized body so the client can read the 413.

        Reading and discarding in fixed-size chunks uses O(1) memory.  For
        huge declared lengths the connection is simply closed after the 413.
        Any socket error/timeout is ignored -- the 413 is still sent.
        """
        if content_length > _MAX_DRAIN_BYTES:
            return
        remaining = content_length
        try:
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, _DRAIN_CHUNK_BYTES))
                if not chunk:
                    break
                remaining -= len(chunk)
        except OSError:
            logger.debug("Connection error while draining an oversized request body")


class InferenceServer(ThreadingHTTPServer):
    """Threaded HTTP server holding the shared :class:`Predictor`."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_class: type[RequestHandler] = RequestHandler,
        *,
        predictor: Predictor,
    ) -> None:
        # Set the attribute before super().__init__() binds and activates the
        # listening socket, so it is present before any request can arrive.
        self.predictor = predictor
        super().__init__(server_address, handler_class)


def make_server(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    predictor: Predictor | None = None,
    model_path: str | Path | None = None,
) -> InferenceServer:
    """Create (bind) an :class:`InferenceServer` without starting its loop.

    Pass ``port=0`` to let the OS pick a free port; the actual port is then
    available as ``server.server_address[1]``.  The caller is responsible for
    running ``serve_forever()`` (in a thread or in the main thread) and for
    calling ``shutdown()`` / ``server_close()``.
    """
    if predictor is None:
        predictor = load_predictor(model_path)
    return InferenceServer((host, port), RequestHandler, predictor=predictor)


# --------------------------------------------------------------------------- #
# CLI entry point
# --------------------------------------------------------------------------- #


def configure_logging(level: int = logging.INFO) -> None:
    """Configure concise logging to stderr (called only by the CLI entry point)."""
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stderr,
    )


def _port_number(value: str) -> int:
    try:
        port = int(value, 10)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"port must be an integer, got {value!r}") from exc
    if not 0 <= port <= 65535:
        raise argparse.ArgumentTypeError(f"port must be in range 0..65535, got {port}")
    return port


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="app.py",
        description="Local HTTP inference service for the AdaptiveDifficulty Random Forest model.",
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"interface to bind (default: {DEFAULT_HOST})",
    )
    parser.add_argument(
        "--port",
        type=_port_number,
        default=DEFAULT_PORT,
        help=f"TCP port to listen on, 0 picks a free port (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--model",
        default=None,
        help=f"optional path to a .joblib model (default: {DEFAULT_MODEL_PATH})",
    )
    return parser


def _install_shutdown_signals() -> None:
    """Turn termination signals into ``KeyboardInterrupt`` for a clean stop.

    ``Ctrl+C`` already raises ``KeyboardInterrupt``.  Handling ``SIGTERM``
    (POSIX ``kill``, some process managers) and ``SIGBREAK`` (Windows
    ``CTRL_BREAK_EVENT``) the same way lets the ``finally`` block in
    :func:`main` close the listening socket and log the shutdown.
    Silently skipped when the platform lacks the signal or the service was
    embedded in a non-main thread.
    """

    def _raise_keyboard_interrupt(signum: int, frame: Any) -> None:
        raise KeyboardInterrupt

    for name in ("SIGTERM", "SIGBREAK"):
        signum = getattr(signal, name, None)
        if signum is None:
            continue
        try:
            signal.signal(signum, _raise_keyboard_interrupt)
        except (ValueError, OSError):
            pass


def main(argv: list[str] | None = None) -> int:
    """Run the service until interrupted.  Returns the process exit code."""
    args = build_arg_parser().parse_args(argv)
    configure_logging()
    log = logging.getLogger(LOGGER_NAME)

    try:
        predictor = load_predictor(args.model)
    except ModelLoadError as exc:
        log.error("Cannot start the inference service: %s", exc)
        return 1

    try:
        server = make_server(args.host, args.port, predictor=predictor)
    except OSError as exc:
        log.error("Cannot bind to %s:%s: %s", args.host, args.port, exc)
        return 1

    bound_host, bound_port = server.server_address[0], server.server_address[1]
    shown_host = f"[{bound_host}]" if ":" in str(bound_host) else str(bound_host)
    log.info(
        "AdaptiveDifficulty inference service started (model=%s, classes=%s)",
        MODEL_NAME,
        ", ".join(predictor.classes),
    )
    log.info(
        "Listening on http://%s:%d  [GET /health, POST /predict]. Press Ctrl+C to stop.",
        shown_host,
        bound_port,
    )

    _install_shutdown_signals()
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        log.info("Interrupt received; shutting down...")
    finally:
        # server_close() releases the listening socket.  shutdown() is only
        # needed when serve_forever() runs in another thread; calling it here
        # (same thread) would deadlock.
        server.server_close()
        log.info("Inference service stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
