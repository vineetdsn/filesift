"""AppContext: shared state passed to every page."""
from __future__ import annotations

from dataclasses import dataclass, field

from .store import Cache, History, Settings


@dataclass
class AppContext:
    con: object
    settings: Settings
    cache: Cache
    history: History = field(default=None)  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.history is None and self.con is not None:
            self.history = History(self.con)

    def protected_dirs(self) -> list[str]:
        base = [str(self.settings.vault_dir)]
        return base + self.settings.get_list("protected_dirs")
