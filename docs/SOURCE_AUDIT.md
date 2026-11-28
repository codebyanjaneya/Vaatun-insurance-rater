# Source Audit — Insurance Rater Agent Challenge

Audit date: 2026-11-27. Phase: source analysis only (no application code).
Bundle root: `insurance-rater-agent-challenge/` (all paths below are relative to it).

## Errata (found during implementation, 2026-11-27)

Rechecked against the original files while writing the parsers:

1. Go Digit duplicate key (`TN_Good`, `CNG`, `All`) — `4W SATP` rows 264 and 265 carry the **same** rate (0.05); it cannot produce conflicting results.
2. Go Digit `NE_REF` **does** have SATP rows (`NE_Ref`; case difference only). Statement in §2.2/A10 that it has none is wrong.
3. Go Digit `4W New Business 1+3` cluster names **do** match `4W  RTO` column D ("4W Package") case-insensitively, so brand-new private-car package policies are partially covered (the CD2 % does not state which premium component it applies to).
4. Tata AIG loads in ~1 s with openpyxl read-only mode; the ">2 min" note in §2.4 applied to full (non-read-only) loads.

## 0. Method and integrity

- All 10 files in `MANIFEST.json` verified with SHA-256 **before and after** the audit: 10/10 OK. No source file was modified.
- Tools (all local): PyMuPDF (render + text layer), `pdftotext -layout` (poppler), openpyxl (formula workbook + `data_only` cached-value workbook loaded side by side), pandas. No external services, no paid APIs, no OCR engine (Tesseract is not installed).
- Image-only PDF pages were rendered to PNG locally (110–170 dpi) and read visually (AI-assisted transcription). This is equivalent to manual OCR: values quoted below were transcribed by reading the rendered page, not by a deterministic OCR engine.
- Citation format: XLSX → `file · Sheet!Cell`; PDF → `file · page N · region`.

### Coverage statement (honest scope)

| Source | Inspected | Depth |
|---|---|---|
| 4 policy PDFs (40 pages) | Yes | Every page viewed as thumbnail; every schedule / proposal / premium page read at high resolution. Wording/T&C pages triaged only. |
| HDFC ERGO grid PDF (2 pages) | Yes | Full, both pages, text layer + render. |
| Go Digit XLSX (14 sheets) | Yes | Structure of all 14 sheets; full cell-level read of `4W SATP`, `4W  RTO`, `4W New Business 1+3`. CV / TW / taxi / bus sheets: structure only (out of private-car scope). |
| Reliance XLSX (8 sheets) | Yes | Full read of `PRIVATE CAR COMP, SAOD & STP`, `Enabler, PO Guidelines & T&C`, `RTO List`, `Make Model wise segment`; `FEB'26 - Grid` region rows + PC-STP columns; `TW SCOOTER GRID` structure only; `Short Term Taxi` and `Contest` are empty (A1:A1). |
| Tata AIG XLSX (7 sheets, 2 hidden) | Yes | Full read of `General Guidelines`, `Pvtcar` (560 rate rows × 55 clusters, values + formulas); hidden `pci checks` / `cv checks` header + formula patterns; `CV`, `TW`, `Pvtcar_Extended Warranty` structure only. |

## 1. Policy PDFs

**All four policy PDFs have no text layer** (`page.get_text()` returns 0 chars on all 40 pages; each page is one embedded image). OCR / vision extraction is mandatory for every uploaded policy; a text-layer-only parser would extract nothing.

### 1.1 `sample-policies/pvt-car-comprehensive-hdfc-ergo.pdf` (9 pages)

Page map: p1 Certificate/Schedule; p2 broker block + QR; p3 Proposal Form cum Transcript (repeats schedule); p4–p9 Customer Information Sheet / wordings.

