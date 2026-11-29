"""Typed schemas shared by grid parsers, adapters and the rating engine.

Every value that reaches a result carries the citations that justify it.
Percentages are Decimal *percent* values (29.5 means 29.5%), never fractions.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- citations

class Citation(_Model):
    source: str                                   # file path relative to the bundle root, or reference name
    kind: Literal["xlsx", "pdf", "policy", "reference"]
    sheet: str | None = None
    cells: str | None = None                      # e.g. "B293:E293"
    page: int | None = None                       # 1-based PDF page
    row: str | None = None                        # PDF table / row description
    field: str | None = None                      # policy field label as printed
    quote: str | None = None                      # verbatim text or value at the location

    def label(self) -> str:
        parts = [self.source]
        if self.sheet:
            parts.append(f"{self.sheet}!{self.cells}" if self.cells else self.sheet)
        if self.page:
            parts.append(f"page {self.page}")
        if self.row:
            parts.append(self.row)
        if self.field:
            parts.append(f"field '{self.field}'")
        return " · ".join(parts)


# --------------------------------------------------------------------------- policy facts

class Evidence(_Model, Generic[T]):
    value: T
    citations: list[Citation] = Field(default_factory=list)


class Fact(_Model, Generic[T]):
    """Zero values = missing, one = known, several distinct = conflicting evidence."""
    values: list[Evidence[T]] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"] = "high"
    source: Literal["extracted", "user", "manual_fixture", "derived"] = "manual_fixture"
    note: str | None = None

    def distinct(self) -> list[Evidence[T]]:
        seen: dict[str, Evidence[T]] = {}
        for ev in self.values:
            key = repr(ev.value)
            if key in seen:
                seen[key].citations.extend(c for c in ev.citations if c not in seen[key].citations)
            else:
                seen[key] = ev.model_copy(deep=True)
        return list(seen.values())


class PolicyType(str, Enum):
    comprehensive = "comprehensive"     # package: OD + TP
    saod = "saod"                       # stand-alone own damage
    satp = "satp"                       # stand-alone third party


class FuelType(str, Enum):
    petrol = "petrol"
    diesel = "diesel"
    cng = "cng"
    lpg = "lpg"
    electric = "electric"
    hybrid = "hybrid"


class PolicyFacts(_Model):
    document: str
    insurer: Fact[str] = Fact()
    previous_insurer: Fact[str] = Fact()
    brand_new: Fact[bool] = Fact()
    policy_type: Fact[PolicyType] = Fact()
    vehicle_category: Fact[str] = Fact()          # "private_car" is the only rated category
    make: Fact[str] = Fact()
    model: Fact[str] = Fact()
    variant: Fact[str] = Fact()
    fuel: Fact[FuelType] = Fact()
    cc: Fact[int] = Fact()
    mfg_year: Fact[int] = Fact()
    mfg_month: Fact[int] = Fact()
    registration_number: Fact[str] = Fact()
    rto_code: Fact[str] = Fact()
    rto_location: Fact[str] = Fact()
    rto_state: Fact[str] = Fact()                 # registration state as printed on the policy
    ncb_percent: Fact[Decimal] = Fact()
    od_premium: Fact[Decimal] = Fact()            # net own-damage premium (excl. GST)
    tp_premium: Fact[Decimal] = Fact()            # net liability premium (excl. GST)
    net_premium: Fact[Decimal] = Fact()           # total net premium (excl. GST)
    gross_premium: Fact[Decimal] = Fact()         # total incl. GST
    policy_start: Fact[date] = Fact()
    issue_date: Fact[date] = Fact()
    od_term_years: Fact[int] = Fact()
    addons: Fact[list[str]] = Fact()
    cpa_opted: Fact[bool] = Fact()


# --------------------------------------------------------------------------- normalised grids

class GridRow(_Model):
    key: dict[str, str]                           # lookup dimensions exactly as written in the source
    rates: dict[str, Decimal]                     # rate column label -> percent
    row: int | str                                # worksheet row number or PDF row label
    note: str | None = None
    note_cell: str | None = None


def _keys(key: dict[str, str]) -> str:
    return ", ".join(f"{k}={v}" for k, v in key.items())


class GridTable(_Model):
    name: str
    source: str
    kind: Literal["xlsx", "pdf"]
    sheet: str | None = None
    page: int | None = None
    columns: dict[str, str]                       # rate column label -> column letter (xlsx) / column path (pdf)
    key_columns: dict[str, str] = Field(default_factory=dict)
    rows: list[GridRow]

    def cite(self, row: GridRow, label: str | None = None) -> Citation:
        if self.kind == "xlsx":
            if label:
                cells, quote = f"{self.columns[label]}{row.row}", str(row.rates[label])
            else:
                letters = sorted(list(self.key_columns.values()) + list(self.columns.values()), key=lambda c: (len(c), c))
                cells, quote = f"{letters[0]}{row.row}:{letters[-1]}{row.row}", None
            return Citation(source=self.source, kind="xlsx", sheet=self.sheet, cells=cells,
                            quote=f"{_keys(row.key)} → {label}={quote}" if label else _keys(row.key))
        return Citation(source=self.source, kind="pdf", page=self.page,
                        row=f"{self.name} · row '{row.row}'" + (f" · column '{self.columns[label]}'" if label else ""),
                        quote=f"{row.rates[label]}%" if label else None)


class MappingEntry(_Model):
    key: str
    value: dict[str, str | None]
    row: int | str
    citation: Citation


class MappingTable(_Model):
    name: str
    entries: list[MappingEntry]

    def find(self, key: str, field: str = "key") -> list[MappingEntry]:
        k = key.casefold().strip()
        return [e for e in self.entries if (e.key if field == "key" else (e.value.get(field) or "")).casefold().strip() == k]


class Footnote(_Model):
    id: str
    text: str
    citation: Citation
    handling: str                                 # how the engine applies (or does not apply) it


class ValidityWindow(_Model):
    start: date | None
    end: date | None
    basis: Literal["explicit", "content_label", "file_label"]   # strongest first
    citation: Citation


class CompiledGrid(_Model):
    insurer_id: str
    insurer_name: str
    source: str
    sha256: str
    validity: list[ValidityWindow]
    tables: dict[str, GridTable]
    mappings: dict[str, MappingTable] = Field(default_factory=dict)
    footnotes: dict[str, Footnote] = Field(default_factory=dict)
    diagnostics: list[str] = Field(default_factory=list)   # integrity findings recorded at parse time


# --------------------------------------------------------------------------- results

class Status(str, Enum):
    resolved = "resolved"
    ambiguous = "ambiguous"
    unsupported = "unsupported"


class Applicability(str, Enum):
    applicable = "applicable"           # a rate applies to this component
    not_applicable = "not_applicable"   # component absent from the policy (e.g. OD on stand-alone TP)
    not_payable = "not_payable"         # component present, grid pays only on the other component
    not_published = "not_published"     # grid publishes no rate for this component
    undetermined = "undetermined"       # evidence cannot decide


class ComponentRate(_Model):
    applicability: Applicability
    rate_pct: Decimal | None = None
    premium_basis: str | None = None
    note: str | None = None
    citations: list[Citation] = Field(default_factory=list)


class TraceStep(_Model):
    order: int = 0
    stage: str
    description: str
    data: dict[str, Any] = Field(default_factory=dict)
    citations: list[Citation] = Field(default_factory=list)


class Candidate(_Model):
    outcome: Literal["rate", "unsupported", "undeterminable"]
    od: ComponentRate
    tp: ComponentRate
    reason: str | None = None
    assumptions: list[dict[str, str]]              # the scenarios (decisive values) producing this outcome
    trace: list[TraceStep]


class FactIssue(_Model):
    field: str
    kind: Literal["missing", "conflict", "invalid"]
    detail: str
    citations: list[Citation] = Field(default_factory=list)


class GridApplicability(_Model):
    status: Literal["covered", "label_consistent", "label_conflict", "not_covered", "unknown"]
    detail: str
    windows: list[ValidityWindow] = Field(default_factory=list)
    policy_dates: dict[str, list[str]] = Field(default_factory=dict)


class Confidence(_Model):
    level: Literal["high", "medium", "low"]
    explanation: list[str]


class RatingResult(_Model):
    engine_version: str
    document: str
    insurer_id: str | None
    grid_source: str | None
    status: Status
    od: ComponentRate
    tp: ComponentRate
    grid_applicability: GridApplicability | None
    candidates: list[Candidate]
    fact_issues: list[FactIssue]
    decisive_unknowns: list[str]                  # dimensions whose unknown/conflicting value changes the outcome
    clarifications: list[str]                     # questions about policy facts only
    unresolved_interpretations: list[str] = Field(default_factory=list)   # grid wording the source leaves open
    warnings: list[str]
    confidence: Confidence
    trace: list[TraceStep]
