"""Include and exclude variables: patterns set per scope, global or per sink."""

from __future__ import annotations

from dataclasses import dataclass, field

from ._condition import Condition
from ._diagnostics import Diagnostics
from ._profiles import EXTENSIONS, ProfileSet


@dataclass(slots=True)
class PatternVariables:
    """The include and exclude variables of one scope: global ("") or one sink ("STDERR_").

    Each is (variable as shown in diagnostics, pattern).
    """

    include: list[tuple[str, str]] = field(default_factory=list)
    exclude: list[tuple[str, str]] = field(default_factory=list)

    def variables(self) -> list[str]:
        """The variables that set a pattern; an empty value disables a variable."""
        return [name for name, value in (*self.include, *self.exclude) if value]

    def vetoes(self, ps: ProfileSet, d: Diagnostics) -> list[list[Condition]]:
        """The excludes, plus one veto that drops records matching no include."""
        vetoes = self.exclude_vetoes(ps, d)
        includes = self.include_conditions(ps, d)
        if includes:
            vetoes.append(includes)
        return vetoes

    def exclude_vetoes(self, ps: ProfileSet, d: Diagnostics) -> list[list[Condition]]:
        """One veto per exclude variable: the template matches its pattern."""
        assert EXTENSIONS.template is not None  # only called with the Patterns profile
        vetoes = []
        for name, value in self.exclude:
            if not value:
                continue  # empty = disabled
            c = EXTENSIONS.template(value, False, name, ps, d)
            if c is not None:
                vetoes.append([c])
        return vetoes

    def include_conditions(self, ps: ProfileSet, d: Diagnostics) -> list[Condition]:
        """ "The template does not match P" per include variable; the caller ANDs them into one veto."""
        assert EXTENSIONS.template is not None
        out = []
        for name, value in self.include:
            if not value:
                continue
            c = EXTENSIONS.template(value, True, name, ps, d)
            if c is not None:
                out.append(c)
        return out