| Fact | Value | Evidence |
|---|---|---|
| Insurer | HDFC ERGO General Insurance | p1 header |
| Policy type | Private Car Comprehensive (Package) | p1 title "PRIVATE CAR COMPREHENSIVE POLICY"; p3 "Private Car Package" |
| Make / model | MAHINDRA / BOLERO NEO-N10 (R), Body SUV, 7 seats | p1 Vehicle Details |
| Registration / RTO | HR-26-…; RTO GURGAON (Haryana) | p1 Vehicle Details |
| CC | 1493 | p1 "Cubic Capacity /Watts" |
| Year of manufacture | 2023 | p1 |
| **Fuel** | **Not stated anywhere** | p1, p3 vehicle blocks have no fuel field; CNG/LPG kit IDV = 0 |
| Previous insurer | TATA AIG GENERAL INSURANCE CO.LTD. (valid 29/03/2025–28/03/2026) | p1 "Previous Policy No." row |
| Business type (derived) | Rollover (previous insurer ≠ HDFC ERGO) | derived from above |
| NCB | **Conflict:** NCB box = 25%; premium line "Less: No Claim Bonus (35%)" = 852 on basic OD 2433 (852/2433 = 35.0%) | p1 NCB cell vs Own Damage block |
| Premium | Net OD (a) 8,053; Net Liability (b) 3,816 (Basic TP 3,416 + LL driver 50 + LL employees 350); Total Package (a+b) 11,869; GST 2,136; Total 14,005 | p1 Premium Details |
| Period | 29/03/2026 – 28/03/2027; issued 26/03/2026 | p1 |

### 1.2 `sample-policies/pvt-car-comprehensive-reliance.pdf` (15 pages)

Page map: p1 welcome; **p2 Schedule**; p3–p4 schedule continuation / NCB table; p5 Risk Assumption Letter; p6–p8 info; p9–p14 Proposal Form; p15 declarations.

| Fact | Value | Evidence |
|---|---|---|
| Insurer | Reliance General Insurance | p2 header |
| Policy type | Private Car Package | p2 title "Reliance Private Car Package Policy- Schedule"; p5 "Vehicle Own Damage + Third Party Coverage" |
| Make / model | RENAULT KWID 1.0 RXT O | p2 Insured Vehicle Details |
| Registration / RTO | UP16CS…; RTO Location "UTTAR PRADESH - Noida" | p2; p9 Q13/Q15 |
| CC | 999 | p2 "CC / HP"; p9 Q17 |
| Mfg | OCT-2020; Regd 24-Dec-2020 | p2; p5 |
| **Fuel** | **Not explicitly stated.** p11 Q23 "driven by non-conventional source of power?" — both Yes/No unticked; CNG/LPG kit IDV 0.00 (p2); bi-fuel cover not opted (p5) | p2, p5, p11 |
| Previous insurer | Reliance General Insurance Company Ltd., Package, prev NCB 20%, no claims | p13 Q44–Q50; p5 Previous Policy Details |
| Business type (derived) | **Renewal** (same insurer). Note p9 Q11 "existing Reliance customer: No" contradicts; challenge rule (same current+previous insurer → renewal) governs. | p13 Q44 |
| NCB | 25% | p2 "Deduct 25 % for NCB" |
| Premium | Total OD premium 4,714.00; Total Liability 2,519.00 (Basic TP 2,094 + CPA 375 + LL driver 50); Total Package 7,233.00; IGST 1,302; Total 8,535 | p2 Premium Summary |
| Add-ons | Nil Dep, Consumables, Engine Protector, Personal Belongings, Key Protect, EMA, RSA (no Tyre / RTI) | p2 |
| Period | 23-Dec-2025 – 22-Dec-2026; tax invoice 12-Dec-2025 | p2 |

### 1.3 `sample-policies/pvt-car-satp-go-digit.pdf` (4 pages)

| Fact | Value | Evidence |
|---|---|---|
| Insurer | Go Digit General Insurance | p1 |
| Policy type | Stand-alone TP ("Digit Private Car Liability Only Policy") | p1 header |
| Make / model | HYUNDAI / SANTRO NEW/1.1MT CORPORATE | p1 Vehicle Details |
| RTO | "Kanpur Nagar, UTTAR PRADESH"; registration UP78… | p1 |
| Fuel | Petrol | p1 "Fuel Type" |
| CC | 1086 | p1 |
| **Year of Mfg** | **"0001-01-01" — invalid placeholder**; Year of Regn 2019 | p1 |
| Previous insurer | Go Digit General Insurance Limited (expiry 24-Mar-2026) | p2 Other Details |
| Business type (derived) | Renewal | p2 |
| Premium | Basic TP 3,416 + LL paid driver 50 = Net 3,466; GST 623.88; Final 4,089.88 | p2 Liability Premium |
| Period | 25-Mar-2026 – 24-Mar-2027; issued 24-Mar-2026 | p1 |

