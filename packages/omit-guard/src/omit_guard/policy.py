from .errors import GuardError
from .store import Store
from .types import DEFAULT_ON, ENTITY_TYPES


def active_types(store: Store, session_key: str) -> frozenset[str]:
    stored = store.policy_get(session_key)
    return DEFAULT_ON if stored is None else stored


def add(store: Store, session_key: str, types: frozenset[str]) -> frozenset[str]:
    grow = frozenset(types) & frozenset(ENTITY_TYPES)
    return store.policy_update(session_key, lambda cur: (DEFAULT_ON if cur is None else cur) | grow)


def remove(store: Store, session_key: str, types: frozenset[str], *, caller: str) -> frozenset[str]:
    if caller != "human":
        raise GuardError("GUARD_POLICY_REMOVE_FORBIDDEN")
    drop = frozenset(types)
    if "SECRET" in drop:
        raise GuardError("GUARD_POLICY_SECRET_ALWAYS_ON")
    return store.policy_update(session_key, lambda cur: (DEFAULT_ON if cur is None else cur) - drop)
