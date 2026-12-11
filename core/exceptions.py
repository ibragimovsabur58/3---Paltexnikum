"""Yagona xato formati: {code, message, errors, request_id}."""
import uuid

from rest_framework.exceptions import APIException, Throttled, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler

CODES = {
    400: "VALIDATION_ERROR", 401: "NOT_AUTHENTICATED", 403: "PERMISSION_DENIED",
    404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 409: "CONFLICT",
    413: "FILE_TOO_LARGE", 415: "UNSUPPORTED_MEDIA_TYPE", 429: "RATE_LIMITED",
}
MESSAGES = {
    400: "Ma'lumotlarni tekshiring",
    401: "Autentifikatsiya talab qilinadi",
    403: "Bu amal uchun ruxsat yo'q",
    404: "Topilmadi",
    405: "Bu metod ruxsat etilmagan",
    409: "Ma'lumotlar ziddiyati",
    413: "Fayl juda katta",
    415: "Qo'llab-quvvatlanmaydigan format",
    429: "So'rovlar soni oshib ketdi, birozdan keyin urinib ko'ring",
}


def get_request_id(request):
    meta = request.META
    return meta.get("HTTP_X_REQUEST_ID") or meta.setdefault("hub.request_id", str(uuid.uuid4()))


def error_body(request, status_code, message=None, errors=None, code=None):
    return {
        "code": code or CODES.get(status_code, "SERVER_ERROR" if status_code >= 500 else "ERROR"),
        "message": message or MESSAGES.get(status_code, "Xatolik yuz berdi"),
        "errors": errors or {},
        "request_id": get_request_id(request),
    }


def error_response(request, status_code, message=None, errors=None, code=None):
    """Qo'lda xato qaytarish uchun (masalan, login 401)."""
    return Response(error_body(request, status_code, message, errors, code), status=status_code)


def custom_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None  # kutilmagan xato: Django 500 beradi
    request, data, status_code = context["request"], response.data, response.status_code
    code = message = None
    errors = {}
    if isinstance(exc, ValidationError):
        errors = data if isinstance(data, dict) else {"non_field_errors": data}
    elif isinstance(exc, Throttled):
        if exc.wait:
            message = f"So'rovlar soni oshib ketdi. {int(exc.wait)} soniyadan keyin urinib ko'ring"
    elif isinstance(data, dict) and data.get("code") == "token_not_valid":
        code, message = "TOKEN_INVALID", "Token yaroqsiz yoki muddati tugagan"
    elif isinstance(exc, APIException) and str(exc.detail) != str(exc.default_detail):
        message = str(exc.detail)  # maxsus matn berilgan bo'lsa, shuni saqlaymiz
    response.data = error_body(request, status_code, message, errors, code)
    return response