### 1.4 `sample-policies/pvt-car-satp-tata-aig.pdf` (12 pages)

| Fact | Value | Evidence |
|---|---|---|
| Insurer | TATA AIG General Insurance | p1 |
| Policy type | Stand-alone TP ("Auto Secure - Liability Only Policy"; Third-Party Cover) | p1 |
| Make / model | MARUTI / ZEN ESTILO / LXI CNG, Hatchback | p4 Vehicle Details; p11 item 3 |
| Fuel | CNG | p4; p11 item 5 |
| CC | 998 | p4 "CC/KW" |
| Mfg | 2011; Regd 02/11/2011 | p4 |
| RTO | Registration DL 9C…; **RTO Location "DELHI"**, Zone "A" (TP tariff zone) | p4 Zone Details |
| Previous insurer | TATA AIG, Package, expired **30/08/2024** | p11 Previous Insurance Details |
| Business type (derived) | Renewal (same insurer). **Note:** ~19-month gap between previous expiry and new start 01/04/2026. | p11 vs p1 |
| Premium | Basic TP 2,094 + CNG kit TP (IMT 25) 60 = Net 2,154; IGST 388; Total 2,542 | p5 Schedule of Premium |
| Period | 01/04/2026 – 31/03/2027; receipt 31/03/2026 | p1; p10 |
| CPA | Not opted ("Have standalone CPA >= 15 L") | p11 item 8 |

## 2. Commission grids

### 2.1 HDFC ERGO — `raters/hdfc-ergo/feb-2025/Pvt Car New Grid Eff 1st Feb'25 (HDFC ergo) 1.pdf`

- Text layer present (1,557 chars p1) but `pdftotext` scrambles column order; table structure must be taken from the rendered layout (or a table extractor with cell geometry). Values were verified visually.
- **p1 top: "Effective from 1st Feb'25"** — no end date.
- Two rate tables, **Zone 1** and **Zone 2** (p1). Columns: Package {Petrol: NCB & N-NCB; Non-Petrol: NCB, N-NCB}, SAOD {same}. Rows ("Category*"): `<10k`, `>10-50k`, `>50k-1L`, `>1L-2L`, `>2L`.

| Zone 2 row | Pkg Petrol | Pkg Non-Petrol NCB | Pkg Non-Petrol N-NCB | SAOD Petrol | SAOD NP NCB | SAOD NP N-NCB |
|---|---|---|---|---|---|---|
| <10k | 15.00% | 15.00% | 10.00% | 15.00% | 11.00% | 10.00% |
| >10-50k | 17.50% | 17.50% | 10.00% | 17.50% | 12.00% | 10.00% |
| >50k-1L | 20.00% | 20.00% | 12.00% | 20.00% | 13.00% | 10.00% |
| >1L-2L | 22.00% | 22.00% | 12.00% | 22.00% | 14.00% | 10.50% |
| >2L | 23.00% | 23.00% | 12.50% | 23.00% | 15.00% | 10.50% |

(Zone 1 table read and recorded likewise: 17.50/19.50/21/23/25 Petrol, etc.)

- Footnotes (p1, under tables):
  1. "Slab will be calculated basis comprehensive + SAOD GWP on PVT CAR (SATP premium is excluded for slab achievement)"
  2. "*Non Petrol includes Diesel, CNG, LPG"
  3. "#New Business will be considered as NCB"
  4. "# EV and Hybrid is to be considered in Petrol Grid"
