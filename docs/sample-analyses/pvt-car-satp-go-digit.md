# pvt-car-satp-go-digit.pdf

Status **resolved** · insurer `go_digit` · confidence **medium**  
Extraction: groq `qwen/qwen3.8-27b`, prompt 2026-11-28.3, privacy `redact`, completeness `ok`. Engine 0.1.0. Grid: `raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx`.

## Commission rates

| Component | Applicability | Rate | Applied to | Note |
|---|---|---|---|---|
| OD | not_applicable | - | - | stand-alone TP policy has no OD component |
| TP | applicable | 29.5% | not stated in the workbook ('Max CD2' column) | 'Max CD2' is labelled as a maximum |

- TP rate cell: raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx · 4W SATP!E293

## Confidence

- some extracted facts have reduced confidence: ['insurer', 'policy_type', 'vehicle_category', 'addons']
- grid applicability not established: only a file-name period label only is available; it is consistent with the policy dates but does not establish applicability
- 3 non-decisive fact issue(s) recorded

## Clarification questions

- none

## Unresolved grid interpretations

- none

## Missing, conflicting or rejected facts

- `mfg_year` (invalid): Printed manufacture date is 0001-01-01, which is invalid, so omitted.
- `mfg_month` (invalid): Printed manufacture date is 0001-01-01, which is invalid, so omitted.
- `cpa_opted` (missing): page 2: not owner-driver CPA
- `cpa_opted` p.2: value rejected: 'PA cover for 5 passengers' does not describe compulsory personal accident cover for the owner-driver
- missing: `brand_new`
- missing: `mfg_year`
- missing: `mfg_month`
- missing: `rto_code`
- missing: `ncb_percent`
- missing: `od_premium`
- missing: `od_term_years`
- missing: `cpa_opted`

## Extracted policy facts (with evidence)

| Fact | Value | Source | Evidence |
|---|---|---|---|
| insurer | Go Digit General Insurance Ltd. | extracted | pvt-car-satp-go-digit.pdf p.1 - “Go Digit General Insurance Ltd.” |
| insurer | Go Digit General Insurance Ltd. | extracted | pvt-car-satp-go-digit.pdf p.2 - “Go Digit General Insurance Ltd.” |
| previous_insurer | Go Digit General Insurance Limited | extracted | pvt-car-satp-go-digit.pdf p.2 - “Previous Insurer Go Digit General Insurance Limited” |
| policy_type | satp | extracted | pvt-car-satp-go-digit.pdf p.1 - “Digit Private Car Liability Only Policy” |
| policy_type | satp | extracted | pvt-car-satp-go-digit.pdf p.2 - “Digit Private Car Liability Only Policy” |
| vehicle_category | private_car | extracted | pvt-car-satp-go-digit.pdf p.1 - “Digit Private Car Liability Only Policy” |
| vehicle_category | private_car | extracted | pvt-car-satp-go-digit.pdf p.2 - “Digit Private Car Liability Only Policy” |
| make | HYUNDAI | extracted | pvt-car-satp-go-digit.pdf p.1 - “Make HYUNDAI” |
| model | SANTRO NEW/1.1MT CORPORATE | extracted | pvt-car-satp-go-digit.pdf p.1 - “Model/Vehicle Variant (Sub-Type) SANTRO NEW/1.1MT CORPORATE” |
| variant | SANTRO NEW/1.1MT CORPORATE | extracted | pvt-car-satp-go-digit.pdf p.1 - “Model/Vehicle Variant (Sub-Type) SANTRO NEW/1.1MT CORPORATE” |
| fuel | petrol | extracted | pvt-car-satp-go-digit.pdf p.1 - “Fuel Type Petrol” |
| cc | 1086 | extracted | pvt-car-satp-go-digit.pdf p.1 - “Cubic Capacity 1086 CC” |
| registration_number | UP78 | extracted | pvt-car-satp-go-digit.pdf p.1 - “Vehicle Registration No. UP78” |
| rto_location | Kanpur Nagar,UTTAR PRADESH | extracted | pvt-car-satp-go-digit.pdf p.1 - “RTO Location Kanpur Nagar,UTTAR PRADESH” |
| rto_state | UTTAR PRADESH | extracted | pvt-car-satp-go-digit.pdf p.1 - “RTO Location Kanpur Nagar,UTTAR PRADESH” |
| tp_premium | 3466.0 | extracted | pvt-car-satp-go-digit.pdf p.2 - “Net Premium (₹) 3466.00” |
| net_premium | 3466.0 | extracted | pvt-car-satp-go-digit.pdf p.2 - “Net Premium (₹) 3466.00” |
| gross_premium | 4089.88 | extracted | pvt-car-satp-go-digit.pdf p.2 - “Final Premium (₹) 4089.88” |
| policy_start | 2026-03-25 | extracted | pvt-car-satp-go-digit.pdf p.1 - “From 25-Mar-2026 00:01” |
| issue_date | 2026-03-24 | extracted | pvt-car-satp-go-digit.pdf p.1 - “Policy Issue Date 24-Mar-2026” |
| addons |  | extracted | pvt-car-satp-go-digit.pdf p.2 - “Addon Premium (₹) 0.00” |

## Decision trace

1. **facts** - Received policy facts for pvt-car-satp-go-digit.pdf  
   _cites: pvt-car-satp-go-digit.pdf p.1 - “Go Digit General Insurance Ltd.”; pvt-car-satp-go-digit.pdf p.2 - “Go Digit General Insurance Ltd.”; pvt-car-satp-go-digit.pdf p.2 - “Previous Insurer Go Digit General Insurance Limited”; pvt-car-satp-go-digit.pdf p.1 - “Digit Private Car Liability Only Policy”_
2. **validation** - 3 fact issue(s) recorded
3. **routing** - Insurer 'Go Digit General Insurance Ltd.' → Go Digit General Insurance grid  
   _cites: pvt-car-satp-go-digit.pdf p.1 - “Go Digit General Insurance Ltd.”; pvt-car-satp-go-digit.pdf p.2 - “Go Digit General Insurance Ltd.”; raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx ·_
4. **grid_validity** - Grid applicability: label_consistent — only a file-name period label only is available; it is consistent with the policy dates but does not establish applicability  
   _cites: raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx ·_
5. **enumeration** - Evaluating 1 scenario(s) over decisive dimensions  
   _cites: pvt-car-satp-go-digit.pdf p.2 - “Previous Insurer Go Digit General Insurance Limited”; pvt-car-satp-go-digit.pdf p.1 - “Go Digit General Insurance Ltd.”; pvt-car-satp-go-digit.pdf p.2 - “Go Digit General Insurance Ltd.”_
6. **mapping** - RTO UP78 → 4WTP cluster 'UP_Bad'  
   _cites: raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx · 4W  RTO!B1609:F1609_
7. **mapping** - Cluster 'UP_Bad' matches 4W SATP cluster label(s) ['UP_Bad'] (case/space-insensitive; '/' labels list several clusters)  
   _cites: raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx · 4W SATP!B289:F289_
8. **lookup** - Segment for petrol 1086 cc: ['Petrol>1000']  
   _cites: raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx · 4W SATP!B293:F293_
9. **lookup** - 4W SATP rate (Max CD2) = 29.5%  
   _cites: raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx · 4W SATP!E293_
10. **result** - Status resolved: OD not_applicable —, TP applicable 29.5%  
   _cites: raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx · 4W SATP!E293_
