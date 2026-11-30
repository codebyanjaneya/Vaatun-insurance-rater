"""Reliance — 'Reliance Broking Premier  FEB 26 Grid.xlsx', sheet 'PRIVATE CAR COMP, SAOD & STP'.

Lookup: registration RTO -> `RTO List` (Column1 -> Region_City, Zone) -> PC-sheet row whose 'RTO region' text names
that Region_City exactly (no invented geography: Region_City values such as 'Up1' that no PC row names are
unsupported) -> fuel/product column -> T&C modifiers. Every '%' adjustment in the T&C is evaluated under both
readings (percentage points vs. relative) because the source does not say which applies.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from .. import normalize as N
from ..engine import Option, Outcome, step, undetermined, unsupported
from ..schemas import (Applicability, CompiledGrid, ComponentRate, Footnote, FuelType, GridRow, GridTable,
                       MappingEntry, MappingTable, ValidityWindow)
from ..registry import sha256
from ._source import SourceError, label_cite, open_sheets, xcite

INSURER_ID = "reliance"
SOURCE = "raters/reliance-indusind/feb-2026/Reliance Broking Premier  FEB 26 Grid.xlsx"
PC, RTOS, TC, CV = "PRIVATE CAR COMP, SAOD & STP", "RTO List", "Enabler, PO Guidelines & T&C", "FEB'26 - Grid"
COLS = {"Petrol/Bifuel/Comp": "C", "Diesel/EV/Comp": "D", "SA OD": "E", "STP": "F"}
FUEL_COLUMN = {FuelType.petrol: "Petrol/Bifuel/Comp", FuelType.diesel: "Diesel/EV/Comp",
               FuelType.electric: "Diesel/EV/Comp"}
INTERP = ["percentage_points", "relative"]
# T&C modifiers, in source order: id -> (cell, signed adjustment in percent)
MODS = {"H3": ("PC", "H3", Decimal("-5")), "H4": ("PC", "H4", Decimal("-2.5")),
        "H6": ("PC", "H6", Decimal("2.5")), "A47": ("TC", "A47", Decimal("-1"))}
EXPECT_TEXT = {
    "H2": "payout will made on OD Premium",
    "H3": "Payout for < 1000 CC, PO will be 5% lesser than the above Grid",
    "H4": "Standlone ZD policies 2.5%will be redused from the above Grid",
    "H5": "EW of Pvivate car will be Flat 20% Payout",
    "H6": "Addon Bundle (Tyre / RTI) if Sourced, 2.5% Additional Payout Shall be offered",
    "A47": "3.CPA is mandatoryfor all policies,Else 1% PO shall be deducted from the overall PO.",
}
HANDLING = {
    "H2": "OD component carries the rate; TP of a package policy is reported as not payable",
    "H3": "cc < 1000: 5 deducted, evaluated as percentage points and as relative",
    "H4": "stand-alone OD with zero-depreciation add-on: ambiguous (term not defined)",
    "H5": "extended-warranty product only; not applicable to motor policies",
    "H6": "Tyre and RTI add-ons both present: +2.5 under both readings; only one of them: ambiguous",
    "A47": "CPA absent: 1 deducted, evaluated as percentage points and as relative",
}


def parse(bundle: Path) -> CompiledGrid:
    path = bundle / SOURCE
    sh = open_sheets(path, [PC, RTOS, TC, CV])
    pc, rl, tc, cv = sh[PC], sh[RTOS], sh[TC], sh[CV]

    title = str(pc(1, 1))
    if "Old Business Grid" not in title:
        raise SourceError(f"{PC}!A1 unexpected title {title!r}")
    for c, t in zip(range(1, 7), ["Zone", "RTO region", *COLS]):
        pc.expect(2, c, t)
    rows, zone = [], None
    for r in range(3, 18):
        zone = str(pc(r, 1)).strip() if pc(r, 1) else zone      # merged A3:A6, A7:A10, A11:A13, A14:A17
        rates = {}
        for k, letter in COLS.items():
            v = pc(r, ord(letter) - 64)
            if not isinstance(v, (int, float)) or (0 < v < 1):
                raise SourceError(f"{PC}!{letter}{r}: expected a percent value, found {v!r}")
            rates[k] = N.to_percent(v, "percent")
        rows.append(GridRow(key={"zone": zone, "region": str(pc(r, 2)).strip()}, rates=rates, row=r))
    table = GridTable(name=PC, source=SOURCE, kind="xlsx", sheet=PC, columns=COLS,
                      key_columns={"zone": "A", "region": "B"}, rows=rows)

    for c, t in zip(range(1, 6), ["Region_Code", "Column1", "Region_City", "Market_Type", "Zone"]):
        rl.expect(1, c, t)
    entries = [MappingEntry(key=str(rl(r, 2)).strip(),
                            value={"Region_Code": rl(r, 1), "Region_City": rl(r, 3), "Market_Type": rl(r, 4),
                                   "Zone": rl(r, 5)}, row=r,
                            citation=xcite(SOURCE, RTOS, f"A{r}:E{r}", f"{rl(r, 2)} → {rl(r, 3)} ({rl(r, 5)})"))
               for r in range(2, rl.max_row + 1) if rl(r, 2)]

    notes = {}
    for nid, expected in EXPECT_TEXT.items():
        s, cell = (pc, nid) if nid.startswith("H") else (tc, nid)
        got = str(s(int(cell[1:]), ord(cell[0]) - 64)).strip()
        if got != expected:
            raise SourceError(f"{s.title}!{cell}: expected {expected!r}, found {got!r}")
        notes[nid] = Footnote(id=f"{s.title}!{cell}", text=got, citation=xcite(SOURCE, s.title, cell, got),
                              handling=HANDLING[nid])

    cv_title = str(cv(1, 1))
    return CompiledGrid(
        insurer_id=INSURER_ID, insurer_name="Reliance General Insurance", source=SOURCE, sha256=sha256(path),
        validity=[
            ValidityWindow(start=date(2026, 1, 1), end=date(2026, 1, 31), basis="content_label",
                           citation=xcite(SOURCE, PC, "A1", "Jan-26")),
            ValidityWindow(start=date(2026, 2, 1), end=date(2026, 2, 28), basis="file_label",
                           citation=label_cite(SOURCE, f"FEB 26 (file name; {CV}!A1 {cv_title!r} is the CV grid)")),
        ],
        tables={PC: table}, mappings={RTOS: MappingTable(name=RTOS, entries=entries)}, footnotes=notes,
        diagnostics=[f"conflicting period labels: {PC}!A1 {title!r} vs file name 'FEB 26'",
                     f"{RTOS} Region_City vocabulary differs from {PC} 'RTO region' text; only exact names match"])


def _has(addons, *words) -> bool:
    return any(w in a.casefold() for a in addons for w in words)


class Adapter:
    def __init__(self, grid: CompiledGrid):
        self.g, self.t, self.rto = grid, grid.tables[PC], grid.mappings[RTOS]

    def dimensions(self, ctx):
        d = {"rto_code": ctx.rto_codes(), "fuel": ctx.options("fuel", list(FuelType)), "cc": ctx.options("cc"),
             "cpa_opted": ctx.flag("cpa_opted", bool), "addons": ctx.options("addons", fn=tuple)}
        for m in MODS:
            d[f"interp_{m}"] = [Option(v, "interpretation", (self.g.footnotes[m].citation,)) for v in INTERP]
        return d

    def evaluate(self, s, ctx) -> Outcome:
        steps, pt = [], s["policy_type"]
        if s["business_type"] == "new":
            return unsupported(f"{PC}!A1 is an 'Old Business' grid; no brand-new private-car grid is supplied",
                               citations=[self.g.validity[0].citation])
        code = s["rto_code"]
        if code is None:
            return undetermined("RTO code missing", needs="rto_code")
        hits = self.rto.find(code)
        if not hits:
            return unsupported(f"RTO code {code} not in {RTOS}!B")
        cities = sorted({str(h.value["Region_City"]) for h in hits})
        if len(cities) > 1:
            return undetermined(f"RTO {code} maps to several Region_City values {cities}",
                                citations=[h.citation for h in hits])
        city, zone = cities[0], str(hits[0].value["Zone"])
        steps.append(step("mapping", f"RTO {code} → Region_City '{city}', Zone '{zone}'", [h.citation for h in hits]))

        rows = [r for r in self.t.rows
                if city.casefold() in {p.strip().casefold() for p in r.key["region"].split(",")}]
        if not rows:
            return unsupported(f"no {PC} region names Region_City '{city}'; the workbook gives no mapping between "
                               f"the two vocabularies", steps)
        if len(rows) > 1:
            return undetermined(f"Region_City '{city}' is named by several PC rows", steps,
                                [self.t.cite(r) for r in rows])
        row = rows[0]
        steps.append(step("mapping", f"Region_City '{city}' is named in PC row '{row.key['region']}' "
                          f"(zone {row.key['zone']})", [self.t.cite(row)]))
        if row.key["zone"].casefold() != zone.casefold():
            return undetermined(f"zone conflict: {RTOS} says {zone}, {PC} says {row.key['zone']}", steps)

        if pt == "satp":
            col = "STP"
        elif pt == "saod":
            col = "SA OD"
        else:
            if s["fuel"] is None:
                return undetermined("fuel type missing; Petrol/Bifuel and Diesel/EV columns differ", steps)
            col = FUEL_COLUMN.get(s["fuel"])
            if col is None:
                return undetermined(f"fuel '{s['fuel'].value}' is not named in the column headers "
                                    "'Petrol/Bifuel/Comp' / 'Diesel/EV/Comp'", steps)
        base = row.rates[col]
        cite = self.t.cite(row, col)
        steps.append(step("lookup", f"{PC} '{row.key['region']}' × '{col}' = {N.fmt_pct(base)}", [cite]))
        rate, cites = base, [cite]

        if base > 0:
            for m, (_, cell, delta) in MODS.items():
                fn = self.g.footnotes[m]
                trig = self._trigger(m, s, pt)
                if isinstance(trig, str):
                    return undetermined(f"{fn.id}: {trig}", steps, [fn.citation])
                if not trig:
                    steps.append(step("footnote", f"{fn.id} checked, not applied: {self._why_not(m, s, pt)}", [fn.citation]))
                    continue
                new = rate + delta if s[f"interp_{m}"] == "percentage_points" else rate * (1 + delta / 100)
                new = new.quantize(N.QUANT)
                steps.append(step("footnote", f"{fn.id} applies: {N.fmt_pct(rate)} → {N.fmt_pct(new)} "
                                  f"({s[f'interp_{m}']} reading)", [fn.citation]))
                rate, cites = new, cites + [fn.citation]
            if rate < 0:
                return undetermined(f"adjustments take the rate below zero ({rate})", steps)
            steps.append(step("footnote", f"{TC}!A44:A48 (hygiene guidelines) can reduce the payout for events the policy "
                              "does not show (late premium receipt, risk-attribute discrepancies, falsified NCB); they "
                              "cannot be evaluated from the policy and are not applied",
                              [xcite(SOURCE, TC, "A44:A48", "HYGIENE GUIDELINES")]))
        elif pt != "satp":
            steps.append(step("footnote", "base rate is 0%; T&C adjustments not applied", []))

        h2 = self.g.footnotes["H2"].citation
        na = ComponentRate(applicability=Applicability.not_applicable)
        if pt == "satp":
            od = na.model_copy(update={"note": "stand-alone TP policy has no OD component"})
            tp = ComponentRate(applicability=Applicability.applicable, rate_pct=rate, citations=cites,
                               premium_basis="TP premium (STP column)")
        else:
            od = ComponentRate(applicability=Applicability.applicable, rate_pct=rate, citations=cites + [h2],
                               premium_basis="OD premium (H2)")
            tp = (ComponentRate(applicability=Applicability.not_payable, rate_pct=Decimal("0").quantize(N.QUANT),
                                citations=[h2], note="grid pays only on OD premium")
                  if pt == "comprehensive" else na.model_copy(update={"note": "stand-alone OD has no TP component"}))
        return Outcome("rate", od, tp, steps=steps)

    @staticmethod
    def _why_not(m, s, pt) -> str:
        return {"H3": f"engine capacity {s['cc']} cc is not below 1000 cc",
                "H4": "not a stand-alone OD policy" if pt != "saod" else "no zero-depreciation add-on",
                "H6": "the Tyre and RTI add-on bundle is not present" if pt != "satp" else "stand-alone TP policy",
                "A47": "compulsory PA cover is included"}.get(m, "condition not met")

    @staticmethod
    def _trigger(m, s, pt):
        """True / False, or a string explaining why the condition cannot be evaluated."""
        addons = s["addons"]
        if m == "H3":
            return "engine cc missing" if s["cc"] is None else s["cc"] < 1000
        if m == "H4":
            if pt != "saod":
                return False
            return "add-on list missing" if addons is None else (
                "'Standlone ZD policies' is not defined; this stand-alone OD policy has zero depreciation"
                if _has(addons, "zero dep", "nil dep", "depreciation") else False)
        if m == "H6":
            if pt == "satp":
                return False
            if addons is None:
                return "add-on list missing"
            tyre, rti = _has(addons, "tyre", "tire"), _has(addons, "return to invoice", "rti", "invoice")
            if tyre and rti:
                return True
            return "only one of Tyre / RTI present; bundle composition not defined" if (tyre or rti) else False
        if m == "A47":
            return not s["cpa_opted"]
        raise KeyError(m)