- Zone mapping table (p1 bottom → p2): Zone / State Name / Zone-1 / Zone-2. Relevant: **Haryana → Zone-2** (p2 NORTH row 1), **NCR → Zone-2** (p2), Delhi → Zone-1 (p2). City-level splits exist (e.g. Karnataka: BANGALORE Zone-1 / Rest of Karnataka Zone-2; Gujarat: AHMEDABAD, VADODARA, DAMAN, DNH Zone-1 / Rest of Gujarat Zone-2; Assam: Rest of Assam, KAMRUP Zone-1 / Nagaon Zone-2; Tamil Nadu: ANDAMANS Zone-1 / Rest of TN Zone-2).
- **Lookup dimensions:** Zone (state/city → zone) × Product (Package/SAOD) × Fuel group (Petrol incl. EV/Hybrid vs Non-Petrol) × NCB flag (NCB / N-NCB; new business = NCB) × Slab.
- **Not covered:** no SATP column, no TP rate anywhere, no RTO-code table (state/city names only), no vehicle age/CC/make dimension, states absent from the map (e.g. Puducherry, Ladakh, Lakshadweep).
- **Unresolved semantics:**
  - *Slab basis.* Footnote 1 speaks of "slab achievement", which in broker grids usually means the broker's aggregate GWP volume (period unknown), not a per-policy premium. Under a per-policy reading, it is unclear whether OD-only, package net (a+b) or gross-with-GST is used.
  - *Rate base.* Single "Package" % with no OD/TP split and no statement of which premium it applies to.
  - *Effective date.* Grid effective 1-Feb-2025; HDFC sample issued 26-Mar-2026.

### 2.2 Go Digit — `raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx`

14 sheets, no defined names, no hidden sheets. Private-car relevant: `4W SATP` (A1:F328, 119 formulas), `4W New Business 1+3` (A1:I31), `4W  RTO` (A1:F1724, note **two spaces** in name).

- `4W  RTO` header row 2: `B2` RTO Code, `C2` **4WTP** cluster, `D2` 4W Package cluster, `E2` 4WSAOD cluster, `F2` PLR Cluster. 1,722 unique RTO codes, no duplicates. Codes have no hyphen (`UP78`).
- `4W SATP` header row 2: `B2` Cluster, `C2` Segment, `D2` Age, `E2` **"Max CD2"** (rate, fraction), `F2` Note. Column A is a helper `=B&C&D` concatenation key (the 119 formulas); cached values match.
- Segment vocabulary is **inconsistent per cluster**: `Petrol<1000`, `Petrol>1000`, `Petrol 1000-1500`, `Petrol>1500`, `CNG`, `CNG<1000`, `CNG>1000`, `CNG 1000-1500`, `CNG >1500`, `CNG>1500`, `Diesel`, `Diesel<1500`, `Diesel>1500`. Age vocabulary: `All`, `<10`, `>10` (age exactly 10 is undefined).
- Cluster-name mismatches between `4W  RTO!C` and `4W SATP!B`: case/whitespace (`AP TS_BAD` vs `AP TS_Bad`, `AP TS_Good1 ` trailing space, `DELHI` vs `Delhi`), composite rows (`Delhi/NCR`, `AP TS_Good1/Good2`, `JH_Bad/JH_Good`), and **`NE_REF` has no SATP rows at all** (→ unsupported).
- Duplicate key: (`TN_Good`, `CNG`, `All`) appears twice → must be detected and treated as ambiguous if values differ.
- Decline/exclusion notes in `F`: F27 "More than 1500CC and 10+age is declined"; F67, F68, F69, F70 "Few RTOs … are declined" (RTOs not listed → cannot be resolved deterministically); F120, F163 "1000-1500CC and <10 age is declined"; F180, F324 "Few RTOs for 1000-1500CC segment are declined"; F244. Rows with rate 0 (e.g. `All_India_Decline`, B3:E8) represent declines.
- `4W New Business 1+3`: CD2 for brand-new 1+3 policies by cluster × make group (B3:H3); "Renault" appears in **both** G3 and H3 (ambiguous make grouping). Column I = 3+3 product.
- **No sheet for 4W comprehensive/SAOD old business** → a Go Digit renewal/rollover package or SAOD policy is **unsupported** by this file.
- Rate base for SATP is not stated in the workbook.

### 2.3 Reliance — `raters/reliance-indusind/feb-2026/Reliance Broking Premier  FEB 26 Grid.xlsx`

8 sheets, no formulas, no hidden sheets. **Rates in the PC sheet are percentages (25 = 25%); the CV grid uses fractions (0.71).**

