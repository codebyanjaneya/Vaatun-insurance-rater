# pvt-car-satp-tata-aig.pdf

Status **resolved** · insurer `tata_aig` · confidence **medium**  
Extraction: groq `qwen/qwen3.8-27b`, prompt 2026-11-28.3, privacy `redact`, completeness `ok`. Engine 0.1.0. Grid: `raters/tata-aig/march-2026/Tata AIG Standard Grid_Communication_Mar'26_F_v2_0212.xlsx`.

## Commission rates

| Component | Applicability | Rate | Applied to | Note |
|---|---|---|---|---|
| OD | not_applicable | - | - | stand-alone TP policy has no OD component |
| TP | applicable | 38% | Net Premium (Pvtcar!F2) | - |

- TP rate cell: raters/tata-aig/march-2026/Tata AIG Standard Grid_Communication_Mar'26_F_v2_0212.xlsx · Pvtcar!V511
- TP rate cell: raters/tata-aig/march-2026/Tata AIG Standard Grid_Communication_Mar'26_F_v2_0212.xlsx · Pvtcar!F2

## Confidence

- resolved by rate invariance over ['has_addons', 'has_ncb', 'tata_type']
- some extracted facts have reduced confidence: ['insurer', 'policy_type', 'vehicle_category']
- 5 non-decisive fact issue(s) recorded

## Clarification questions

- none

## Unresolved grid interpretations

- none

## Missing, conflicting or rejected facts

- `mfg_month` (missing): Not printed
- `ncb_percent` (missing): NCB in Previous Policy is NA
- `od_premium` (missing): Not printed
- `issue_date` (missing): Date of Issue not printed on this page
- `addons` (missing): Not printed
- `make` p.11: value rejected: label 'Vehicle Details' does not describe 'make'
- `model` p.11: value rejected: label 'Vehicle Details' does not describe 'model'
- `variant` p.11: value rejected: label 'Vehicle Details' does not describe 'variant'
- missing: `brand_new`
- missing: `mfg_month`
- missing: `rto_code`
- missing: `ncb_percent`
- missing: `od_premium`
- missing: `issue_date`
- missing: `od_term_years`
- missing: `addons`

## Extracted policy facts (with evidence)

