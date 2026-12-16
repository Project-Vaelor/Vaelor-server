import json
import math
from typing import Any


class InvalidMessage(ValueError):
    """Некорректное входящее сообщение."""


class MessageValidationError(ValueError):
    """Сообщение не прошло проверку схемы."""


def _reject_constant(value: str) -> None:
    raise InvalidMessage(f"Недопустимое JSON-значение: {value}")


def _parse_finite_float(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise InvalidMessage("Не-конечное число в JSON")
    return parsed


def loads_strict_json(raw: str | bytes) -> Any:
    try:
        return json.loads(
            raw,
            parse_constant=_reject_constant,
            parse_float=_parse_finite_float,
        )
    except InvalidMessage:
        raise
    except (ValueError, TypeError, RecursionError) as exc:
        raise InvalidMessage("Некорректный JSON") from exc


def dumps_strict_json(message: dict) -> str:
    return json.dumps(message, allow_nan=False)
