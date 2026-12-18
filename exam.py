
import itertools
import logging
from functools import wraps

from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

app = Flask(__name__)
app.json.ensure_ascii = False
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
log = logging.getLogger("registry")


# ---------------------------------------------------------------- Доменні винятки
class DomainError(Exception):
    status_code = 500


class ValidationError(DomainError):
    status_code = 400


class PrescriptionNotFound(DomainError):
    status_code = 404


# ---------------------------------------------------------------- Декоратори
def translate_errors(mapping, message):
    """Межа модуля: технічні винятки (KeyError, ValueError...) -> доменні.

    mapping: {технічний_виняток: доменний_виняток}
    """
    def decorator(func):
        @wraps(func)  # зберігаємо __name__, __doc__ тощо
        def wrapper(*args, **kwargs):
            try:
                return func(*args, **kwargs)
            except DomainError:
                raise  # доменні винятки вже зрозумілі, не чіпаємо
            except tuple(mapping) as exc:
                domain_cls = next(d for t, d in mapping.items() if isinstance(exc, t))
                detail = f"відсутнє поле {exc}" if isinstance(exc, KeyError) else exc
                raise domain_cls(f"{message}: {detail}") from exc
        return wrapper
    return decorator


def require_json(func):
    """Перевіряє, що тіло запиту — JSON-об'єкт, і передає його у функцію."""
    @wraps(func)
    def wrapper(*args, **kwargs):
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ValidationError("Тіло запиту має бути JSON-об'єктом")
        return func(data, *args, **kwargs)
    return wrapper


def log_call(func):
    """Логує виклик і його результат (успіх або тип помилки)."""
    @wraps(func)
    def wrapper(*args, **kwargs):
        log.info("%s %s -> %s", request.method, request.path, func.__name__)
        try:
            return func(*args, **kwargs)
        except Exception as exc:
            log.warning("%s завершилась помилкою %s", func.__name__, type(exc).__name__)
            raise
    return wrapper


def handle_errors(func):
    """Перетворює винятки на передбачувані JSON-відповіді."""
    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except DomainError as exc:
            return jsonify(error=type(exc).__name__, message=str(exc)), exc.status_code
        except Exception:
            log.exception("Неочікувана помилка")
            return jsonify(error="InternalError", message="Внутрішня помилка сервера"), 500
    return wrapper


# ---------------------------------------------------------------- Сервісний шар
PRESCRIPTIONS = {}
_ids = itertools.count(1)


@translate_errors(
    {KeyError: ValidationError, ValueError: ValidationError, TypeError: ValidationError},
    "Некоректні дані рецепта",
)
def create_prescription(data):
    patient = str(data["patient"]).strip()
    drug = str(data["drug"]).strip()
    dose_mg = float(data["dose_mg"])  # ValueError / TypeError, якщо не число
    if not patient or not drug or dose_mg <= 0:
        raise ValueError("patient і drug мають бути непорожні, dose_mg > 0")
    pid = next(_ids)
    PRESCRIPTIONS[pid] = {"id": pid, "patient": patient, "drug": drug, "dose_mg": dose_mg}
    return PRESCRIPTIONS[pid]


@translate_errors({KeyError: PrescriptionNotFound}, "Рецепт не знайдено")
def get_prescription(pid):
    return PRESCRIPTIONS[pid]


@translate_errors({KeyError: PrescriptionNotFound}, "Рецепт не знайдено")
def delete_prescription(pid):
    del PRESCRIPTIONS[pid]


@app.route("/prescriptions", methods=["POST"])
@handle_errors
@log_call
@require_json
def add_prescription(data):
    return jsonify(create_prescription(data)), 201


@app.route("/prescriptions", methods=["GET"])
@handle_errors
@log_call
def list_prescriptions():
    return jsonify(list(PRESCRIPTIONS.values()))


@app.route("/prescriptions/<int:pid>", methods=["GET"])
@handle_errors
@log_call
def read_prescription(pid):
    return jsonify(get_prescription(pid))


@app.route("/prescriptions/<int:pid>", methods=["DELETE"])
@handle_errors
@log_call
def remove_prescription(pid):
    delete_prescription(pid)
    return jsonify(deleted=pid)


@app.errorhandler(HTTPException)
def http_error(exc):
    """404/405 від самого Flask теж віддаємо у форматі JSON."""
    return jsonify(error=exc.name.replace(" ", ""), message=exc.description), exc.code


if __name__ == "__main__":
    app.run(debug=True)
