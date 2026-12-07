"""Domain pack registry with deterministic topological ordering."""

from __future__ import annotations

import heapq

from app.domains.base import DomainPack


class RegistryError(ValueError):
    """Base error for domain pack registration and dependency resolution."""


class DuplicatePackError(RegistryError):
    """Raised when registering a domain pack whose name already exists."""


class MissingDependencyError(RegistryError):
    """Raised when a pack declares a dependency on an unregistered pack."""


class CyclicDependencyError(RegistryError):
    """Raised when pack dependencies contain one or more cycles."""


class DomainRegistry:
    """Registry managing pluggable domain packs and dependency ordering."""

    def __init__(self) -> None:
        self._packs: dict[str, DomainPack] = {}

    def register(self, domain_pack: DomainPack) -> DomainPack:
        """Register a domain pack by unique name."""
        if not domain_pack.name or not domain_pack.name.strip():
            raise RegistryError("DomainPack.name must be a non-empty string.")
        if domain_pack.name in self._packs:
            raise DuplicatePackError(f"Domain pack '{domain_pack.name}' is already registered.")
        self._packs[domain_pack.name] = domain_pack
        return domain_pack

    def all_packs(self) -> list[DomainPack]:
        """Return all registered packs in insertion order."""
        return list(self._packs.values())

    def pack(self, name: str) -> DomainPack:
        """Return a registered pack by name or raise KeyError."""
        if name not in self._packs:
            raise KeyError(f"Unknown domain pack: '{name}'")
        return self._packs[name]

    def ordered_packs(self) -> list[DomainPack]:
        """Return packs topologically sorted by depends_on, breaking ties by registration order."""
        names = list(self._packs)
        index_by_name = {name: idx for idx, name in enumerate(names)}
        dependents: dict[str, list[str]] = {name: [] for name in names}
        in_degree: dict[str, int] = {}

        for name in names:
            deps = self._packs[name].depends_on
            missing = [dep for dep in deps if dep not in self._packs]
            if missing:
                raise MissingDependencyError(
                    f"Domain pack '{name}' depends on unregistered pack(s): {', '.join(missing)}"
                )
            unique_deps = dict.fromkeys(deps)
            in_degree[name] = len(unique_deps)
            for dep in unique_deps:
                dependents[dep].append(name)

        heap: list[tuple[int, str]] = [
            (index_by_name[name], name) for name in names if in_degree[name] == 0
        ]
        heapq.heapify(heap)

        ordered: list[DomainPack] = []
        while heap:
            _, current = heapq.heappop(heap)
            ordered.append(self._packs[current])
            for dep_name in dependents[current]:
                in_degree[dep_name] -= 1
                if in_degree[dep_name] == 0:
                    heapq.heappush(heap, (index_by_name[dep_name], dep_name))

        if len(ordered) != len(names):
            remaining = [name for name in names if in_degree[name] > 0]
            raise CyclicDependencyError(
                f"Cyclic dependency detected among domain packs: {', '.join(remaining)}"
            )
        return ordered

    def clear(self) -> None:
        """Remove all registered packs."""
        self._packs.clear()


_REGISTRY = DomainRegistry()


def register(domain_pack: DomainPack) -> DomainPack:
    """Register a domain pack in the global registry."""
    return _REGISTRY.register(domain_pack)


def all_packs() -> list[DomainPack]:
    """Return all globally registered packs in insertion order."""
    return _REGISTRY.all_packs()


def pack(name: str) -> DomainPack:
    """Return a globally registered pack by name."""
    return _REGISTRY.pack(name)


def ordered_packs() -> list[DomainPack]:
    """Return globally registered packs in topological dependency order."""
    return _REGISTRY.ordered_packs()


def clear() -> None:
    """Clear the global domain pack registry."""
    _REGISTRY.clear()
