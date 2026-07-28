from src.core.exceptions.base import AppException


class BusinessException(AppException):
    """Base exception for all business rules violations."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message, status_code=status_code)


class ValidationException(BusinessException):
    def __init__(self, message: str = "Validation failed"):
        super().__init__(message, status_code=400)


class CollectionCaseAlreadyExistsException(BusinessException):
    def __init__(
        self, message: str = "Collection case already exists for this invoice"
    ):
        super().__init__(message, status_code=409)


class PromiseValidationException(BusinessException):
    def __init__(self, message: str = "Promise to pay validation failed"):
        super().__init__(message, status_code=400)


class CollectionCaseNotFoundException(BusinessException):
    def __init__(self, message: str = "Collection case not found"):
        super().__init__(message, status_code=404)


class ReminderGenerationException(BusinessException):
    def __init__(self, message: str = "Failed to generate reminder"):
        super().__init__(message, status_code=400)


class EscalationException(BusinessException):
    def __init__(self, message: str = "Escalation rules error"):
        super().__init__(message, status_code=400)


class AgingCalculationException(BusinessException):
    def __init__(self, message: str = "Aging calculation failed"):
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


class CustomerNotFoundException(AppException):
    def __init__(self, message: str = "Customer not found"):
        super().__init__(message, status_code=404)


class PaymentNotFoundException(AppException):
    def __init__(self, message: str = "Payment not found"):
        super().__init__(message, status_code=404)


class PurchaseOrderNotFoundException(AppException):
    def __init__(self, message: str = "Purchase order not found"):
        super().__init__(message, status_code=404)


class SourcePdfNotFoundException(AppException):
    def __init__(self, message: str = "Source PDF not found"):
        super().__init__(message, status_code=404)


class PoLinkValidationException(BusinessException):
    def __init__(self, message: str = "Purchase order link validation failed"):
        super().__init__(message, status_code=400)


class GoodsReceiptNoteNotFoundException(AppException):
    def __init__(self, message: str = "Goods receipt note not found"):
        super().__init__(message, status_code=404)


class GrnLinkValidationException(BusinessException):
    def __init__(self, message: str = "GRN link validation failed"):
        super().__init__(message, status_code=400)
