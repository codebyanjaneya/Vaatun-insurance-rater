"""Go Digit — 'Large Insurance Brokers Mar'26 - Shared.xlsx'.

Implemented private-car products:
* Stand-alone TP: `4W  RTO` column C (4WTP cluster) -> `4W SATP` (Cluster x Segment x Age -> Max CD2).
* Brand-new 1+3 / 3+3 package: `4W  RTO` column D (4W Package cluster) -> `4W New Business 1+3` (cluster x make group).
  The sheet does not say which premium the CD2 % applies to, so these results are never `resolved`.
Not covered by the workbook: renewal/rollover package and stand-alone OD for private cars.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

from .. import normalize as N
from ..engine import Outcome, step, undetermined, unsupported
from ..schemas import (Applicability, CompiledGrid, ComponentRate, Footnote, FuelType, GridRow, GridTable,
                       MappingEntry, MappingTable, ValidityWindow)
from ..registry import sha256
from ._source import SourceError, label_cite, open_sheets, xcite

INSURER_ID = "go_digit"
SOURCE = "raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx"
RTO, SATP, NB = "4W  RTO", "4W SATP", "4W New Business 1+3"

# Free-text notes in `4W SATP` column F, encoded as conditions. Parsing fails on any unseen note text.
# cc/age conditions: (">", n) strictly greater; ("<", n) strictly less; ("range", a, b) a..b with bounds uncertain.
NOTE_RULES = {
    "More than 1500CC and 10+age is declined": {"cc": (">", 1500), "age": (">", 10), "certain": True},
    "Few RTOs for 10+ age are declined": {"cc": None, "age": (">", 10), "certain": False},
    "Few RTOs for all age are declined": {"cc": None, "age": None, "certain": False},
    "Few RTOs for <10 age are declined": {"cc": None, "age": ("<", 10), "certain": False},
    "1000-1500CC and <10 age is declined": {"cc": ("range", 1000, 1500), "age": ("<", 10), "certain": True},
    "Few RTOs for 1000-1500CC segment are declined": {"cc": ("range", 1000, 1500), "age": None, "certain": False},
    "Few RTOs for more than 1500CC and 10+age are declined":
        {"cc": (">", 1500), "age": (">", 10), "certain": False},
}
SEG = re.compile(r"^(Petrol|Diesel|CNG)\s*(?:(<|>)\s*(\d+)|(\d+)\s*-\s*(\d+))?$", re.I)
FUEL_SEGMENT = {FuelType.petrol: "petrol", FuelType.diesel: "diesel", FuelType.cng: "cng"}


# --------------------------------------------------------------------------- parsing

def parse(bundle: Path) -> CompiledGrid:
    path = bundle / SOURCE
    sh = open_sheets(path, [RTO, SATP, NB])
    rto, satp, nb = sh[RTO], sh[SATP], sh[NB]

    for c, t in zip(range(2, 7), ["RTO Code", "4WTP", "4W Package", "4WSAOD", "PLR Cluster"]):
        rto.expect(2, c, t)
    entries = []
    for r in range(3, rto.max_row + 1):
        if rto(r, 2) is None:
            continue
        v = {k: (str(rto(r, c)).strip() if rto(r, c) is not None else None)
             for c, k in zip(range(3, 7), ["4WTP", "4W Package", "4WSAOD", "PLR Cluster"])}
        entries.append(MappingEntry(key=str(rto(r, 2)).strip(), value=v, row=r,
                                    citation=xcite(SOURCE, RTO, f"B{r}:F{r}", f"{rto(r, 2)} → " + N.names(f"{k}={x}" for k, x in v.items()))))

    for c, t in zip(range(2, 7), ["Cluster", "Segment", "Age", "Max CD2", "Note"]):
        satp.expect(2, c, t)
    rows, footnotes = [], {}
    for r in range(3, satp.max_row + 1):
        if satp(r, 2) is None:
            continue
        seg, age, rate, note = str(satp(r, 3)).strip(), str(satp(r, 4)).strip(), satp(r, 5), satp(r, 6)
        if not SEG.match(seg):
            raise SourceError(f"{SATP}!C{r}: unrecognised segment {seg!r}")
        if age not in ("All", "<10", ">10"):
            raise SourceError(f"{SATP}!D{r}: unrecognised age band {age!r}")
        if note is not None:
            note = str(note).strip()
            if note not in NOTE_RULES:
                raise SourceError(f"{SATP}!F{r}: unreviewed note {note!r}")
            footnotes[f"F{r}"] = Footnote(id=f"{SATP}!F{r}", text=note, citation=xcite(SOURCE, SATP, f"F{r}", note),
                                          handling="applied to the row's cluster and fuel as a decline condition; "
                                                   "'Few RTOs' notes make matching policies ambiguous")
        rows.append(GridRow(key={"cluster": str(satp(r, 2)), "segment": seg, "age": age},
                            rates={"Max CD2": N.to_percent(rate, "fraction")}, row=r,
                            note=note, note_cell=f"F{r}" if note else None))
    satp_table = GridTable(name=SATP, source=SOURCE, kind="xlsx", sheet=SATP, columns={"Max CD2": "E"},
                           key_columns={"cluster": "B", "segment": "C", "age": "D", "note": "F"}, rows=rows)

    nb.expect(2, 2, "CD2 for New Business 1+3")
    nb.expect(3, 1, "Cluster")
    nb_cols = {str(nb(3, c)).strip(): chr(64 + c) for c in range(2, 9)}
    nb_cols[str(nb(2, 9)).strip()] = "I"
    nb_rows = [GridRow(key={"cluster": str(nb(r, 1)).strip()},
                       rates={k: N.to_percent(nb(r, ord(v) - 64), "fraction") for k, v in nb_cols.items()}, row=r)
               for r in range(4, nb.max_row + 1) if nb(r, 1)]
    nb_table = GridTable(name=NB, source=SOURCE, kind="xlsx", sheet=NB, columns=nb_cols, key_columns={"cluster": "A"},
                         rows=nb_rows)

    diag = []
    keys = defaultdict(list)
    for row in rows:
        keys[(row.key["cluster"].strip().casefold(), row.key["segment"], row.key["age"])].append(row)
    for k, rs in keys.items():
        if len(rs) > 1:
            diag.append(f"duplicate {SATP} key {k} at rows {[x.row for x in rs]} with rates "
                        f"{[str(x.rates['Max CD2']) for x in rs]}")
    tp_clusters = sorted({e.value["4WTP"] for e in entries if e.value["4WTP"]})
    for cl in tp_clusters:
        if not any(cluster_match(r.key["cluster"], cl) for r in rows):
            diag.append(f"4WTP cluster {cl!r} (from {RTO}!C) has no {SATP} rows")

    return CompiledGrid(
        insurer_id=INSURER_ID, insurer_name="Go Digit General Insurance", source=SOURCE, sha256=sha256(path),
        validity=[ValidityWindow(start=date(2026, 3, 1), end=date(2026, 3, 31), basis="file_label",
                                 citation=label_cite(SOURCE, "Mar'26 (no effective date stated inside the 4W sheets)"))],
        tables={SATP: satp_table, NB: nb_table},
        mappings={RTO: MappingTable(name=RTO, entries=entries)},
        footnotes=footnotes, diagnostics=diag)


# --------------------------------------------------------------------------- matching helpers

def cluster_labels(label: str) -> set[str]:
    """'Delhi/NCR' -> {delhi, ncr}; 'AP TS_Good1/Good2' -> {ap ts_good1, ap ts_good2}; trims/casefolds."""
    parts = [p.strip() for p in label.split("/")]
    out = [parts[0]]
    prefix = parts[0].rsplit("_", 1)[0] + "_" if "_" in parts[0] else ""
    for p in parts[1:]:
        out.append(p if "_" in p or not prefix else prefix + p)
    return {p.casefold() for p in out}


def cluster_match(row_label: str, cluster: str) -> bool:
    return cluster.strip().casefold() in cluster_labels(row_label)


def segment(label: str):
    m = SEG.match(label)
    fuel = m[1].lower()
    if m[2]:
        return fuel, m[2], int(m[3]), None
    if m[4]:
        return fuel, "range", int(m[4]), int(m[5])
    return fuel, None, None, None


def seg_bounds(label: str) -> set[int]:
    _, op, a, b = segment(label)
    return {x for x in (a, b) if x is not None}


def seg_contains(label: str, cc: int) -> bool:
    _, op, a, b = segment(label)
    return op is None or (op == "<" and cc < a) or (op == ">" and cc > a) or (op == "range" and a <= cc <= b)


def age_ok(band: str, age: int) -> bool:
    return band == "All" or (band == "<10" and age < 10) or (band == ">10" and age > 10)


def cond(c, x):
    """True / False / None (cannot tell) for one note condition."""
    if c is None:
        return True
    if x is None:
        return None
    op = c[0]
    if op == ">":
        return None if x == c[1] and c[1] == 10 else x > c[1]     # "10+ age": exactly 10 is unclear
    if op == "<":
        return x < c[1]
    a, b = c[1], c[2]
    return None if x in (a, b) else a < x < b


# --------------------------------------------------------------------------- adapter

def _na():
    return ComponentRate(applicability=Applicability.not_applicable, note="stand-alone TP policy has no OD component")


class Adapter:
    def __init__(self, grid: CompiledGrid):
        self.g = grid
        self.rto = grid.mappings[RTO]
        self.satp = grid.tables[SATP]
        self.nb = grid.tables[NB]

    def dimensions(self, ctx):
        d = {"rto_code": ctx.rto_codes(), "fuel": ctx.options("fuel", list(FuelType)), "cc": ctx.options("cc"),
             "age": ctx.ages()}
        types = {e.value for e in ctx.facts.policy_type.distinct()}
        if not types or "comprehensive" in types:      # brand-new 1+3 / 3+3 lookups need make and OD term
            d.update(make=ctx.options("make"), od_term_years=ctx.options("od_term_years", [1, 3]))
        return d

    def evaluate(self, s, ctx) -> Outcome:
        s = {"make": None, "od_term_years": None, **s}
        return self._evaluate(s, ctx)

    def _evaluate(self, s, ctx) -> Outcome:
        pt = s["policy_type"]
        if pt == "satp":
            return self._satp(s)
        if pt == "comprehensive" and s["business_type"] == "new":
            return self._new_business(s)
        sheets = ", ".join(self.g.tables)
        return unsupported(f"Workbook has no private-car {pt.value} grid for {s['business_type']} business "
                           f"(private-car sheets: {sheets})",
                           citations=[xcite(SOURCE, n, None) for n in self.g.tables])

    def _lookup_rto(self, code, column):
        if code is None:
            return None, undetermined("RTO code missing", needs="rto_code")
        hits = self.rto.find(code)
        if not hits:
            return None, unsupported(f"RTO code {code} not present in {RTO}!B")
        e = hits[0]
        val = e.value[column]
        if not val:
            return None, unsupported(f"RTO {code} has no {column} cluster", citations=[e.citation])
        return (e, val), None

    def _satp(self, s) -> Outcome:
        steps = []
        found, err = self._lookup_rto(s["rto_code"], "4WTP")
        if err:
            return err
        e, cluster = found
        steps.append(step("mapping", f"RTO {s['rto_code']} → 4WTP cluster '{cluster}'", [e.citation]))
        rows = [r for r in self.satp.rows if cluster_match(r.key["cluster"], cluster)]
        if not rows:
            return unsupported(f"4WTP cluster '{cluster}' has no rows in {SATP}", steps, [e.citation])
        via = sorted({r.key["cluster"] for r in rows})
        steps.append(step("mapping", f"Cluster '{cluster}' matches {SATP} cluster label(s) {N.names(via)} "
                          "(case/space-insensitive; '/' labels list several clusters)",
                          [self.satp.cite(rows[0])]))

        fuel = FUEL_SEGMENT.get(s["fuel"]) if s["fuel"] else None
        if s["fuel"] is None:
            return undetermined("fuel type missing", steps)
        if fuel is None:
            return unsupported(f"{SATP} has no segment for fuel '{s['fuel'].value}' (Petrol, Diesel, CNG only)", steps)
        frows = [r for r in rows if segment(r.key["segment"])[0] == fuel]
        if not frows:
            return unsupported(f"cluster '{cluster}' has no {fuel} segment", steps)
        cc = s["cc"]
        if cc is None and any(segment(r.key["segment"])[1] for r in frows):
            return undetermined("engine cc missing and the segment depends on cc", steps, needs="cc")
        if cc is not None:
            bounds = set().union(*(seg_bounds(r.key["segment"]) for r in frows))
            if cc in bounds:
                return undetermined(f"{cc} cc sits exactly on a segment boundary ({N.names(sorted(bounds))}) whose inclusion "
                                    "the grid does not define", steps, [self.satp.cite(r) for r in frows])
            frows = [r for r in frows if seg_contains(r.key["segment"], cc)]
        if not frows:
            return unsupported(f"no {fuel} segment in cluster '{cluster}' covers {cc} cc", steps)
        steps.append(step("lookup", f"Segment for {fuel} {cc} cc: {N.names(sorted({r.key['segment'] for r in frows}))}",
                          [self.satp.cite(r) for r in frows]))

        age = s["age"]
        if any(r.key["age"] != "All" for r in frows):
            if age is None:
                return undetermined("vehicle age required by the age band but manufacture date is missing/invalid",
                                    steps, [self.satp.cite(r) for r in frows])
            if age == 10:
                return undetermined("vehicle age is exactly 10; bands '<10' and '>10' do not define it", steps)
        frows = [r for r in frows if age is None or age_ok(r.key["age"], age)]
        if not frows:
            return unsupported(f"no age band covers age {age}", steps)
        rates = {r.rates["Max CD2"] for r in frows}
        if len(rates) > 1:
            return undetermined(f"duplicate rows match with different rates ({N.names(sorted(map(str, rates)))})", steps,
                                [self.satp.cite(r, "Max CD2") for r in frows])

        # notes (decline conditions) scoped to this cluster and fuel
        for r in self.satp.rows:
            if r.note and cluster_match(r.key["cluster"], cluster) and segment(r.key["segment"])[0] == fuel:
                rule = NOTE_RULES[r.note]
                res = [cond(rule["cc"], cc), cond(rule["age"], age)]
                hit = False if False in res else (None if None in res else True)
                nc = self.g.footnotes[r.note_cell].citation
                if hit is True and rule["certain"]:
                    return unsupported(f"declined by note: '{r.note}'", steps, [nc])
                if hit is True:
                    return undetermined(f"note '{r.note}' may decline this RTO; the declined RTOs are not listed",
                                        steps, [nc])
                if hit is None:
                    return undetermined(f"cannot evaluate note '{r.note}' (missing or boundary cc/age)", steps, [nc])
                steps.append(step("exclusion", f"Note '{r.note}' checked: not triggered (cc {cc}, age {age})", [nc]))

        rate = rates.pop()
        cites = [self.satp.cite(r, "Max CD2") for r in frows]
        steps.append(step("lookup", f"{SATP} rate (Max CD2) = {N.fmt_pct(rate)}" +
                          (f" — {len(frows)} identical rows" if len(frows) > 1 else ""), cites))
        warn = [f"Go Digit {SATP}: published rate is 0% for this row"] if rate == 0 else []
        tp = ComponentRate(applicability=Applicability.applicable, rate_pct=rate, citations=cites,
                           premium_basis="not stated in the workbook ('Max CD2' column)",
                           note="'Max CD2' is labelled as a maximum")
        return Outcome("rate", _na(), tp, steps=steps, warnings=warn)

    def _new_business(self, s) -> Outcome:
        steps = []
        found, err = self._lookup_rto(s["rto_code"], "4W Package")
        if err:
            return err
        e, cluster = found
        steps.append(step("mapping", f"RTO {s['rto_code']} → 4W Package cluster '{cluster}'", [e.citation]))
        rows = [r for r in self.nb.rows if r.key["cluster"].casefold() == cluster.casefold()]
        if not rows:
            return unsupported(f"cluster '{cluster}' not in {NB}", steps)
        row = rows[0]
        term = s["od_term_years"]
        if term == 3:
            col = next(k for k in self.nb.columns if k.startswith("3+3"))
        elif term == 1:
            make = (s["make"] or "").strip().casefold()
            if not make:
                return undetermined("vehicle make missing; the 1+3 rate depends on make group", steps)
            groups = [k for k in self.nb.columns if not k.startswith("3+3")
                      and make in {t.strip().casefold() for t in re.split(r"[,\-]", k)}]
            if not groups:
                groups = [k for k in self.nb.columns if "others" in {t.strip().casefold() for t in k.split(",")}]
            if len(groups) != 1:
                return undetermined(f"make '{s['make']}' appears in {len(groups)} make-group columns", steps,
                                    [self.nb.cite(row, g) for g in groups])
            col = groups[0]
        else:
            return undetermined(f"OD term {term} years is not a column of {NB}", steps)
        rate = row.rates[col]
        c = self.nb.cite(row, col)
        steps.append(step("lookup", f"{NB} cluster '{row.key['cluster']}', column '{col}' = {N.fmt_pct(rate)}", [c]))
        comp = ComponentRate(applicability=Applicability.undetermined, rate_pct=rate, citations=[c],
                             note="CD2 % published without stating whether it applies to OD, TP or total premium")
        return Outcome("undeterminable", comp, comp.model_copy(), comp.note, steps)
