"""Dynamic capability discovery and loading."""

from __future__ import annotations

from dataclasses import replace
import importlib
import inspect
import logging
import pkgutil
from typing import TYPE_CHECKING, Iterable, Mapping

from app.planner.capabilities.models import (
    CapabilityCategory,
    ExampleDataset,
    IntentCapability,
    ParameterDefinition,
    ParameterType,
    ToolCapability,
)
from app.planner.capabilities.provider import CapabilityProvider
from app.planner.capabilities.registry import CapabilityRegistry
from app.policy.risk import RiskLevel

if TYPE_CHECKING:
    from app.registry.manifest import CapabilityManifest, OperationSpec
    from app.registry.store import ManifestRegistry

logger = logging.getLogger("SentinelAI.CapabilityLoader")


def _synthesize_intent_capability(
    tool_name: str,
    op: OperationSpec,
    category: CapabilityCategory,
) -> IntentCapability:
    """Create minimal IntentCapability metadata when no Python CapabilityProvider exists."""
    params: list[ParameterDefinition] = []
    for param_name, meta in op.params_schema.items():
        if isinstance(meta, Mapping):
            desc = str(meta.get("description") or param_name)
            required = bool(meta.get("required", False))
        else:
            desc = str(meta) if meta else param_name
            required = False
        params.append(
            ParameterDefinition(
                name=param_name,
                type=ParameterType.STRING,
                description=desc,
                required=required,
            )
        )

    return IntentCapability(
        id=f"{tool_name}.{op.intent}",
        name=op.intent,
        description=op.description or f"Execute {op.intent} via {tool_name}",
        tool_name=tool_name,
        category=category,
        version="1.0.0",
        priority=50,
        preferred=False,
        tags=(tool_name, op.intent),
        parameters=tuple(params),
        examples=ExampleDataset(examples=()),
        requires_confirmation=op.confirmation,
        side_effects=op.risk in (RiskLevel.MEDIUM, RiskLevel.HIGH, RiskLevel.CRITICAL),
        risk_level=op.risk.value.lower(),
    )


class CapabilityLoader:
    """Discovers and populates a CapabilityRegistry from tool capability modules."""

    def load_providers(self, providers: Iterable[CapabilityProvider]) -> CapabilityRegistry:
        """Construct a CapabilityRegistry from an explicit list of providers."""
        registry = CapabilityRegistry()
        for provider in providers:
            registry.register(provider.build())
        return registry

    def discover_and_load(
        self,
        package_name: str = "app.tools",
        manifest_registry: ManifestRegistry | None = None,
    ) -> CapabilityRegistry:
        """Scan a Python package for capability modules and unify with ManifestRegistry.

        Looks for subpackages in `app.tools` containing a `capability` module
        and filters/syncs discovered capabilities against the authoritative
        ``ManifestRegistry``.
        """
        if manifest_registry is None:
            from app.policy.rules import get_default_registry

            manifest_registry = get_default_registry()
        return self.load_from_manifest_registry(manifest_registry, package_name=package_name)

    def load_from_manifest_registry(
        self,
        manifest_registry: ManifestRegistry,
        package_name: str = "app.tools",
    ) -> CapabilityRegistry:
        """Build a CapabilityRegistry constrained to allowed & implemented manifest ops."""
        provider_tools: dict[str, ToolCapability] = {}
        provider_intents: dict[tuple[str, str], IntentCapability] = {}
        for provider in self.discover_providers(package_name):
            tool_cap = provider.build()
            provider_tools[tool_cap.tool_name] = tool_cap
            for intent_cap in tool_cap.intents:
                provider_intents[(tool_cap.tool_name, intent_cap.name)] = intent_cap

        tool_manifests: dict[str, list[CapabilityManifest]] = {}
        for manifest in manifest_registry.all_manifests():
            tool_manifests.setdefault(manifest.tool, []).append(manifest)

        registry = CapabilityRegistry()
        for tool_name, manifests in tool_manifests.items():
            provider_tool = provider_tools.get(tool_name)
            category = provider_tool.category if provider_tool is not None else CapabilityCategory.UTILITY
            active_intents: list[IntentCapability] = []
            seen_intents: set[str] = set()

            for manifest in manifests:
                for raw_op in manifest.operations:
                    if raw_op.intent in seen_intents:
                        continue
                    seen_intents.add(raw_op.intent)

                    effective_op = manifest_registry.operation(raw_op.intent)
                    if effective_op is None:
                        continue
                    if not (effective_op.allowed and effective_op.implemented):
                        continue
                    if not manifest_registry.is_authorized_pair(effective_op.intent, tool_name):
                        continue

                    matched = provider_intents.get((tool_name, effective_op.intent))
                    if matched is not None:
                        active_intents.append(
                            replace(
                                matched,
                                tool_name=tool_name,
                                requires_confirmation=effective_op.confirmation,
                                risk_level=effective_op.risk.value.lower(),
                            )
                        )
                    else:
                        active_intents.append(
                            _synthesize_intent_capability(tool_name, effective_op, category)
                        )

            if not active_intents:
                continue

            if provider_tool is not None:
                tool_capability = replace(
                    provider_tool,
                    intents=tuple(active_intents),
                    supported_operations=tuple(intent.name for intent in active_intents),
                )
            else:
                primary_manifest = manifests[0]
                tool_capability = ToolCapability(
                    tool_name=tool_name,
                    description=primary_manifest.description or f"Capabilities for {tool_name}",
                    category=category,
                    version=primary_manifest.version,
                    intents=tuple(active_intents),
                    supported_operations=tuple(intent.name for intent in active_intents),
                )
            registry.register(tool_capability)

        return registry

    def discover_providers(self, package_name: str = "app.tools") -> tuple[CapabilityProvider, ...]:
        """Discover capability providers by dynamically inspecting tool packages."""
        providers: list[CapabilityProvider] = []

        try:
            package = importlib.import_module(package_name)
        except ImportError as exc:
            logger.warning("Could not import package '%s' for discovery: %s", package_name, exc)
            return ()

        if not hasattr(package, "__path__"):
            return ()

        for _, subname, ispkg in pkgutil.iter_modules(package.__path__, package.__name__ + "."):
            if not ispkg:
                continue

            capability_module_name = f"{subname}.capability"
            try:
                module = importlib.import_module(capability_module_name)
            except ImportError:
                continue

            for _, obj in inspect.getmembers(module, inspect.isclass):
                if issubclass(obj, CapabilityProvider) and obj is not CapabilityProvider:
                    try:
                        instance = obj()
                        providers.append(instance)
                        logger.debug("Discovered CapabilityProvider: %s", obj.__name__)
                    except Exception as exc:
                        logger.warning("Failed to instantiate CapabilityProvider %s: %s", obj.__name__, exc)

        return tuple(providers)
