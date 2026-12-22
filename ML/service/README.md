# Сервис инференса Random Forest

Локальный HTTP-сервис, который отдаёт предсказание сложности по модели
`ML/models/random_forest.joblib` для игрового клиента AdaptiveDifficulty.
Реализация — [`app.py`](app.py); внешних зависимостей сверх уже установленных
(`pandas`, `numpy`, `joblib`, `scikit-learn`) не требуется.

## Запуск

Из корня проекта (виртуальное окружение активировать не нужно):

```bat
.venv\Scripts\python.exe ML\service\app.py --host 127.0.0.1 --port 8765
```

Или двойным кликом по `start_service.bat` в корне проекта (то же самое,
плюс `pause` при ошибке). Аргументы можно переопределить:
`start_service.bat --port 9000`. Остановка — `Ctrl+C` в окне сервиса.

Скрипт можно запускать из любого текущего каталога: путь к модели вычисляется
относительно `app.py`. Логи (старт, каждый запрос, остановка) пишутся в stderr;
на каждое соединение сервер отдаёт `Connection: close`.

## API

Базовый адрес по умолчанию: `http://127.0.0.1:8765`.

### `GET /health`

`200 OK`, `Content-Type: application/json; charset=utf-8`:

```json
{
  "status": "ok",
  "model": "random_forest",
  "features": [
    "health_percent",
    "damage_per_minute",
    "kills_per_minute",
    "accuracy",
    "enemies_nearby"
  ]
}
```

### `POST /predict`

Заголовок `Content-Type: application/json` (параметр `charset=utf-8` допустим).
Тело — JSON-объект ровно с пятью обязательными числовыми признаками; лишние
поля игнорируются.

```json
{
  "health_percent": 60,
  "damage_per_minute": 18,
  "kills_per_minute": 5,
  "accuracy": 0.6,
  "enemies_nearby": 4
}
```

`200 OK`, `Content-Type: application/json; charset=utf-8`:

```json
{
  "label": "balanced",
  "probabilities": {"balanced": 1.0, "too_easy": 0.0, "too_hard": 0.0},
  "confidence": 1.0,
  "input": {
    "health_percent": 60.0,
    "damage_per_minute": 18.0,
    "kills_per_minute": 5.0,
    "accuracy": 0.6,
    "enemies_nearby": 4.0
  }
}
```

* `label` — предсказанный класс: `too_easy`, `balanced` или `too_hard`.
* `probabilities` — вероятности всех трёх классов (`predict_proba`), сумма ≈ 1.
* `confidence` — вероятность предсказанного класса (`max(probabilities)`).
* `input` — фактически поданные модели значения после приведения к `float`
  и клиппинга по верхней границе обучающего диапазона.

Эталонные ситуации (`ML/scripts/predict_model.py`):

| Ситуация | health | damage | kills | accuracy | enemies | Ответ |
|---|---:|---:|---:|---:|---:|---|
| easy | 90 | 4 | 9 | 0.80 | 2 | `too_easy` |
| balanced | 60 | 18 | 5 | 0.60 | 4 | `balanced` |
| hard | 25 | 35 | 2 | 0.35 | 7 | `too_hard` |

## Валидация и клиппинг

| Признак | Диапазон обучения |
|---|---|
| `health_percent` | 0 … 100 |
| `damage_per_minute` | 0 … 60 |
| `kills_per_minute` | 0 … 15 |
| `accuracy` | 0 … 1 |
| `enemies_nearby` | 0 … 10 |

* Тело — только JSON-объект (не массив, строка, число, `null`, `bool`).
* Все пять признаков обязательны; отсутствующие перечисляются в тексте ошибки.
* Значение — только настоящее JSON-число: `int`/`float`, **не** `bool`,
  не строка (даже `"90"`), не `null`, не массив/объект.
* Число должно быть конечным (`NaN`, `Infinity`, `-Infinity`, а также
  переполнение вроде `1e400` отклоняются) и неотрицательным.
* Значения выше верхней границы **клиппятся** к ней до инференса и возвращаются
  в `input` уже приведёнными; `-0.0` нормализуется в `0.0`.
  Отрицательные значения не клиппятся, а отклоняются с `400`.
* Тело запроса ограничено 64 KiB (`MAX_BODY_BYTES`), на слишком большое
  сервер отвечает `413` без чтения тела в память.

## Ошибки

Все ошибки — JSON `{"error": "текст"}` с `Content-Type: application/json; charset=utf-8`.

| Код | Когда |
|---|---|
| `400` | пустое/битое JSON-тело, не UTF-8, не объект, нет обязательного поля, нечисловое значение, `bool`, строка, отрицательное число, `NaN`/`Infinity`, нет/неверный/дублирующийся `Content-Length`, неподдерживаемый `Transfer-Encoding` |
| `404` | неизвестный путь (например, `/`, `/predict/`, `/unknown`) |
| `405` | известный путь с неподдерживаемым методом; заголовок `Allow` сообщает допустимый метод |
| `413` | `Content-Length` больше 64 KiB |
| `415` | отсутствует или не равен `application/json` заголовок `Content-Type` |
| `500` | непредвиденная внутренняя ошибка (в лог пишется traceback) |
| `501` | неизвестный HTTP-метод (например, `BREW`); также JSON-ошибка |

## Проверка вручную

```powershell
Invoke-RestMethod http://127.0.0.1:8765/health
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/predict `
  -ContentType 'application/json' `
  -Body '{"health_percent":25,"damage_per_minute":35,"kills_per_minute":2,"accuracy":0.35,"enemies_nearby":7}'
```

```bash
curl http://127.0.0.1:8765/health
curl -X POST http://127.0.0.1:8765/predict \
  -H "Content-Type: application/json" \
  -d '{"health_percent":90,"damage_per_minute":4,"kills_per_minute":9,"accuracy":0.8,"enemies_nearby":2}'
```

## Тесты

Из корня проекта:

```bat
.venv\Scripts\python.exe -m unittest discover -s ML/tests -v
```

`ML/tests/test_service.py` поднимает настоящий `ThreadingHTTPServer` в фоновом
потоке на `127.0.0.1:0` (свободный порт), ходит в него через
`urllib.request`/`http.client`/сокеты и в `tearDownClass` обязательно вызывает
`shutdown()`, `join()` и `server_close()`. Отдельный тест запускает `app.py`
как подпроцесс из чужого рабочего каталога, проверяет `/health` и `/predict`,
а затем корректно останавливает его (`CTRL_BREAK_EVENT` в Windows, `SIGTERM`
в POSIX): сервис пишет `Inference service stopped.` и завершается с кодом `0`.
`Ctrl+C` (`KeyboardInterrupt`) приводит к тому же корректному завершению.
