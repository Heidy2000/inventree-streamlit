"""Códigos de estado.

Los valores numéricos replican los de InvenTree (stock/status_codes.py, order/status_codes.py,
build/status_codes.py) para facilitar una futura migración de datos entre ambos sistemas.
Los estados de requisición son propios de esta aplicación (InvenTree no tiene requisiciones).
"""

from enum import IntEnum


class LabeledEnum(IntEnum):
    """IntEnum con etiqueta en español."""

    @property
    def label(self) -> str:
        return self._labels().get(self.value, self.name)

    @classmethod
    def _labels(cls) -> dict[int, str]:
        return {}

    @classmethod
    def choices(cls) -> dict[int, str]:
        return {m.value: m.label for m in cls}

    @classmethod
    def label_of(cls, value) -> str:
        try:
            return cls(value).label
        except ValueError:
            return str(value)


class StockStatus(LabeledEnum):
    OK = 10
    ATTENTION = 50
    DAMAGED = 55
    DESTROYED = 60
    REJECTED = 65
    LOST = 70
    QUARANTINED = 75
    RETURNED = 85

    @classmethod
    def _labels(cls):
        return {10: "OK", 50: "Requiere atención", 55: "Dañado", 60: "Destruido",
                65: "Rechazado", 70: "Perdido", 75: "En cuarentena", 85: "Devuelto"}


# Igual que StockStatusGroups.AVAILABLE_CODES en InvenTree
AVAILABLE_STOCK_CODES = [StockStatus.OK, StockStatus.ATTENTION, StockStatus.DAMAGED, StockStatus.RETURNED]


class StockHistoryCode(LabeledEnum):
    CREATED = 1
    EDITED = 5
    ASSIGNED_SERIAL = 6
    STOCK_COUNT = 10
    STOCK_ADD = 11
    STOCK_REMOVE = 12
    STOCK_SERIALIZED = 13
    STOCK_MOVE = 20
    STOCK_UPDATE = 25
    SPLIT_FROM_PARENT = 40
    SPLIT_CHILD_ITEM = 42
    BUILD_OUTPUT_COMPLETED = 55
    BUILD_CONSUMED = 57
    SHIPPED_AGAINST_SALES_ORDER = 60
    RECEIVED_AGAINST_PURCHASE_ORDER = 70
    SENT_TO_CUSTOMER = 100

    @classmethod
    def _labels(cls):
        return {
            1: "Ítem creado", 5: "Ítem editado", 6: "Número de serie asignado",
            10: "Conteo de inventario", 11: "Entrada manual", 12: "Salida manual",
            13: "Serializado", 20: "Cambio de ubicación", 25: "Estado actualizado",
            40: "Dividido desde ítem padre", 42: "Ítem hijo separado",
            55: "Producido por orden de construcción", 57: "Consumido por orden de construcción",
            60: "Despachado contra orden de venta", 70: "Recibido contra orden de compra",
            100: "Enviado al cliente",
        }


class PurchaseOrderStatus(LabeledEnum):
    PENDING = 10
    PLACED = 20
    ON_HOLD = 25
    COMPLETE = 30
    CANCELLED = 40

    @classmethod
    def _labels(cls):
        return {10: "Pendiente", 20: "Emitida", 25: "En espera", 30: "Completa", 40: "Cancelada"}


OPEN_PO_CODES = [PurchaseOrderStatus.PENDING, PurchaseOrderStatus.PLACED, PurchaseOrderStatus.ON_HOLD]


class SalesOrderStatus(LabeledEnum):
    PENDING = 10
    IN_PROGRESS = 15
    SHIPPED = 20
    ON_HOLD = 25
    COMPLETE = 30
    CANCELLED = 40

    @classmethod
    def _labels(cls):
        return {10: "Pendiente", 15: "En proceso", 20: "Despachada", 25: "En espera",
                30: "Completa", 40: "Cancelada"}


class BuildStatus(LabeledEnum):
    PENDING = 10
    PRODUCTION = 20
    ON_HOLD = 25
    CANCELLED = 30
    COMPLETE = 40

    @classmethod
    def _labels(cls):
        return {10: "Pendiente", 20: "En producción", 25: "En espera", 30: "Cancelada", 40: "Completa"}


class RequisitionStatus(LabeledEnum):
    """Propio de esta aplicación."""

    DRAFT = 10
    SUBMITTED = 20
    APPROVED = 30
    REJECTED = 40
    ORDERED = 50
    CANCELLED = 60

    @classmethod
    def _labels(cls):
        return {10: "Borrador", 20: "Pendiente de aprobación", 30: "Aprobada", 40: "Rechazada",
                50: "Convertida en OC", 60: "Cancelada"}


class Role:
    """Roles de usuario (simplificación de los RuleSet de InvenTree)."""

    ADMIN = "admin"
    APPROVER = "aprobador"
    OPERATOR = "operador"
    REQUESTER = "solicitante"
    VIEWER = "lector"

    LABELS = {
        ADMIN: "Administrador",
        APPROVER: "Aprobador",
        OPERATOR: "Operador de inventario y compras",
        REQUESTER: "Solicitante (solo requisiciones)",
        VIEWER: "Solo lectura",
    }
    ALL = list(LABELS)


UNITS = ["und", "kg", "g", "t", "l", "ml", "m", "cm", "mm", "m2", "m3", "caja", "paquete", "rollo",
         "par", "juego", "galón", "hora"]