- `PRIVATE CAR COMP, SAOD & STP` (A1:Q17): `A1` "Pvt Car Old Business Grid- Jan-26" (title says Jan-26, file says FEB 26). Columns `A2` Zone (merged A3:A6, A7:A10, A11:A13, A14:A17), `B2` RTO region, `C2` Petrol/Bifuel/Comp, `D2` Diesel/EV/Comp, `E2` SA OD, `F2` STP. Every STP value (F3:F17) = 0.
  - Row 11: **Delhi** → C11 22.5, D11 10, E11 20, F11 0.
  - Row 13: UP, Haryana, Rajasthan → 12.5 / 5 / 15 / 0.
  - T&C (merged H1:Q6): `H2` "payout will made on OD Premium"; `H3` "Payout for < 1000 CC, PO will be 5% lesser than the above Grid"; `H4` standalone ZD −2.5%; `H5` EW flat 20%; `H6` "Addon Bundle (Tyre / RTI) if Sourced, 2.5% Additional Payout".
- `RTO List` (A1:E1502): `Region_Code` (hyphenated `UP-16`), `Column1` (`UP16`), `Region_City`, `Market_Type`, `Zone`. **Row 1253: UP-16 / UP16 → Region_City "Delhi", T20, NORTH.** Duplicate codes AP-207, AP-307 (Hub + Spoke rows, same region — harmless).
- `Region_City` vocabulary (e.g. `Up1`, `Up2`, `Hp And Jammu`, `Rom`, `Guj 1`, `Kolkata`, `Siliguri`) matches the CV grid `FEB'26 - Grid!C5:C76`, **not** the coarser PC-sheet `B` column. A derived Region_City → PC row table is required (direct for "Delhi", "Kerala", "Goa"…; grouped for e.g. `Up1`/`Up2` → "UP, Haryana , Rajasthan"). This derived table is not in the source and must be documented as an interpretation.
- `Make Model wise segment` (A1:C536): MAKE / MODEL_NO / VEHICLE_SEGMENT; e.g. C397 RENAULT KWID → SMALL. **Not referenced by the PC grid**; no fuel column.
- `Enabler, PO Guidelines & T&C`: M&HCV, school-bus, volume slabs, hygiene rules (A44–A48: premium dishonour recoveries, full recovery for wrong risk attributes, "A47 CPA is mandatory for all policies, Else 1% PO shall be deducted", NCB falsification −2.5%), synergy enablers. CPA rule plausibly applies to private car.
- `FEB'26 - Grid` AR–AT ("PC STP Non-Diesel" <1000 / 1000–1500 / >1500): all 0 for all 72 regions, consistent with PC STP = 0.
- **Unresolved semantics:** "5% lesser" (H3) — percentage points (22.5 → 17.5) vs relative (22.5 × 0.95 = 21.375). Indian broker-grid convention is percentage points; source does not say.

### 2.4 Tata AIG — `raters/tata-aig/march-2026/Tata AIG Standard Grid_Communication_Mar'26_F_v2_0212.xlsx`

7 sheets; `cv checks` and `pci checks` are **hidden** (≈46k formulas each). Workbook is slow to load (>2 min with two openpyxl passes); pre-parse at build time.

- `General Guidelines`: C7 "Payout % for Pvt Car- **SATP on Net Premium; Package and SAOD on OD premium**"; C9 LTTP excluded; C10 "RTO Cluster identification- for all policies_RTO mapped on policy; for Brand New- If RTO is not available; producer tagged to branch…"; C11–C16 calculation precedence (policy-specific → fleet → PAN → code → standard grid); C5 GWP-based incremental COA in addition to base.
- `Pvtcar`: `F1` "Standard Grid for Pvt Car LOB to be applicable from 1st Nov'25 policies"; `F2` "Package/SAOD % on OD Premium; SATP % on Net Premium"; `F3` "Below COA Rates would be Base Commission processed, Additionally GWP Based Rule will be Applicable".
  - Rate rows 6–565 (560 rows). Key = `F` (`=H&G&I&J&K&L`): `G` Type ∈ {Mini, Compact, Mid Size, MPV SUV, High End, Ultra High End, Quadricycle}; `H` Business Type ∈ {Brand New, Renewal, Rollover}; `I` Fuel ∈ {Diesel, CNG, Electric, Other Than Diesel}; `J` Section ∈ {Package, SATP, SAOD}; `K` NCB ∈ {Yes, No, All}; `L` Add On ∈ {Yes, No, All}.
  - Columns M–BO = 55 RTO clusters (header row 5), e.g. **V5 "DELHI"**, BH5–BJ5 UP1/UP2/UP3, AE5/AF5 KA1/KA2, AI5–AK5 MP1–3, AR5–AV5 RJ1–5, AY5–BB5 ROM1–4, BC5 ROOD, AW5 ROE, BO5 ROWB2.
  - Row 567: `SUBTOTAL(9, …)` checksums per column.
  - Columns A–E and BQ–BR: an unaligned helper list (HE/UHE flags, "Slab 1" concat strings), **not** row-aligned with G–L — ignore for lookup.