| Fact | Value | Source | Evidence |
|---|---|---|---|
| insurer | TATA AIG GENERAL INSURANCE COMPANY LIMITED | extracted | pvt-car-satp-tata-aig.pdf p.1 - “TATA AIG GENERAL INSURANCE COMPANY LIMITED” |
| insurer | TATA AIG GENERAL INSURANCE COMPANY LIMITED | extracted | pvt-car-satp-tata-aig.pdf p.4 - “TATA AIG GENERAL INSURANCE COMPANY LIMITED” |
| insurer | TATA AIG GENERAL INSURANCE COMPANY LIMITED | extracted | pvt-car-satp-tata-aig.pdf p.5 - “TATA AIG GENERAL INSURANCE COMPANY LIMITED” |
| insurer | TATA AIG GENERAL INSURANCE COMPANY LIMITED | extracted | pvt-car-satp-tata-aig.pdf p.9 - “TATA AIG GENERAL INSURANCE COMPANY LIMITED” |
| insurer | TATA AIG General Insurance Company Limited | extracted | pvt-car-satp-tata-aig.pdf p.10 - “TATA AIG GENERAL INSURANCE COMPANY LIMITED” |
| insurer | TATA AIG GENERAL INSURANCE CO.LTD. | extracted | pvt-car-satp-tata-aig.pdf p.11 - “Name of the Insurer: TATA AIG GENERAL INSURANCE CO.LTD.” |
| previous_insurer | TATA AIG GENERAL INSURANCE CO.LTD. | extracted | pvt-car-satp-tata-aig.pdf p.11 - “Name of the Insurer: TATA AIG GENERAL INSURANCE CO.LTD.” |
| policy_type | satp | extracted | pvt-car-satp-tata-aig.pdf p.1 - “Auto Secure - Liability Only Policy” |
| policy_type | satp | extracted | pvt-car-satp-tata-aig.pdf p.4 - “Auto Secure - Liability Only Policy” |
| policy_type | satp | extracted | pvt-car-satp-tata-aig.pdf p.5 - “Auto Secure - Liability Only Policy” |
| policy_type | satp | extracted | pvt-car-satp-tata-aig.pdf p.9 - “Auto Secure - Liability Only Policy” |
| policy_type | satp | extracted | pvt-car-satp-tata-aig.pdf p.10 - “Auto Secure - Liability Only Policy” |
| policy_type | satp | extracted | pvt-car-satp-tata-aig.pdf p.11 - “Auto Secure - Liability Only Policy” |
| vehicle_category | private_car | extracted | pvt-car-satp-tata-aig.pdf p.4 - “Body Type HATCH BACK” |
| vehicle_category | private_car | extracted | pvt-car-satp-tata-aig.pdf p.11 - “Vehicle Type: HATCH BACK” |
| make | MARUTI | extracted | pvt-car-satp-tata-aig.pdf p.4 - “Make / Model / Variant MARUTI / ZEN ESTILO / LXI CNG” |
| model | ZEN ESTILO | extracted | pvt-car-satp-tata-aig.pdf p.4 - “Make / Model / Variant MARUTI / ZEN ESTILO / LXI CNG” |
| variant | LXI CNG | extracted | pvt-car-satp-tata-aig.pdf p.4 - “Make / Model / Variant MARUTI / ZEN ESTILO / LXI CNG” |
| fuel | cng | extracted | pvt-car-satp-tata-aig.pdf p.4 - “Fuel Type CNG” |
| fuel | cng | extracted | pvt-car-satp-tata-aig.pdf p.11 - “Fuel Type: CNG” |
| cc | 998 | extracted | pvt-car-satp-tata-aig.pdf p.4 - “CC/KW 998” |
| mfg_year | 2011 | extracted | pvt-car-satp-tata-aig.pdf p.4 - “Mfg. Year 2011” |
| registration_number | DL-9C | extracted | pvt-car-satp-tata-aig.pdf p.4 - “Registration No. DL 9C” |
| rto_location | DELHI | extracted | pvt-car-satp-tata-aig.pdf p.4 - “RTO Location DELHI” |
| rto_state | DELHI | extracted | pvt-car-satp-tata-aig.pdf p.4 - “RTO Location DELHI” |
| tp_premium | 2154 | extracted | pvt-car-satp-tata-aig.pdf p.5 - “Total Liability Premium (A) ₹ 2154” |
| net_premium | 2154 | extracted | pvt-car-satp-tata-aig.pdf p.5 - “Net Premium (B) ₹ 2154” |
| gross_premium | 2542 | extracted | pvt-car-satp-tata-aig.pdf p.1 - “Premium Amount (Including GST) ₹ 2542” |
| gross_premium | 2542 | extracted | pvt-car-satp-tata-aig.pdf p.5 - “Total Policy Premium ₹ 2542” |
| gross_premium | 2542 | extracted | pvt-car-satp-tata-aig.pdf p.10 - “Total Premium (₹) (Including GST) 2542” |
| policy_start | 2026-04-01 | extracted | pvt-car-satp-tata-aig.pdf p.1 - “Valid From 01/04/2026 (00:00 Hrs)” |
| policy_start | 2026-04-01 | extracted | pvt-car-satp-tata-aig.pdf p.11 - “TP Cover Period: 01/04/2026 (00:00 Hrs) to 31/03/2027 (Midnight)” |
| cpa_opted | False | extracted | pvt-car-satp-tata-aig.pdf p.1 - “Compulsory PA Cover for Owner-Driver NA” |

## Decision trace

