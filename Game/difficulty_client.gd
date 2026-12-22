extends Node

## Асинхронный HTTP-клиент локального Python-сервиса.
## Токен запроса позволяет игнорировать ответы, пришедшие после перезапуска сессии.

signal health_received(token: int)
signal prediction_received(prediction: Dictionary, token: int)
signal request_failed(kind: int, message: String, token: int)

enum RequestKind { NONE, HEALTH, PREDICT }

var base_url: String = "http://127.0.0.1:8765"
var _http: HTTPRequest
var _pending_kind: int = RequestKind.NONE
var _pending_token: int = 0


func _ready() -> void:
	_http = HTTPRequest.new()
	_http.name = "HttpRequest"
	_http.timeout = 2.0
	add_child(_http)
	_http.request_completed.connect(_on_request_completed)


func configure(url: String) -> void:
	base_url = url.trim_suffix("/")


func is_busy() -> bool:
	return _pending_kind != RequestKind.NONE


func check_health(token: int = 0) -> bool:
	if is_busy() or _http == null:
		return false
	_pending_kind = RequestKind.HEALTH
	_pending_token = token
	var error: Error = _http.request(
		base_url + "/health",
		PackedStringArray(),
		HTTPClient.METHOD_GET,
		""
	)
	if error != OK:
		_pending_kind = RequestKind.NONE
		request_failed.emit(RequestKind.HEALTH, "не удалось отправить запрос", token)
		return false
	return true


func predict(features: Dictionary, token: int = 0) -> bool:
	if is_busy() or _http == null:
		return false
	_pending_kind = RequestKind.PREDICT
	_pending_token = token
	var headers: PackedStringArray = PackedStringArray(["Content-Type: application/json"])
	var error: Error = _http.request(
		base_url + "/predict",
		headers,
		HTTPClient.METHOD_POST,
		JSON.stringify(features)
	)
	if error != OK:
		_pending_kind = RequestKind.NONE
		request_failed.emit(RequestKind.PREDICT, "не удалось отправить запрос", token)
		return false
	return true


func _on_request_completed(
	result: int,
	response_code: int,
	_headers: PackedStringArray,
	body: PackedByteArray
) -> void:
	var kind: int = _pending_kind
	var token: int = _pending_token
	_pending_kind = RequestKind.NONE

	if result != HTTPRequest.RESULT_SUCCESS:
		request_failed.emit(kind, "нет соединения с ML-сервисом", token)
		return

	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if response_code != 200:
		var reason: String = "ML-сервис вернул код %d" % response_code
		if typeof(parsed) == TYPE_DICTIONARY and parsed.has("error"):
			reason = str(parsed["error"])
		request_failed.emit(kind, reason, token)
		return

	if typeof(parsed) != TYPE_DICTIONARY:
		request_failed.emit(kind, "ML-сервис вернул некорректный JSON", token)
		return

	var data: Dictionary = parsed
	if kind == RequestKind.HEALTH:
		health_received.emit(token)
	elif kind == RequestKind.PREDICT:
		if not data.has("label"):
			request_failed.emit(kind, "в ответе модели нет поля label", token)
			return
		prediction_received.emit(data, token)