- **Missing mapping tables:** no RTO-code → cluster table and no make/model → Type (segment) table anywhere in the workbook (searched all sheets incl. hidden). Cluster must come from the policy's printed RTO location; e.g. "DELHI" maps by exact name, but `UP1/UP2/UP3`, `KA1/KA2`, `MP1–3`, `RJ1–5`, `ROM1–4`, `PB1/PB2` cannot be resolved from source → unsupported/ambiguous unless all candidate columns agree.
- No vehicle-age dimension in `Pvtcar`.
- Hidden `pci checks` (A3:…): pivot of the same keys with an extra `Business Slab` (Slab 1–7) dimension; formulas are `=Gn-Gm` difference checks. Treat as internal QA / GWP rule, not base commission.

## 3. Lookup traces for the sample policies

### 3.1 Go Digit SATP — **Resolved: OD not applicable, TP 29.5%**

1. Policy: SATP, Petrol, 1086 cc, RTO UP78 (Kanpur Nagar), renewal — `pvt-car-satp-go-digit.pdf · p1, p2`.
2. `4W  RTO!B1609` = `UP78` → `C1609` (4WTP) = **`UP_Bad`**.
3. Segment: Petrol, 1086 cc > 1000 → `Petrol>1000` (UP_Bad offers only `Petrol<1000` / `Petrol>1000`).
4. Age: `4W SATP!D293` = `All` → invalid mfg year (0001-01-01) does **not** block resolution.
5. `4W SATP!B293:E293` = UP_Bad / Petrol>1000 / All / **0.295**. `F293` empty (no note). Not in `All_India_Decline`.
6. Result: TP **29.5%**; OD **not applicable** (stand-alone TP). Rate base not stated in the workbook (likely net TP premium ₹3,466).

### 3.2 Tata AIG SATP — **Resolved: OD not applicable, TP 38%**

1. Policy: SATP, CNG, 998 cc, RTO Location "DELHI", previous insurer TATA AIG → Renewal — `pvt-car-satp-tata-aig.pdf · p4, p5, p11`.
2. Cluster: policy RTO location "DELHI" = `Pvtcar!V5` "DELHI" (exact name; no RTO table exists in source).
3. Fuel `CNG` = `Pvtcar!I` vocabulary `CNG`. Section `SATP`. NCB/Add-on = `All` on SATP rows.
4. Segment (Mini vs Compact for Zen Estilo) is **not determinable** from source, but all seven Renewal-CNG-SATP rows give the same DELHI value: `Pvtcar!V511, V515, V519, V523, V527, V531, V535` = **0.38**. The Rollover rows (`V539…V563`) are also 0.38, so the 19-month lapse/business-type question does not change the result.
5. Base: `General Guidelines!C7` / `Pvtcar!F2` → SATP % on **Net Premium** (₹2,154).
6. Result: TP **38%**; OD **not applicable**.

### 3.3 HDFC ERGO Comprehensive — **Candidate OD 17.50%; status should be AMBIGUOUS until slab and TP rules are decided**

