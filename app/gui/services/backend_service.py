"""Application service boundary between ViewModels and backend adapters."""

from __future__ import annotations

from dataclasses import dataclass

from app.gui.adapters.ports import AdapterMode
from app.gui.adapters.registry import AdapterBundle, create_adapter_bundle
from app.gui.adapters.unavailable import UnavailableAutomationAdapter
from app.gui.services.api_config import ApiConfig, ApiConnectionMode


@dataclass(frozen=True, slots=True)
class BackendService:
    """Application service facade owning ApiConfig and the active AdapterBundle."""

    config: ApiConfig
    adapters: AdapterBundle

    @classmethod
    def create(
        cls,
        config: ApiConfig | None = None,
        *,
        gui_controller=None,
    ) -> "BackendService":
        cfg = config or ApiConfig.from_env()
        if cfg.mode == ApiConnectionMode.DEMO:
            bundle = create_adapter_bundle(mode=AdapterMode.MOCK)
            return cls(config=cfg, adapters=bundle)
        if cfg.mode == ApiConnectionMode.HTTP:
            from app.gui.adapters.http import (
                HttpActivityAdapter,
                HttpApprovalAdapter,
                HttpArtifactAdapter,
                HttpBackendClient,
                HttpCapabilityAdapter,
                HttpExecutionAdapter,
                HttpWorkspaceAdapter,
            )

            client = HttpBackendClient(cfg)
            bundle = AdapterBundle(
                mode=AdapterMode.LIVE,
                capabilities=HttpCapabilityAdapter(client),
                execution=HttpExecutionAdapter(client),
                approval=HttpApprovalAdapter(client),
                workspace=HttpWorkspaceAdapter(client),
                activity=HttpActivityAdapter(),
                artifacts=HttpArtifactAdapter(client),
                automations=UnavailableAutomationAdapter(),
            )
            return cls(config=cfg, adapters=bundle)
        bundle = create_adapter_bundle(mode=AdapterMode.LIVE, gui_controller=gui_controller)
        return cls(config=cfg, adapters=bundle)
