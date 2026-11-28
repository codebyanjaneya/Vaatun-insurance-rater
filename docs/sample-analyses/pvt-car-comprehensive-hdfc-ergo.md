# pvt-car-comprehensive-hdfc-ergo.pdf

Status **ambiguous** · insurer `hdfc_ergo` · confidence **low**  
Extraction: groq `qwen/qwen3.8-27b`, prompt 2026-11-28.3, privacy `redact`, completeness `ok`. Engine 0.1.0. Grid: `raters/hdfc-ergo/feb-2025/Pvt Car New Grid Eff 1st Feb'25 (HDFC ergo) 1.pdf`.

## Commission rates

| Component | Applicability | Rate | Applied to | Note |
|---|---|---|---|---|
| OD | undetermined | - | - | see candidates |
| TP | undetermined | - | - | see candidates |


## Confidence

- outcome depends on: interp_rate_base (interpretation), interp_slab_basis (interpretation)
- slab may be the broker's aggregate GWP ('slab achievement'), which a policy document cannot show

## Candidate outcomes (none is the answer)

1. when interp_rate_base=whole_package_premium, interp_slab_basis=policy_od_premium: OD applicable 15.0000, TP applicable 15.0000 (rate)
2. when interp_rate_base=od_premium_only, interp_slab_basis=policy_od_premium: OD applicable 15.0000, TP not_published  (rate)
3. when interp_rate_base=whole_package_premium, interp_slab_basis=policy_net_premium | interp_rate_base=whole_package_premium, interp_slab_basis=policy_gross_premium: OD applicable 17.5000, TP applicable 17.5000 (rate)
4. when interp_rate_base=od_premium_only, interp_slab_basis=policy_net_premium | interp_rate_base=od_premium_only, interp_slab_basis=policy_gross_premium: OD applicable 17.5000, TP not_published  (rate)
5. when interp_rate_base=od_premium_only, interp_slab_basis=broker_aggregate_gwp | interp_rate_base=whole_package_premium, interp_slab_basis=broker_aggregate_gwp: OD undetermined , TP undetermined  (undeterminable)

## Clarification questions

- none

## Unresolved grid interpretations

- interp_rate_base: od_premium_only, whole_package_premium — raters/hdfc-ergo/feb-2025/Pvt Car New Grid Eff 1st Feb'25 (HDFC ergo) 1.pdf · page 1 · rate tables · header 'Package'
- interp_slab_basis: policy_od_premium, policy_net_premium, policy_gross_premium, broker_aggregate_gwp — raters/hdfc-ergo/feb-2025/Pvt Car New Grid Eff 1st Feb'25 (HDFC ergo) 1.pdf · page 1 · footnote

## Missing, conflicting or rejected facts

- `brand_new` (missing): No field indicating new or used vehicle is printed.
- `fuel` (missing): No fuel type field is printed.
- `mfg_month` (missing): Only the year 2023 is printed for 'Year of Manufacture'; no month is provided.; Year of Manufacture field is redacted.
- `rto_state` (missing): page 3: label 'RTO' and the value are printed, but not adjacent
- `ncb_percent` (conflict): conflicting values: [Decimal('35'), Decimal('25')]
- `cpa_opted` (missing): page 1: not owner-driver CPA; page 3: not owner-driver CPA
- `rto_state` p.3: value rejected: label 'RTO' and the value are printed, but not adjacent
- `addons` p.3: value rejected: 'Zero Depreciation' is not an add-on cover list
- `addons` p.3: value rejected: 'Engine and Gear box Protection' is not an add-on cover list
- `addons` p.3: value rejected: 'Cost of Consumables' is not an add-on cover list
- `cpa_opted` p.1: value rejected: 'Compulsory Deductible' does not describe compulsory personal accident cover for the owner-driver
- `cpa_opted` p.3: value rejected: 'L.L. for Employees of Insured' does not describe compulsory personal accident cover for the owner-driver
- missing: `brand_new`
- missing: `variant`
- missing: `fuel`
- missing: `mfg_month`
- missing: `rto_code`
- missing: `rto_state`
- missing: `cpa_opted`

## Warnings

- HDFC zone: registration state taken from the statutory registration-code table (external reference); the policy does not print the state

## Extracted policy facts (with evidence)

