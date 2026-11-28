"""HDFC ERGO — 'Pvt Car New Grid Eff 1st Feb'25 (HDFC ergo) 1.pdf' (2 pages).

Page 1: Zone 1 and Zone 2 rate tables (Package / SAOD × Petrol / Non-Petrol × NCB / N-NCB × slab) and footnotes;
pages 1-2: state/city -> zone map. Unresolved by the source, therefore always enumerated as interpretations:
* slab basis — the footnote speaks of 'slab achievement' (possibly the broker's aggregate GWP) and does not say
  whether GST is included;
* which premium the single 'Package' % applies to — OD only or the whole package premium.
The grid publishes no TP rate and no SATP column.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pdfplumber

from .. import normalize as N
from ..engine import Option, Outcome, step, undetermined, unsupported
from ..schemas import (Applicability, Citation, CompiledGrid, ComponentRate, Footnote, FuelType, GridRow, GridTable,
                       MappingEntry, MappingTable, ValidityWindow)
from ..registry import sha256
from ._source import SourceError

INSURER_ID = "hdfc_ergo"
SOURCE = "raters/hdfc-ergo/feb-2025/Pvt Car New Grid Eff 1st Feb'25 (HDFC ergo) 1.pdf"
FOOTNOTES = {
    "effective": "Effective from 1st Feb'25",
    "slab": "Slab will be calculated basis comprehensive + SAOD GWP on PVT CAR (SATP premium is excluded for slab "
            "achievement)",
    "non_petrol": "*Non Petrol includes Diesel, CNG, LPG",
    "new_business": "#New Business will be considered as NCB",
    "ev_hybrid": "# EV and Hybrid is to be considered in Petrol Grid",
}
HANDLING = {
    "effective": "grid validity: open-ended from 2025-02-01",
    "slab": "slab basis enumerated: policy OD premium, policy net premium, policy gross premium, broker aggregate "
            "GWP (undeterminable)",
    "non_petrol": "Diesel, CNG, LPG -> Non-Petrol columns",
    "new_business": "brand-new vehicles use the NCB column",
    "ev_hybrid": "Electric and Hybrid -> Petrol columns",
}
SLAB_BASES = ["policy_od_premium", "policy_net_premium", "policy_gross_premium", "broker_aggregate_gwp"]
RATE_BASES = ["od_premium_only", "whole_package_premium"]


def _squash(s) -> str:
    return re.sub(r"\s+", "", str(s or "")).casefold()


def _pcite(page: int, row: str, quote=None) -> Citation:
    return Citation(source=SOURCE, kind="pdf", page=page, row=row, quote=quote)


def parse(bundle: Path) -> CompiledGrid:
    path = bundle / SOURCE
    with pdfplumber.open(path) as pdf:
        p1, p2 = pdf.pages[0], pdf.pages[1]
        t1, t2 = p1.extract_tables(), p2.extract_tables()
        text = re.sub(r"[ \t]+", " ", p1.extract_text())
    if len(t1) != 3 or len(t2) != 1:
        raise SourceError(f"expected 3 tables on page 1 and 1 on page 2, found {len(t1)}/{len(t2)}")

    tables = {}
    for t in t1[:2]:
        zone = str(t[0][1]).strip()
        if zone not in ("Zone 1", "Zone 2") or _squash(t[1][1]) != "package" or _squash(t[1][4]) != "saod":
            raise SourceError(f"unexpected rate-table header {t[:2]}")
        fuels = ["Petrol", "Non-Petrol", "Non-Petrol", "Petrol", "Non-Petrol", "Non-Petrol"]
        if [_squash(x) for x in t[2][1:] if x] != ["petrol", "non-petrol", "petrol", "non-petrol"]:
            raise SourceError(f"unexpected fuel header {t[2]}")
        ncbs = [str(x).strip() for x in t[3][1:]]
        if ncbs != ["NCB & N-NCB", "NCB", "N-NCB"] * 2:
            raise SourceError(f"unexpected NCB header {t[3]}")
        labels = [f"{p} / {f} / {n}" for p, f, n in zip(["Package"] * 3 + ["SAOD"] * 3, fuels, ncbs)]
        rows = []
        for r in t[4:]:
            rows.append(GridRow(key={"zone": zone, "slab": r[0].strip()},
                                rates={l: N.to_percent(v, "percent_text") for l, v in zip(labels, r[1:])},
                                row=r[0].strip()))
            N.parse_amount_band(r[0])      # fail early on unexpected slab labels
        tables[zone] = GridTable(name=f"{zone} rate table", source=SOURCE, kind="pdf", page=1,
                                 columns={l: l for l in labels}, rows=rows)

    entries = []
    for page, t in ((1, t1[2]), (2, t2[0])):
        hdr = next(i for i, r in enumerate(t) if r[1] == "State Name")
        if [_squash(x) for x in t[hdr] if x] != ["zone", "statename", "zone-1", "zone-2"]:
            raise SourceError(f"unexpected zone-map header {t[hdr]}")
        region = state = None
        for i, r in enumerate(t[hdr + 1:], hdr + 2):
            region = r[0] or region
            state = r[1] or state
            for idx, zone in ((3, "Zone 1"), (6, "Zone 2")):
                if r[idx]:
                    entries.append(MappingEntry(
                        key=state.strip(), value={"entry": r[idx].strip(), "zone": zone, "region": region},
                        row=f"page {page} zone-map row {i}",
                        citation=_pcite(page, f"zone map · State Name '{state.strip()}' · {zone.replace(' ', '-')} "
                                              f"column", r[idx].strip())))

    notes = {}
    for k, s in FOOTNOTES.items():
        if s not in text:
            raise SourceError(f"footnote not found on page 1: {s!r}")
        notes[k] = Footnote(id=f"page 1 · {k}", text=s, citation=_pcite(1, "footnote" if k != "effective"
                                                                          else "page header", s),
                            handling=HANDLING[k])
    return CompiledGrid(
        insurer_id=INSURER_ID, insurer_name="HDFC ERGO General Insurance", source=SOURCE, sha256=sha256(path),
        validity=[ValidityWindow(start=date(2025, 2, 1), end=None, basis="explicit",
                                 citation=notes["effective"].citation)],
        tables=tables, mappings={"zone map": MappingTable(name="zone map", entries=entries)}, footnotes=notes,
        diagnostics=["no TP rate and no SATP column published",
                     "zone map is by state/city name; RTO state comes from the statutory registration code"])


class Adapter:
    def __init__(self, grid: CompiledGrid):
        self.g, self.zmap = grid, grid.mappings["zone map"]

    def _states(self, ctx):
        """State evidence, strongest first: printed RTO state; zone-map state named in the printed RTO location;
        statutory registration-code table (external reference, used only when the policy prints no state)."""
        names = {e.key for e in self.zmap.entries if e.key.casefold() != "ncr"}
        found: dict[str, list] = {}
        statutory = {x.casefold() for v in N.STATE_CODES.values() for x in v}
        for ev in ctx.facts.rto_state.distinct():
            text = ev.value.strip()
            hit = [n for n in names if n.casefold() == text.casefold()]
            if hit:
                for n in hit:
                    found.setdefault(n, []).extend(ev.citations)
            elif text.casefold() in statutory:      # a real state that the zone map does not list
                found.setdefault(text, []).extend(ev.citations)
            else:                                   # e.g. a code such as 'HR': not a state name — ignore it
                ctx.cache.setdefault("hdfc_state_ignored", []).append(text)
        if not found:
            for ev in ctx.facts.rto_location.distinct():
                for n in names:
                    if re.search(rf"(?<![a-z]){re.escape(n.casefold())}(?![a-z])", ev.value.casefold()):
                        found.setdefault(n, []).extend(ev.citations)
        if found:
            return {k: (v, "derived") for k, v in found.items()}
        out = {}
        for code in ctx.rto_codes():
            if code.value is None:
                continue
            for n in N.STATE_CODES.get(code.value[:2], ()):
                ref = Citation(source=N.STATE_CODES_REFERENCE, kind="reference", quote=f"{code.value[:2]} = {n}")
                out.setdefault(n, ([*code.citations, ref], "external"))
        return out

    def _zones(self, ctx) -> list[Option]:
        states = self._states(ctx)
        locs = [e.value.casefold() for e in ctx.facts.rto_location.distinct()]
        loc_cites = [c for e in ctx.facts.rto_location.distinct() for c in e.citations]
        out: dict = {}
        if not states:
            out[(None, "unknown")] = []
        for name, (scites, prov) in states.items():
            ents = self.zmap.find(name)
            if not ents:
                out.setdefault(("NOT_IN_MAP", prov), []).extend(scites)
                continue
            zones = {e.value["zone"] for e in ents}
            specific = [e for e in ents if not e.value["entry"].casefold().startswith("rest of")
                        and e.value["entry"].casefold() != name.casefold()]
            hit = [e for e in specific if any(e.value["entry"].casefold() in l for l in locs)]
            if len(zones) == 1:
                chosen, p = ents, prov
            elif hit:
                chosen, p = hit, prov
            else:
                chosen, p = ents, "unknown"          # city-level split but the RTO city is not named in the map
            if any(re.search(r"(?<![a-z])ncr(?![a-z])", l) for l in locs):   # only when the policy says NCR
                chosen = chosen + self.zmap.find("NCR")
            for e in chosen:
                out.setdefault((e.value["zone"], p), []).extend([*scites, e.citation, *(loc_cites if hit else [])])
        merged: dict = {}
        for (zone, prov), cites in out.items():
            old = merged.get(zone)
            merged[zone] = (prov if old is None or old[0] == prov else "conflict", (old[1] if old else []) + cites)
        ctx.cache["hdfc_zone"] = {z: c for z, (_, c) in merged.items()}
        ctx.cache["hdfc_zone_external"] = {z for z, (p, _) in merged.items() if p == "external"}
        multi = len(merged) > 1
        return [Option(z, "conflict" if multi and p not in ("unknown", "external") else p, tuple(c))
                for z, (p, c) in sorted(merged.items(), key=lambda kv: str(kv[0]))]

    def dimensions(self, ctx):
        return {
            "hdfc_zone": self._zones(ctx),
            "fuel": ctx.options("fuel", list(FuelType)),
            "has_ncb": ctx.flag("ncb_percent", lambda v: v > 0),
            "od_premium": ctx.options("od_premium"),
            "net_premium": ctx.options("net_premium"),
            "gross_premium": ctx.options("gross_premium"),
            "interp_slab_basis": [Option(b, "interpretation", (self.g.footnotes["slab"].citation,))
                                  for b in SLAB_BASES],
            "interp_rate_base": [Option(b, "interpretation", (_pcite(1, "rate tables · header 'Package'"),))
                                 for b in RATE_BASES],
        }

    def evaluate(self, s, ctx) -> Outcome:
        steps, pt = [], s["policy_type"]
        fn = self.g.footnotes
        if pt == "satp":
            return unsupported("HDFC ERGO grid has Package and SAOD columns only; no stand-alone TP rate",
                               citations=[_pcite(1, "Zone 1 / Zone 2 rate tables · column headers")])
        zone = s["hdfc_zone"]
        cites = ctx.cache.get("hdfc_zone", {}).get(zone, [])
        if zone is None:
            return undetermined("registration state not determinable from the policy")
        if zone == "NOT_IN_MAP":
            return unsupported("registration state is not listed in the HDFC ERGO zone map", citations=cites)
        warn = (["HDFC zone: registration state taken from the statutory registration-code table (external "
                 "reference); the policy does not print the state"] if zone in ctx.cache["hdfc_zone_external"] else [])
        steps.append(step("mapping", f"Registration state → {zone} (zone map)", cites))
        fuel = s["fuel"]
        if fuel is None:
            return undetermined("fuel type missing", steps)
        if fuel in (FuelType.petrol, FuelType.electric, FuelType.hybrid):
            group, fcite = "Petrol", [fn["ev_hybrid"].citation] if fuel != FuelType.petrol else []
        else:
            group, fcite = "Non-Petrol", [fn["non_petrol"].citation]
        steps.append(step("mapping", f"Fuel {fuel.value} → {group} columns", fcite))
        if group == "Petrol":
            ncb = "NCB & N-NCB"
        elif s["business_type"] == "new":
            ncb = "NCB"
            steps.append(step("footnote", "New business is treated as NCB", [fn["new_business"].citation]))
        else:
            ncb = "NCB" if s["has_ncb"] else "N-NCB"
        product = "Package" if pt == "comprehensive" else "SAOD"
        label = f"{product} / {group} / {ncb}"

        basis = s["interp_slab_basis"]
        if basis == "broker_aggregate_gwp":
            return undetermined("slab may be the broker's aggregate GWP ('slab achievement'), which a policy "
                                "document cannot show", steps, [fn["slab"].citation])
        premium = {"policy_od_premium": s["od_premium"], "policy_net_premium": s["net_premium"],
                   "policy_gross_premium": s["gross_premium"]}[basis]
        if premium is None:
            return undetermined(f"{basis.replace('_', ' ')} missing", steps)
        table = self.g.tables[zone]
        rows = [r for r in table.rows if N.in_band(premium, N.parse_amount_band(r.key["slab"]))]
        if len(rows) != 1:
            return undetermined(f"premium {premium} falls in {len(rows)} slabs (band boundaries)", steps,
                                [table.cite(r) for r in table.rows])
        row = rows[0]
        rate = row.rates[label]
        cite = table.cite(row, label)
        steps.append(step("lookup", f"{basis.replace('_', ' ')} {premium} → slab '{row.key['slab']}'; "
                          f"{zone} · {label} = {N.fmt_pct(rate)}", [cite, fn["slab"].citation]))
        rb = s["interp_rate_base"]
        od = ComponentRate(applicability=Applicability.applicable, rate_pct=rate, citations=[cite],
                           premium_basis="OD premium (interpretation)" if rb == "od_premium_only"
                           else "whole package premium (interpretation)")
        if pt == "saod":
            tp = ComponentRate(applicability=Applicability.not_applicable, note="stand-alone OD has no TP component")
        elif rb == "od_premium_only":
            tp = ComponentRate(applicability=Applicability.not_published, note="grid publishes no TP rate")
        else:
            tp = ComponentRate(applicability=Applicability.applicable, rate_pct=rate, citations=[cite],
                               premium_basis="whole package premium (interpretation)",
                               note="Package % read as applying to the whole package premium")
        return Outcome("rate", od, tp, steps=steps, warnings=warn)
