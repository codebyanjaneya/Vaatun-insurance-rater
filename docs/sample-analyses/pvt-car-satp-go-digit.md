# pvt-car-satp-go-digit.pdf

Status **resolved** · insurer `go_digit` · confidence **medium**  
Extraction: claude `claude-opus-5-5`, prompt 2026-11-28.3, privacy `redact`, completeness `ok`. Engine 0.1.0. Grid: `raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx`.

## Commission rates

| Component | Applicability | Rate | Applied to | Note |
|---|---|---|---|---|
| OD | not_applicable | - | - | stand-alone TP policy has no OD component |
| TP | applicable | 29.5% | not stated in the workbook ('Max CD2' column) | 'Max CD2' is labelled as a maximum |

- TP rate cell: raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx · 4W SATP!E293

## Confidence

- some extracted facts have reduced confidence: insurer, policy_type, vehicle_category, addons, cpa_opted
- grid applicability not established: only a file-name period label is available; it is consistent with the policy dates but does not establish applicability
- 2 non-decisive fact issue(s) recorded

## Clarification questions

- none

## Unresolved grid interpretations

- none

## Missing, conflicting or rejected facts

- `mfg_year` (invalid): Year of Mfg. printed as 0001-01-01, which is invalid; omitted (registration year not substituted).
- `mfg_month` (invalid): Year of Mfg. printed as 0001-01-01, which is invalid; omitted.
- `cpa_opted` p.2: value not found on the cited page
- missing: `mfg_year`
- missing: `brand_new`
- missing: `mfg_month`
- missing: `od_premium`
- missing: `ncb_percent`
- missing: `od_term_years`

## Extracted policy facts (with evidence)

| Fact | Value | Source | Evidence |
|---|---|---|---|
| cc | 1086 | extracted | pvt-car-satp-go-digit.pdf p.1 - “Cubic Capacity 1086 CC” |
| fuel | petrol | extracted | pvt-car-satp-go-digit.pdf p.1 - “Fuel Type Petrol” |
| make | HYUNDAI | extracted | pvt-car-satp-go-digit.pdf p.1 - “Make HYUNDAI” |
| model | SANTRO NEW | extracted | pvt-car-satp-go-digit.pdf p.1 - “Model/Vehicle Variant (Sub-Type) SANTRO NEW/1.1MT CORPORATE” |
| addons |  | extracted | pvt-car-satp-go-digit.pdf p.2 - “Addon Premium 0.00” |
| insurer | Go Digit General Insurance Ltd. | extracted | pvt-car-satp-go-digit.pdf p.1 - “Go Digit General Insurance Ltd.” |
| variant | 1.1MT CORPORATE | extracted | pvt-car-satp-go-digit.pdf p.1 - “Model/Vehicle Variant (Sub-Type) SANTRO NEW/1.1MT CORPORATE” |
| rto_code | UP78 | derived | pvt-car-satp-go-digit.pdf p.1 - “Vehicle Registration No. UP78” |
| cpa_opted | False | extracted | pvt-car-satp-go-digit.pdf p.2 - “PA cover for Owner-Driver --” |
| rto_state | UTTAR PRADESH | extracted | pvt-car-satp-go-digit.pdf p.1 - “RTO Location Kanpur Nagar,UTTAR PRADESH” |
| issue_date | 2026-03-24 | extracted | pvt-car-satp-go-digit.pdf p.1 - “Policy Issue Date 24-Mar-2026” |
| tp_premium | 3466.0 | extracted | pvt-car-satp-go-digit.pdf p.2 - “Net Premium 3466.00” |
| net_premium | 3466.0 | extracted | pvt-car-satp-go-digit.pdf p.2 - “Net Premium 3466.00” |
| policy_type | satp | extracted | pvt-car-satp-go-digit.pdf p.1 - “Digit Private Car Liability Only Policy” |
| policy_start | 2026-03-25 | extracted | pvt-car-satp-go-digit.pdf p.1 - “From 25-Mar-2026 00:00:01” |
| rto_location | Kanpur Nagar | extracted | pvt-car-satp-go-digit.pdf p.1 - “RTO Location Kanpur Nagar,UTTAR PRADESH” |
| gross_premium | 4089.88 | extracted | pvt-car-satp-go-digit.pdf p.2 - “Final Premium 4089.88” |
| previous_insurer | Go Digit General Insurance Limited | extracted | pvt-car-satp-go-digit.pdf p.2 - “Previous Insurer Go Digit General Insurance Limited” |
| vehicle_category | private_car | extracted | pvt-car-satp-go-digit.pdf p.1 - “Digit Private Car Liability Only Policy” |
| registration_number | UP-78 | extracted | pvt-car-satp-go-digit.pdf p.1 - “Vehicle Registration No. UP78” |

## Decision trace

1. **facts** - Received policy facts for pvt-car-satp-go-digit.pdf  
   _cites: pvt-car-satp-go-digit.pdf p.1 - “Go Digit General Insurance Ltd.”; pvt-car-satp-go-digit.pdf p.2 - “Previous Insurer Go Digit General Insurance Limited”; pvt-car-satp-go-digit.pdf p.1 - “Digit Private Car Liability Only Policy”; pvt-car-satp-go-digit.pdf p.1 - “Digit Private Car Liability Only Policy”_
2. **validation** - 2 fact issue(s) recorded
3. **routing** - Insurer 'Go Digit General Insurance Ltd.' → Go Digit General Insurance grid  
   _cites: pvt-car-satp-go-digit.pdf p.1 - “Go Digit General Insurance Ltd.”; raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx ·_
4. **grid_validity** - Grid applicability: label_consistent — only a file-name period label is available; it is consistent with the policy dates but does not establish applicability  
   _cites: raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx ·_
5. **enumeration** - Evaluating 1 scenario(s) over decisive dimensions  
   _cites: pvt-car-satp-go-digit.pdf p.2 - “Previous Insurer Go Digit General Insurance Limited”; pvt-car-satp-go-digit.pdf p.1 - “Go Digit General Insurance Ltd.”_
6. **mapping** - RTO UP78 → 4WTP cluster 'UP_Bad'  
   _cites: raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx · 4W  RTO!B1609:F1609_
7. **mapping** - Cluster 'UP_Bad' matches 4W SATP cluster label(s) UP_Bad (case/space-insensitive; '/' labels list several clusters)  
   _cites: raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx · 4W SATP!B289:F289_
8. **lookup** - Segment for petrol 1086 cc: Petrol>1000  
   _cites: raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx · 4W SATP!B293:F293_
9. **lookup** - 4W SATP rate (Max CD2) = 29.5%  
   _cites: raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx · 4W SATP!E293_
10. **result** - Status resolved: OD not_applicable —, TP applicable 29.5%  
   _cites: raters/godigit/march-2026/Large Insurance Brokers Mar'26 - Shared.xlsx · 4W SATP!E293_
