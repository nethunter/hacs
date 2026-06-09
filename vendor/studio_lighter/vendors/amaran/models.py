"""Amaran model helpers.

The canonical implementations still live in ``studio_lighter.models`` while
the package is being split; this module provides the new vendor-scoped import
path for Home Assistant and future backends.
"""

from ...models import (
    GENERIC_DEVICE_NAMES,
    MODEL_ALIASES,
    SUPPORTED_MODELS,
    UNKNOWN_MODEL,
    deduce_model_from_device_name,
    is_generic_device_name,
    normalize_model_label,
    resolve_provision_identity,
)

__all__ = [
    "GENERIC_DEVICE_NAMES",
    "MODEL_ALIASES",
    "SUPPORTED_MODELS",
    "UNKNOWN_MODEL",
    "deduce_model_from_device_name",
    "is_generic_device_name",
    "normalize_model_label",
    "resolve_provision_identity",
]