1. Policy: Package, Gurgaon (Haryana), NCB > 0 (25% or 35%, conflict immaterial), fuel unknown, rollover — `…hdfc-ergo.pdf · p1`.
2. Zone: Haryana → Zone-2 (`HDFC grid · p2 · NORTH/Haryana row`); NCR → Zone-2 (same page) — both agree.
3. Fuel: unknown, but in Zone 2 Package the Petrol (NCB & N-NCB) column equals the Non-Petrol NCB column on every row (p1 Zone 2 table). With NCB > 0, **fuel does not change the rate**.
4. Slab: per-policy reading with package GWP 11,869 (or 14,005 incl. GST) → `>10-50k` → **17.50%** (Zone 2 · Package · Petrol/Non-Petrol NCB · row >10-50k). If the slab used OD only (8,053) → `<10k` → 15.00%. If the slab is broker aggregate volume → not determinable.
5. TP: the grid publishes no TP rate and does not say whether "Package %" applies to OD or the whole package premium.
6. Grid effective 1-Feb-2025; policy issued Mar-2026.

### 3.4 Reliance Comprehensive — **Candidate OD 17.5% (if Petrol), TP 0%; strictly AMBIGUOUS on fuel**

1. Policy: Package, renewal, 999 cc, RTO UP16 (Noida), NCB 25%, fuel not explicitly stated — `…reliance.pdf · p2, p5, p11, p13`.
2. `RTO List!B1253` UP16 → `C1253` **"Delhi"** (`E1253` NORTH). Noida is rated as **Delhi**, not as "UP, Haryana, Rajasthan".
3. `PRIVATE CAR COMP, SAOD & STP!B11` Delhi → `C11` Petrol/Bifuel/Comp **22.5**, `D11` Diesel/EV/Comp **10**.
4. `H3` "< 1000 CC … 5% lesser": 999 < 1000 → Petrol 22.5 − 5 = **17.5**; Diesel 10 − 5 = **5** (percentage-point reading).
5. `H2` "payout will made on OD Premium" → TP component earns no payout; `F11` STP = 0 → TP **0%** (a published zero, not "not applicable").
6. `H6` add-on bonus: Tyre/RTI not present → no +2.5%. CPA present (₹375) → `A47` 1% deduction not triggered.
7. Fuel: the policy does not state it. Renault Kwid 1.0 is sold only as petrol (general knowledge, **not** source evidence). The engine must not silently assume this.
8. Grid sheet titled Jan-26 / file Feb-26; policy issued 12-Dec-2025.

## 4. Missing information, ambiguities, unsupported cases

| # | Issue | Impact | Proposed handling (needs approval) |
|---|---|---|---|
| A1 | HDFC slab basis (per-policy vs broker aggregate; OD vs package vs gross) | 15% vs 17.5% vs undeterminable | Configurable rule with explicit citation of footnote; default per-policy package net premium; confidence "medium" |
| A2 | HDFC grid has no TP rate and no rate base | TP unknown | Return TP "not published by grid" → status ambiguous/partial |
| A3 | Reliance fuel missing | 17.5% vs 5% | Ask clarifying question in UI; never auto-infer from model without flagging |
| A4 | Reliance "5% lesser" semantics | 17.5 vs 21.375 | Percentage points; documented assumption |
| A5 | HDFC NCB 25% vs 35% conflict | none for this grid (only NCB>0 matters) | Record conflict in trace |
| A6 | Digit mfg year invalid | none here (Age=All) | Fail only when grid row needs age |
| A7 | Tata segment unknown (no model→Type table) | none here (all segments equal) | "All candidate rows agree" rule; else ambiguous |
| A8 | Tata RTO → cluster table absent | blocks UP/KA/MP/RJ/ROM/PB clusters | Exact name match only; else unsupported |
| A9 | Digit "Few RTOs … are declined" without list | cannot verify decline | Lower confidence + warning when such a note is on the matched row |
| A10 | Digit has no 4W package/SAOD old-business sheet | unsupported | Return unsupported with citation |
| A11 | HDFC grid has no SATP | unsupported for HDFC SATP | Return unsupported |
| A12 | Grid effective-date mismatches (HDFC Feb-25, Reliance Jan/Feb-26 vs Dec-25 policy) | possible wrong period | Warn; use the only supplied grid; reduce confidence |
| A13 | Tata 19-month lapse but same insurer | renewal vs rollover; no impact here | Challenge rule → renewal; record lapse |
| A14 | Digit age boundary (exactly 10), duplicate key, case/whitespace cluster names | wrong/no match | Normalise; detect duplicates; ambiguous on boundary |
| A15 | Digit "Max CD2" is a maximum | reported as the grid rate | Document |
| A16 | Rate units differ (25 vs 0.25) | display bugs | Normalise to Decimal percent at ingestion |