| Fact | Value | Source | Evidence |
|---|---|---|---|
| insurer | HDFC ERGO General Insurance Company Limited | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “HDFC ERGO General Insurance Company Limited” |
| insurer | HDFC ERGO General Insurance Company Limited | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “HDFC ERGO General Insurance Company Limited” |
| insurer | HDFC ERGO General Insurance Company Limited | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.4 - “HDFC ERGO General Insurance Company Limited” |
| previous_insurer | TATA AIG GENERAL INSURANCE CO.LTD. | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “3/8/2026 of TATA AIG GENERAL INSURANCE CO.LTD.” |
| previous_insurer | TATA AIG GENERAL INSURANCE CO.LTD. | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “2026 of TATA AIG GENERAL INSURANCE CO.LTD.” |
| policy_type | comprehensive | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “PRIVATE CAR COMPREHENSIVE POLICY” |
| policy_type | comprehensive | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “Total Package Premium (a+b)” |
| policy_type | comprehensive | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.4 - “Product Name PRIVATE CAR COMPREHENSIVE POLICY” |
| vehicle_category | private_car | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “PRIVATE CAR COMPREHENSIVE POLICY” |
| vehicle_category | private_car | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “For Private Car Package” |
| vehicle_category | private_car | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.4 - “Product Name PRIVATE CAR COMPREHENSIVE POLICY” |
| make | MAHINDRA | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Make MAHINDRA”; pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “Make MAHINDRA” |
| model | BOLERO NEO-N10 (R) | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Model BOLERO NEO-N10 (R)”; pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “Model BOLERO NEO-N10 (R)” |
| cc | 1493 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Cubic Capacity / Watt 1493” |
| mfg_year | 2023 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Year of Manufacture 2023” |
| registration_number | HR-26 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Registration No HR-26” |
| registration_number | HR-26 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “RTO HR-26” |
| rto_location | GURGAON | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “RTO GURGAON”; pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “RTO GURGAON” |
| ncb_percent | 35 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Less: No Claim Bonus (35%)” |
| ncb_percent | 25 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “NCB 25%” |
| ncb_percent | 35 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “Less: No Claim Bonus (35%)” |
| ncb_percent | 25 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “NCB 25%” |
| od_premium | 8053 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Net Own Damage Premium (a) 8053” |
| od_premium | 8053 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “Net Own Damage Premium(a) 8053” |
| tp_premium | 3816 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Net Liability Premium (b) 3816” |
| tp_premium | 3816 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “Net Liability Premium (b) 3816” |
| net_premium | 11869 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Total Package Premium (a+b) 11869” |
| net_premium | 11869 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “Total Package Premium (a+b) 11869” |
| gross_premium | 14005 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Total Premium 14005” |
| gross_premium | 14005 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “Total Premium 14005” |
| policy_start | 2026-03-29 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Period of Insurance From 29 Mar, 2026 00:01 hrs” |
| policy_start | 2026-03-29 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “From Date & Time 29/03/2026 00:01 hrs” |
| issue_date | 2026-03-26 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Issue Date 26/03/2026” |
| issue_date | 2026-03-26 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “Issuance Date 26 Mar 2026” |
| od_term_years | 1 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Policy Year Year 1” |
| od_term_years | 1 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “Policy Year Year 1” |
| addons | Zero Depreciation, Engine and Gear Box Protection, Cost of Consumables, Return to Invoice, Emergency Assistance Wider, Loss of Personal Belonging, Enhanced Roadside Assistance Cover | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Zero Depreciation (IR”; pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Engine and Gear Box Protection (IR”; pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Cost of Consumables (IR” |

## Decision trace

1. **facts** - Received policy facts for pvt-car-comprehensive-hdfc-ergo.pdf  
   _cites: pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “HDFC ERGO General Insurance Company Limited”; pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “HDFC ERGO General Insurance Company Limited”; pvt-car-comprehensive-hdfc-ergo.pdf p.4 - “HDFC ERGO General Insurance Company Limited”; pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “3/8/2026 of TATA AIG GENERAL INSURANCE CO.LTD.”_
2. **validation** - 6 fact issue(s) recorded
3. **routing** - Insurer 'HDFC ERGO General Insurance Company Limited' → HDFC ERGO General Insurance grid  
   _cites: pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “HDFC ERGO General Insurance Company Limited”; pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “HDFC ERGO General Insurance Company Limited”; pvt-car-comprehensive-hdfc-ergo.pdf p.4 - “HDFC ERGO General Insurance Company Limited”; raters/hdfc-ergo/feb-2025/Pvt Car New Grid Eff 1st Feb'25 (HDFC ergo) 1.pdf ·_
4. **grid_validity** - Grid applicability: covered — policy dates fall within the explicitly stated grid period; the grid states no end date  
   _cites: raters/hdfc-ergo/feb-2025/Pvt Car New Grid Eff 1st Feb'25 (HDFC ergo) 1.pdf · page 1 row page header_
5. **enumeration** - Evaluating 48 scenario(s) over decisive dimensions  
   _cites: pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “3/8/2026 of TATA AIG GENERAL INSURANCE CO.LTD.”; pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “2026 of TATA AIG GENERAL INSURANCE CO.LTD.”; pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “HDFC ERGO General Insurance Company Limited”; pvt-car-comprehensive-hdfc-ergo.pdf p.3 - “HDFC ERGO General Insurance Company Limited”_
6. **ambiguity** - 5 distinct outcomes depending on ['interp_rate_base', 'interp_slab_basis']
7. **result** - Status ambiguous: OD undetermined —, TP undetermined —
