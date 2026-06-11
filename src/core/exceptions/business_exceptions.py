from src.core.exceptions.base import AppException


class ValidationException(AppException):
    def __init__(self, message: str = "Validation failed"):
        super().__init__(message, status_code=400)


class DuplicateInvoiceException(AppException):
    def __init__(self, message: str = "Duplicate invoice number"):
        super().__init__(message, status_code=409)


class InvoiceNotFoundException(AppException):
    def __init__(self, message: str = "Invoice not found"):
        super().__init__(message, status_code=404)


class BatchNotFoundException(AppException):
    def __init__(self, message: str = "Batch not found"):
        super().__init__(message, status_code=404)


class UnauthorizedException(AppException):
    def __init__(self, message: str = "Unauthorized"):
        super().__init__(message, status_code=401)


class ForbiddenException(AppException):
    def __init__(self, message: str = "Forbidden"):
        super().__init__(message, status_code=403)


class ExtractionFailedException(AppException):
    def __init__(self, message: str = "PDF extraction failed"):
        super().__init__(message, status_code=422)


class PaymentUploadNotFoundException(AppException):
    def __init__(self, message: str = "Payment upload not found"):
        super().__init__(message, status_code=404)