## 5. Recommended architecture (unseen policies)

1. **Ingestion & storage** — upload PDF → SHA-256 → durable object storage (e.g. Supabase Storage / S3) + `runs` row in Postgres (status, timestamps, hash). Never local disk only.
2. **Page imaging** — PyMuPDF renders each page (≈150 dpi); keep any text layer when present.
3. **Fact extraction (LLM, vision)** — one structured-output call per document returning each field as `{value, raw_text, page, confidence}` with `null` allowed; prompt forbids guessing. Fields: insurer, previous insurer, policy type, make/model/variant, fuel, cc, mfg year, reg date, registration/RTO code, RTO location text, NCB (all stated values), premium breakup (OD, TP, net, gross), period, issue date, add-ons, CPA.
4. **Deterministic validation** — schema + cross-checks (NCB % vs NCB amount, TP premium vs cc band, insurer header vs filename, invalid years) → warnings/conflicts recorded in the trace.
5. **Normalisation** — RTO code from registration (`HR-26`→`HR26`), fuel synonyms, policy type (Package/Comprehensive/SATP/Liability Only/SAOD), business type rule (same insurer → renewal; else rollover; none → new).
6. **Grid compilation (build-time, not runtime)** — per-insurer adapters parse the original files into versioned JSON rule tables where **every row carries its source citation** (file, sheet, cell range / page + row). Checked into the repo; regenerated by a script; checksummed against `MANIFEST.json`. HDFC PDF table transcribed into a reviewed JSON with page/row citations (text layer order is unreliable).
7. **Rating engine (pure Python, no LLM)** — insurer router → mapping steps → candidate row set → footnote/T&C modifiers → result. Status rules: `resolved` (single value), `ambiguous` (candidates disagree / required fact missing with >1 outcome), `unsupported` (no grid/sheet/cluster/decline). "All candidates agree" collapses unknown dimensions safely. OD for SATP = `not_applicable`.
8. **Trace & citations** — ordered steps `{step, input, rule, output, citations[]}`; confidence derived deterministically from extraction confidence + warnings.
9. **Clarification loop** — when an ambiguity is caused by one missing fact (e.g. fuel), the UI asks the user; the answer is stored as a user-provided fact with provenance and the run re-rated.

## 6. Deployment, storage, privacy, testing, cost

- **Deployment:** Next.js frontend (Vercel) + FastAPI backend in a container (Render / Fly.io / Railway). Grids packaged with the backend image.
- **Persistence:** Postgres (runs, facts, results, traces as JSONB) + object storage for PDFs; both managed (Supabase covers both). Survives restarts/redeploys; README must state this.
- **Privacy:** synthetic fixtures, but treat uploads as PII: private bucket, signed URLs, no PDFs in logs, API keys only in env vars, optional simple auth / access code. Sending page images to an LLM provider is an external transfer — disclose in README and choose a provider with no-training data terms.
- **Testing:** unit tests per adapter (cell-level golden checks: e.g. Digit UP78→UP_Bad→0.295), engine tests on synthetic fact sets (each status, each footnote, boundary values, missing fields), extraction tests with recorded LLM responses (no live calls in CI), storage boundary tests against a test DB/bucket, and end-to-end tests for the four samples asserting status + rates + citation presence.
- **Cost:** ~10–40 page images per policy; send only schedule/proposal pages (page triage by cheap first pass or heuristics) to cut tokens. Cache results by PDF hash. Per-policy LLM cost not yet measured — benchmark on the four samples before choosing a model; free tiers of Supabase/Vercel/Render suffice for review load (watch cold starts and Tata workbook parse time → pre-compile grids).

## 7. Next milestone (pending approval)

Decide A1–A4 policy questions, then implement: grid compilers (4 adapters → cited JSON) + deterministic engine + unit tests for the four traces above, before any UI or LLM work.
