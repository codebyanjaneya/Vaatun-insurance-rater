# pvt-car-comprehensive-hdfc-ergo.pdf

Status **ambiguous** · insurer `hdfc_ergo` · confidence **low**  
Extraction: claude `claude-opus-5-5`, prompt 2026-11-28.3, privacy `redact`, completeness `ok`. Engine 0.1.0. Grid: `raters/hdfc-ergo/feb-2025/Pvt Car New Grid Eff 1st Feb'25 (HDFC ergo) 1.pdf`.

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

- `ncb_percent` (conflict): conflicting values: 35, 25
- missing: `fuel`
- missing: `variant`
- missing: `brand_new`
- missing: `cpa_opted`
- missing: `mfg_month`
- missing: `rto_state`
- missing: `od_term_years`

## Warnings

- HDFC zone: registration state taken from the statutory registration-code table (external reference); the policy does not print the state

## Extracted policy facts (with evidence)

| Fact | Value | Source | Evidence |
|---|---|---|---|
| cc | 1493 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Cubic Capacity /Watts 1493” |
| make | MAHINDRA | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Make MAHINDRA” |
| model | BOLERO NEO-N10 (R) | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Model BOLERO NEO-N10 (R)” |
| addons | Zero Depreciation, Engine and Gear box Protection, Cost of Consumables, Return to Invoice, Emergency Assistance Wider, Loss of Personal Belonging, Enhanced Roadside Assistance Cover | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Add on Coverages Zero Depreciation” |
| insurer | HDFC ERGO General Insurance Company Limited | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “HDFC ERGO General Insurance Company Limited” |
| mfg_year | 2023 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Year of Manufacture 2023” |
| rto_code | HR26 | derived | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Registration No HR-26” |
| issue_date | 2026-03-26 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Issuance Date 26/03/2026” |
| od_premium | 8053 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Net Own Damage Premium (a) 8053” |
| tp_premium | 3816 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Net Liability Premium (b) 3816” |
| ncb_percent | 35 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Less: No Claim Bonus (35%)” |
| ncb_percent | 25 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “NCB 25%” |
| net_premium | 11869 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Total Package Premium (a+b) 11869” |
| policy_type | comprehensive | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “PRIVATE CAR COMPREHENSIVE POLICY” |
| policy_start | 2026-03-29 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Period of Insurance From 29 Mar, 2026 00:01 hrs” |
| rto_location | GURGAON | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “RTO GURGAON” |
| gross_premium | 14005 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Total Premium 14005” |
| previous_insurer | TATA AIG GENERAL INSURANCE CO.LTD. | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Valid 29/03/2025 to 28/03/2026 of TATA AIG GENERAL INSURANCE CO.LTD.” |
| vehicle_category | private_car | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “PRIVATE CAR COMPREHENSIVE POLICY” |
| registration_number | HR-26 | extracted | pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Registration No HR-26” |

## Decision trace

1. **facts** - Received policy facts for pvt-car-comprehensive-hdfc-ergo.pdf  
   _cites: pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “HDFC ERGO General Insurance Company Limited”; pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Valid 29/03/2025 to 28/03/2026 of TATA AIG GENERAL INSURANCE CO.LTD.”; pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “PRIVATE CAR COMPREHENSIVE POLICY”; pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “PRIVATE CAR COMPREHENSIVE POLICY”_
2. **validation** - 1 fact issue(s) recorded
3. **routing** - Insurer 'HDFC ERGO General Insurance Company Limited' → HDFC ERGO General Insurance grid  
   _cites: pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “HDFC ERGO General Insurance Company Limited”; raters/hdfc-ergo/feb-2025/Pvt Car New Grid Eff 1st Feb'25 (HDFC ergo) 1.pdf ·_
4. **grid_validity** - Grid applicability: covered — policy dates fall within the explicitly stated grid period; the grid states no end date  
   _cites: raters/hdfc-ergo/feb-2025/Pvt Car New Grid Eff 1st Feb'25 (HDFC ergo) 1.pdf · page 1 row page header_
5. **enumeration** - Evaluating 48 scenario(s) over decisive dimensions  
   _cites: pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Valid 29/03/2025 to 28/03/2026 of TATA AIG GENERAL INSURANCE CO.LTD.”; pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “HDFC ERGO General Insurance Company Limited”; pvt-car-comprehensive-hdfc-ergo.pdf p.1 - “Registration No HR-26”; Statutory vehicle registration-mark state codes (CMVR / MoRTH) ·_
6. **ambiguity** - 5 distinct outcomes depending on interp_rate_base, interp_slab_basis
7. **result** - Status ambiguous: OD undetermined —, TP undetermined —
