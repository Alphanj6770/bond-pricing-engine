"""Typed errors. Every error can name the bond and field it concerns."""

from __future__ import annotations


class BondforgeError(Exception):
    """Base class. `bond_id` and `field` are optional context for per-row reporting."""

    def __init__(self, message: str, *, bond_id: str | None = None, field: str | None = None):
        super().__init__(message)
        self.message = message
        self.bond_id = bond_id
        self.field = field

    @property
    def error_type(self) -> str:
        return type(self).__name__

    def to_dict(self) -> dict[str, str | None]:
        return {
            "error_type": self.error_type,
            "message": self.message,
            "bond_id": self.bond_id,
            "field": self.field,
        }


class ValidationError(BondforgeError):
    """Malformed or out-of-domain input."""


class UnsupportedConventionError(BondforgeError):
    """A recognised but unsupported contract feature. Never silently approximated."""


class CurveDomainError(BondforgeError):
    """Curve is missing, mis-specified, or does not cover a required date."""


class SettlementError(BondforgeError):
    """Settlement date is invalid, or incompatible with the compiled objects."""


class NumericalError(BondforgeError):
    """A result is non-finite or lost a sign/precision guarantee."""


class SolverError(BondforgeError):
    """A root-finder could not bracket or converge."""


class YieldOutOfDomainError(SolverError):
    """The target price needs a yield outside the supported domain: a typed, expected refusal rather than a failure."""


class IdentificationError(BondforgeError):
    """A statistical model is not identified by the supplied data."""


class MaturedError(SettlementError):
    """Settlement is on/after the final payment; the batch layer reports this as status MATURED."""


class SpreadOutOfDomainError(SolverError):
    """The quoted price needs a Z-spread outside the supported shift domain: a typed refusal, not a solver failure."""


class ResourceLimitError(BondforgeError):
    """A request would exceed a documented memory, size or count limit; refused before allocating."""


class ExecutionError(BondforgeError):
    """A worker process crashed, timed out or was cancelled; the run is aborted and no partial result is returned."""
