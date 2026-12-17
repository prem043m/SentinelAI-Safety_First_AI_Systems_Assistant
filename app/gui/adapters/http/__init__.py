"""HTTP backend client and adapters for /api/v1 integration."""

from app.gui.adapters.http.adapters import (
    HttpActivityAdapter,
    HttpApprovalAdapter,
    HttpArtifactAdapter,
    HttpCapabilityAdapter,
    HttpExecutionAdapter,
    HttpWorkspaceAdapter,
)
from app.gui.adapters.http.client import HttpBackendClient, HttpBackendError

__all__ = [
    "HttpActivityAdapter",
    "HttpApprovalAdapter",
    "HttpArtifactAdapter",
    "HttpBackendClient",
    "HttpBackendError",
    "HttpCapabilityAdapter",
    "HttpExecutionAdapter",
    "HttpWorkspaceAdapter",
]