1. **facts** - Received policy facts for pvt-car-satp-tata-aig.pdf  
   _cites: pvt-car-satp-tata-aig.pdf p.1 - “TATA AIG GENERAL INSURANCE COMPANY LIMITED”; pvt-car-satp-tata-aig.pdf p.4 - “TATA AIG GENERAL INSURANCE COMPANY LIMITED”; pvt-car-satp-tata-aig.pdf p.5 - “TATA AIG GENERAL INSURANCE COMPANY LIMITED”; pvt-car-satp-tata-aig.pdf p.9 - “TATA AIG GENERAL INSURANCE COMPANY LIMITED”_
2. **validation** - 5 fact issue(s) recorded
3. **routing** - Insurer 'TATA AIG GENERAL INSURANCE COMPANY LIMITED' → Tata AIG General Insurance grid  
   _cites: pvt-car-satp-tata-aig.pdf p.1 - “TATA AIG GENERAL INSURANCE COMPANY LIMITED”; pvt-car-satp-tata-aig.pdf p.4 - “TATA AIG GENERAL INSURANCE COMPANY LIMITED”; pvt-car-satp-tata-aig.pdf p.5 - “TATA AIG GENERAL INSURANCE COMPANY LIMITED”; pvt-car-satp-tata-aig.pdf p.9 - “TATA AIG GENERAL INSURANCE COMPANY LIMITED”_
4. **grid_validity** - Grid applicability: covered — policy dates fall within the explicitly stated grid period; the grid states no end date. Also: file-name period label only does not cover the policy dates (Mar'26 (communication label))  
   _cites: raters/tata-aig/march-2026/Tata AIG Standard Grid_Communication_Mar'26_F_v2_0212.xlsx · Pvtcar!F1; raters/tata-aig/march-2026/Tata AIG Standard Grid_Communication_Mar'26_F_v2_0212.xlsx ·_
5. **enumeration** - Evaluating 28 scenario(s) over decisive dimensions  
   _cites: pvt-car-satp-tata-aig.pdf p.11 - “Name of the Insurer: TATA AIG GENERAL INSURANCE CO.LTD.”; pvt-car-satp-tata-aig.pdf p.1 - “TATA AIG GENERAL INSURANCE COMPANY LIMITED”; pvt-car-satp-tata-aig.pdf p.4 - “TATA AIG GENERAL INSURANCE COMPANY LIMITED”; pvt-car-satp-tata-aig.pdf p.5 - “TATA AIG GENERAL INSURANCE COMPANY LIMITED”_
6. **mapping** - RTO location → cluster column 'DELHI' (V5)  
   _cites: raters/tata-aig/march-2026/Tata AIG Standard Grid_Communication_Mar'26_F_v2_0212.xlsx · Pvtcar!V5_
7. **lookup** - Pvtcar row [511] {'type': 'Compact', 'business': 'Renewal', 'fuel': 'CNG', 'section': 'SATP'} NCB=All AddOn=All × 'DELHI' = 38%  
   _cites: raters/tata-aig/march-2026/Tata AIG Standard Grid_Communication_Mar'26_F_v2_0212.xlsx · Pvtcar!V511_
8. **invariance** - All 28 scenarios over ['has_addons', 'has_ncb', 'tata_type'] give the same outcome; the unknown values cannot change the result  
   _cites: raters/tata-aig/march-2026/Tata AIG Standard Grid_Communication_Mar'26_F_v2_0212.xlsx · Pvtcar!V5; raters/tata-aig/march-2026/Tata AIG Standard Grid_Communication_Mar'26_F_v2_0212.xlsx · Pvtcar!V511; raters/tata-aig/march-2026/Tata AIG Standard Grid_Communication_Mar'26_F_v2_0212.xlsx · Pvtcar!V531; raters/tata-aig/march-2026/Tata AIG Standard Grid_Communication_Mar'26_F_v2_0212.xlsx · Pvtcar!V515_
9. **result** - Status resolved: OD not_applicable —, TP applicable 38%  
   _cites: raters/tata-aig/march-2026/Tata AIG Standard Grid_Communication_Mar'26_F_v2_0212.xlsx · Pvtcar!V511; raters/tata-aig/march-2026/Tata AIG Standard Grid_Communication_Mar'26_F_v2_0212.xlsx · Pvtcar!F2_
