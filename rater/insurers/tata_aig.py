"""Tata AIG — 'Tata AIG Standard Grid_Communication_Mar'26_F_v2_0212.xlsx', sheet 'Pvtcar'.

Rows (6..565) are keyed by Type x Business Type x Fuel Type x Section x NCB x Add On (concatenated in column F);
columns M..BO are RTO clusters. The workbook contains no RTO-code -> cluster table and no make/model -> Type table:
* cluster = the policy's printed RTO location when it equals a cluster header exactly; otherwise unsupported;
* Type is never known, so every Type in column G is evaluated and the rate is accepted only if all agree.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

from .. import normalize as N
from ..engine import Option, Outcome, step, undetermined, unsupported
from ..schemas import (Applicability, CompiledGrid, ComponentRate, Footnote, FuelType, GridRow, GridTable,
                       ValidityWindow)
from ..registry import sha256
from ._source import SourceError, col, label_cite, open_sheets, xcite

INSURER_ID = "tata_aig"
SOURCE = "raters/tata-aig/march-2026/Tata AIG Standard Grid_Communication_Mar'26_F_v2_0212.xlsx"
PV, GG = "Pvtcar", "General Guidelines"
KEYS = [("type", 7, "Type"), ("business", 8, "Business Type"), ("fuel", 9, "Fuel Type"),
        ("section", 10, "Section Text"), ("ncb", 11, "NCB"), ("addon", 12, "Add On")]
FIRST_CLUSTER, LAST_CLUSTER = 13, 67            # M..BO
FUEL = {FuelType.diesel: "Diesel", FuelType.cng: "CNG", FuelType.electric: "Electric",
        FuelType.petrol: "Other Than Diesel", FuelType.lpg: "Other Than Diesel", FuelType.hybrid: "Other Than Diesel"}
SECTION = {"comprehensive": "Package", "saod": "SAOD", "satp": "SATP"}
BUSINESS = {"new": "Brand New", "renewal": "Renewal", "rollover": "Rollover"}
F1 = "Standard Grid for Pvt Car LOB to be applicable from 1st Nov'25 policies"
F2 = "Package/SAOD % on OD Premium; SATP % on Net Premium"
# The workbook states that its rates are only the base commission ('Pvtcar!F3', 'General Guidelines!C5').
GWP_WARNING = ("Tata AIG Pvtcar: the rate shown is the grid's base commission only. The workbook states that additional "
               "GWP-based conditions (an incremental commission, Pvtcar!F3 and General Guidelines!C5) may apply on top; "
               "they depend on the broker's premium volume, cannot be evaluated from a policy document and are not "
               "included in this rate.")


def _filter_state(path: Path) -> tuple[str | None, int]:
    """(AutoFilter range, number of hidden rows) of the rate sheet: a saved filter hides rows that still hold rates,
    which matters to anyone opening the workbook to check a cited row. Metadata only; never used for rating."""
    import warnings
    from openpyxl import load_workbook
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ws = load_workbook(path, data_only=True)[PV]
        return ws.auto_filter.ref, sum(1 for d in ws.row_dimensions.values() if d.hidden)


def parse(bundle: Path) -> CompiledGrid:
    path = bundle / SOURCE
    sh = open_sheets(path, [PV, GG])
    pv, gg = sh[PV], sh[GG]
    pv.expect(1, 6, F1)
    pv.expect(2, 6, F2)
    for _, c, t in KEYS:
        pv.expect(5, c, t)
    clusters = {str(pv(5, c)).strip(): col(c) for c in range(FIRST_CLUSTER, LAST_CLUSTER + 1)}
    if len(clusters) != LAST_CLUSTER - FIRST_CLUSTER + 1:
        raise SourceError(f"{PV}!M5:BO5 cluster headers are not unique")

    rows, seen = [], defaultdict(list)
    for r in range(6, pv.max_row + 1):
        if pv(r, 7) is None:
            continue
        key = {k: str(pv(r, c)).strip() for k, c, _ in KEYS}
        concat = "".join(str(pv(r, c)) for c in (8, 7, 9, 10, 11, 12))      # F = H&G&I&J&K&L
        if str(pv(r, 6)) != concat:
            raise SourceError(f"{PV}!F{r}: cached key {pv(r, 6)!r} != {concat!r}")
        rates = {}
        for name, letter in clusters.items():
            v = pv(r, FIRST_CLUSTER + list(clusters).index(name))
            if not isinstance(v, (int, float)):
                raise SourceError(f"{PV}!{letter}{r}: non-numeric rate {v!r}")
            rates[name] = N.to_percent(v, "fraction")
        rows.append(GridRow(key=key, rates=rates, row=r))
        seen[tuple(key.values())].append(r)
    table = GridTable(name=PV, source=SOURCE, kind="xlsx", sheet=PV, columns=clusters,
                      key_columns={k: col(c) for k, c, _ in KEYS}, rows=rows)

    notes = {
        "F1": Footnote(id=f"{PV}!F1", text=F1, citation=xcite(SOURCE, PV, "F1", F1),
                       handling="explicit effective date (open-ended)"),
        "F2": Footnote(id=f"{PV}!F2", text=F2, citation=xcite(SOURCE, PV, "F2", F2),
                       handling="premium basis per section; Package TP reported as not payable"),
        "F3": Footnote(id=f"{PV}!F3", text=str(pv(3, 6)), citation=xcite(SOURCE, PV, "F3", pv(3, 6)),
                       handling="only base commission is rated; GWP-based incremental rule not evaluated"),
    }
    for r in range(4, gg.max_row + 1):
        if gg(r, 3):
            notes[f"GG_C{r}"] = Footnote(id=f"{GG}!C{r}", text=str(gg(r, 3)), citation=xcite(SOURCE, GG, f"C{r}", gg(r, 3)),
                                         handling="recorded; standard-grid precedence and GWP rules not evaluable "
                                                  "from a policy document")
    diag = [f"duplicate key {k} rows {v}" for k, v in seen.items() if len(v) > 1]
    ref, hidden = _filter_state(path)
    if ref and hidden:
        diag.append(f"{PV}: the workbook is saved with an AutoFilter ({ref}) that hides {hidden} rows (the SATP and SAOD "
                    f"rows while the Section filter is 'Package'); they still hold explicit rates and are rated - "
                    f"clear the filter in Excel to see them")
    diag += ["no RTO-code→cluster and no make/model→Type mapping exists in the workbook",
             "hidden sheets 'pci checks'/'cv checks' (pivot QA with Business Slab) and helper columns A–E, BQ–BR "
             "are not used for rating"]
    return CompiledGrid(
        insurer_id=INSURER_ID, insurer_name="Tata AIG General Insurance", source=SOURCE, sha256=sha256(path),
        validity=[ValidityWindow(start=date(2025, 11, 1), end=None, basis="explicit",
                                 citation=xcite(SOURCE, PV, "F1", F1)),
                  ValidityWindow(start=date(2026, 3, 1), end=date(2026, 3, 31), basis="file_label",
                                 citation=label_cite(SOURCE, "Mar'26 (communication label)"))],
        tables={PV: table}, footnotes=notes, diagnostics=diag)


class Adapter:
    def __init__(self, grid: CompiledGrid):
        self.g, self.t = grid, grid.tables[PV]
        self.types = sorted({r.key["type"] for r in self.t.rows})

    def dimensions(self, ctx):
        locs = ctx.facts.rto_location.distinct()
        if locs:
            found: dict = {}
            for ev in locs:
                hit = next((c for c in self.t.columns if c.casefold() == ev.value.strip().casefold()), None)
                found.setdefault(hit, []).extend(ev.citations)
            clusters = [Option(k, "fact" if len(found) == 1 else "conflict", tuple(v)) for k, v in found.items()]
        else:
            clusters = [Option(None, "unknown")]
        type_cite = xcite(SOURCE, PV, f"G6:G{self.t.rows[-1].row}", f"all Types: {N.names(self.types)}")
        return {
            "tata_cluster": clusters,
            "tata_type": [Option(t, "unknown", (type_cite,)) for t in self.types],
            "fuel": ctx.options("fuel", list(FuelType)),
            "has_ncb": ctx.flag("ncb_percent", lambda v: v > 0),
            "has_addons": ctx.flag("addons", lambda v: len(v) > 0),
        }

    def evaluate(self, s, ctx) -> Outcome:
        steps = []
        cluster = s["tata_cluster"]
        if cluster is None:
            return unsupported("RTO location is not one of the Pvtcar cluster headers and the workbook has no "
                               "RTO→cluster mapping", citations=[xcite(SOURCE, PV, "M5:BO5")])
        if s["fuel"] is None:
            return undetermined("fuel type missing")
        want = {"type": s["tata_type"], "business": BUSINESS[s["business_type"]], "fuel": FUEL[s["fuel"]],
                "section": SECTION[s["policy_type"]]}
        flags = {"ncb": "Yes" if s["has_ncb"] else "No", "addon": "Yes" if s["has_addons"] else "No"}
        rows = [r for r in self.t.rows if all(r.key[k] == v for k, v in want.items())
                and all(r.key[k] in ("All", v) for k, v in flags.items())]
        if not rows:
            return unsupported(f"no {PV} row for {want} / {flags}")
        rates = {r.rates[cluster] for r in rows}
        cites = [self.t.cite(r, cluster) for r in rows]
        if len(rates) > 1:
            return undetermined(f"several rows match with different rates ({N.names(sorted(map(str, rates)))})", steps, cites)
        rate = rates.pop()
        steps.append(step("mapping", f"RTO location → cluster column '{cluster}' ({self.t.columns[cluster]}5)",
                          [xcite(SOURCE, PV, f"{self.t.columns[cluster]}5", cluster)]))
        steps.append(step("lookup", f"{PV} row {N.names(r.row for r in rows)} ({N.names(f'{k}={v}' for k, v in want.items())}) NCB={rows[0].key['ncb']} "
                          f"AddOn={rows[0].key['addon']} × '{cluster}' = {N.fmt_pct(rate)}", cites))
        f2 = self.g.footnotes["F2"].citation
        warn = [f"Tata AIG {PV}: published rate is 0% for cluster {cluster}"] if rate == 0 else []
        warn.append(GWP_WARNING)
        if want["section"] == "SATP":
            od = ComponentRate(applicability=Applicability.not_applicable,
                               note="stand-alone TP policy has no OD component")
            tp = ComponentRate(applicability=Applicability.applicable, rate_pct=rate, citations=cites + [f2],
                               premium_basis="Net Premium (Pvtcar!F2)")
        else:
            od = ComponentRate(applicability=Applicability.applicable, rate_pct=rate, citations=cites + [f2],
                               premium_basis="OD premium (Pvtcar!F2)")
            tp = (ComponentRate(applicability=Applicability.not_payable, rate_pct=Decimal("0").quantize(N.QUANT),
                                citations=[f2], note="Package % is paid on OD premium only")
                  if want["section"] == "Package"
                  else ComponentRate(applicability=Applicability.not_applicable,
                                     note="stand-alone OD has no TP component"))
        return Outcome("rate", od, tp, steps=steps, warnings=warn)
