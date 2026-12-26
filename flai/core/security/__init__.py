"""Controles de segurança do FLAI (ver auditoria SEC-01..SEC-04)."""

from .paths import UnsafePathError, safe_name, safe_join
from .action_policy import ActionPolicy, Decision, RiskLevel, PolicyResult
from .urls import UnsafeURLError, validate_remote_url
from .modules import UnsafeModuleError, validate_module_path, BUILTIN_AGENT_PREFIX

__all__ = [
    "UnsafePathError",
    "safe_name",
    "safe_join",
    "ActionPolicy",
    "Decision",
    "RiskLevel",
    "PolicyResult",
    "UnsafeURLError",
    "validate_remote_url",
    "UnsafeModuleError",
    "validate_module_path",
    "BUILTIN_AGENT_PREFIX",
]
