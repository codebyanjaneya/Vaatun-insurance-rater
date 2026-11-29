# pvt-car-comprehensive-reliance.pdf

Status **ambiguous** · insurer `reliance` · confidence **low**  
Extraction: claude `claude-opus-5-5`, prompt 2026-11-28.3, privacy `redact`, completeness `ok`. Engine 0.1.0. Grid: `raters/reliance-indusind/feb-2026/Reliance Broking Premier  FEB 26 Grid.xlsx`.

## Commission rates

| Component | Applicability | Rate | Applied to | Note |
|---|---|---|---|---|
| OD | undetermined | - | - | see candidates |
| TP | undetermined | - | - | see candidates |


## Confidence

- outcome depends on: fuel (unknown), interp_H3 (interpretation)
- fuel 'cng' is not named in the column headers 'Petrol/Bifuel/Comp' / 'Diesel/EV/Comp'
- fuel 'hybrid' is not named in the column headers 'Petrol/Bifuel/Comp' / 'Diesel/EV/Comp'
- fuel 'lpg' is not named in the column headers 'Petrol/Bifuel/Comp' / 'Diesel/EV/Comp'
- grid applicability label_conflict: only a period label inside the grid content (not an effective-date statement) is available; it is inconsistent with the policy dates. Also: file-name period label only does not cover the policy dates (FEB 26 (file name; FEB'26 - Grid!A1 "PO Grid for FEB '26 FY 25-26" is the CV grid))

## Candidate outcomes (none is the answer)

1. when fuel=petrol, interp_H3=percentage_points: OD applicable 17.5000, TP not_payable 0.0000 (rate)
2. when fuel=petrol, interp_H3=relative: OD applicable 21.3750, TP not_payable 0.0000 (rate)
3. when fuel=diesel, interp_H3=percentage_points | fuel=electric, interp_H3=percentage_points: OD applicable 5.0000, TP not_payable 0.0000 (rate)
4. when fuel=diesel, interp_H3=relative | fuel=electric, interp_H3=relative: OD applicable 9.5000, TP not_payable 0.0000 (rate)
5. when fuel=cng, interp_H3=percentage_points | fuel=cng, interp_H3=relative: OD undetermined , TP undetermined  (undeterminable)
6. when fuel=hybrid, interp_H3=percentage_points | fuel=hybrid, interp_H3=relative: OD undetermined , TP undetermined  (undeterminable)
7. when fuel=lpg, interp_H3=percentage_points | fuel=lpg, interp_H3=relative: OD undetermined , TP undetermined  (undeterminable)

## Clarification questions

- What is the vehicle's fuel type (petrol, diesel, CNG, LPG, electric or hybrid)?

## Unresolved grid interpretations

- interp_H3: percentage_points, relative — raters/reliance-indusind/feb-2026/Reliance Broking Premier  FEB 26 Grid.xlsx · PRIVATE CAR COMP, SAOD & STP!H3

## Missing, conflicting or rejected facts

- `brand_new` (missing): The New / Second Hand checkboxes at item 36 are both unticked.
- `fuel` (missing): No fuel type is printed; the CNG/LPG/Bi Fuel checkboxes on page 11 are all unchecked
- `issue_date` (missing): The only dates printed are proposal/declaration dates (12 Dec 2025 06:00), not a policy issue date.
- `addons` (conflict): conflicting values: ['Nil Depreciation', 'Consumable Expenses', 'Engine Protector', 'Loss of Personal Belongings', 'Key Protect cover', 'Emergency Medical Assistance', 'Assistance cover- 24/7 RSA'], ['Nil Depreciation Cover', 'Key protect cover']
- `policy_type` p.12: value rejected: quote not found in local OCR text of the page
- `addons` p.11: value rejected: 'Consumable Expenses' is not an add-on cover list
- `addons` p.11: value rejected: 'Engine Protector' is not an add-on cover list
- missing: `fuel`
- missing: `brand_new`
- missing: `issue_date`
- missing: `od_term_years`

## Extracted policy facts (with evidence)

| Fact | Value | Source | Evidence |
|---|---|---|---|
| cc | 999 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “CC / HP 999” |
| cc | 999 | extracted | pvt-car-comprehensive-reliance.pdf p.5 - “CC / HP / Wat 999” |
| make | RENAULT | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Make / Model & Variant RENAULT KWID 1.0 RXT O”; pvt-car-comprehensive-reliance.pdf p.10 - “Make of Vehicle RENAULT” |
| model | KWID | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Make / Model & Variant RENAULT KWID 1.0 RXT O” |
| addons | Nil Depreciation, Consumable Expenses, Engine Protector, Loss of Personal Belongings, Key Protect cover, Emergency Medical Assistance, Assistance cover- 24/7 RSA | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Add on Cover/s Opted Nil Depreciation Consumable Expenses Engine Protector” |
| addons | Nil Depreciation Cover, Key protect cover | extracted | pvt-car-comprehensive-reliance.pdf p.11 - “Nil Depreciation Cover Yes”; pvt-car-comprehensive-reliance.pdf p.11 - “Key protect cover Yes” |
| insurer | Reliance General Insurance Company Limited | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Reliance General Insurance Company Limited. IRDAI Registration No. 103”; pvt-car-comprehensive-reliance.pdf p.7 - “Reliance General Insurance Company Limited. IRDAI Registration No. 103”; pvt-car-comprehensive-reliance.pdf p.12 - “Reliance General Insurance Company Limited. IRDAI Registration No. 103” |
| variant | 1.0 RXT O | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Make / Model & Variant RENAULT KWID 1.0 RXT O” |
| mfg_year | 2020 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Mfg. Month & Year OCT-2020” |
| mfg_year | 2020 | extracted | pvt-car-comprehensive-reliance.pdf p.5 - “Mfg. Month & Year OCT-2020” |
| rto_code | UP16 | derived | pvt-car-comprehensive-reliance.pdf p.2 - “Registration No. UP16” |
| cpa_opted | True | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Compulsory PA cover to Owner Driver 375.00” |
| mfg_month | 10 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Mfg. Month & Year OCT-2020” |
| mfg_month | 10 | extracted | pvt-car-comprehensive-reliance.pdf p.5 - “Mfg. Month & Year OCT-2020” |
| rto_state | UTTAR PRADESH | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “RTO Location UTTAR PRADESH - Noida” |
| od_premium | 4714.0 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “TOTAL OWN DAMAGE PREMIUM 4,714.00” |
| tp_premium | 2519.0 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “TOTAL LIABILITY PREMIUM 2,519.00” |
| ncb_percent | 25 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Deduct 25 % for NCB -350.01” |
| net_premium | 7233.0 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “TOTAL PACKAGE PREMIUM (Sec I + II + III) 7,233.00” |
| policy_type | comprehensive | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Reliance Private Car Package Policy- Schedule” |
| policy_type | comprehensive | extracted | pvt-car-comprehensive-reliance.pdf p.9 - “Type of Cover Package Policy” |
| policy_start | 2025-12-23 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “From 00:00 Hrs on 23-Dec-2025 to Midnight of 22-Dec-2026” |
| policy_start | 2025-12-23 | extracted | pvt-car-comprehensive-reliance.pdf p.9 - “Period of Insurance : From 00:00 Hrs on 23-Dec-2025” |
| rto_location | Noida | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “RTO Location UTTAR PRADESH - Noida” |
| gross_premium | 8535.0 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “TOTAL PREMIUM PAYABLE (₹) 8,535.00” |
| previous_insurer | Reliance General Insurance Company Ltd. | extracted | pvt-car-comprehensive-reliance.pdf p.13 - “Full Name of previous insurer Reliance General Insurance Company Ltd.” |
| vehicle_category | private_car | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Reliance Private Car Package Policy- Schedule” |
| vehicle_category | private_car | extracted | pvt-car-comprehensive-reliance.pdf p.9 - “Reliance Private Car Package Policy - Proposal Form” |
| vehicle_category | private_car | extracted | pvt-car-comprehensive-reliance.pdf p.12 - “Private Car Liability Only Policy” |
| registration_number | UP-16 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Registration No. UP16” |

## Decision trace

1. **facts** - Received policy facts for pvt-car-comprehensive-reliance.pdf  
   _cites: pvt-car-comprehensive-reliance.pdf p.2 - “Reliance General Insurance Company Limited. IRDAI Registration No. 103”; pvt-car-comprehensive-reliance.pdf p.7 - “Reliance General Insurance Company Limited. IRDAI Registration No. 103”; pvt-car-comprehensive-reliance.pdf p.12 - “Reliance General Insurance Company Limited. IRDAI Registration No. 103”; pvt-car-comprehensive-reliance.pdf p.13 - “Full Name of previous insurer Reliance General Insurance Company Ltd.”_
2. **validation** - 4 fact issue(s) recorded
3. **routing** - Insurer 'Reliance General Insurance Company Limited' → Reliance General Insurance grid  
   _cites: pvt-car-comprehensive-reliance.pdf p.2 - “Reliance General Insurance Company Limited. IRDAI Registration No. 103”; pvt-car-comprehensive-reliance.pdf p.7 - “Reliance General Insurance Company Limited. IRDAI Registration No. 103”; pvt-car-comprehensive-reliance.pdf p.12 - “Reliance General Insurance Company Limited. IRDAI Registration No. 103”; raters/reliance-indusind/feb-2026/Reliance Broking Premier  FEB 26 Grid.xlsx ·_
4. **grid_validity** - Grid applicability: label_conflict — only a period label inside the grid content (not an effective-date statement) is available; it is inconsistent with the policy dates. Also: file-name period label only does not cover the policy dates (FEB 26 (file name; FEB'26 - Grid!A1 "PO Grid for FEB '26 FY 25-26" is the CV grid))  
   _cites: raters/reliance-indusind/feb-2026/Reliance Broking Premier  FEB 26 Grid.xlsx · PRIVATE CAR COMP, SAOD & STP!A1; raters/reliance-indusind/feb-2026/Reliance Broking Premier  FEB 26 Grid.xlsx ·_
5. **enumeration** - Evaluating 192 scenario(s) over decisive dimensions  
   _cites: pvt-car-comprehensive-reliance.pdf p.2 - “Add on Cover/s Opted Nil Depreciation Consumable Expenses Engine Protector”; pvt-car-comprehensive-reliance.pdf p.11 - “Nil Depreciation Cover Yes”; pvt-car-comprehensive-reliance.pdf p.11 - “Key protect cover Yes”; pvt-car-comprehensive-reliance.pdf p.13 - “Full Name of previous insurer Reliance General Insurance Company Ltd.”_
6. **ambiguity** - 7 distinct outcomes depending on fuel, interp_H3
7. **result** - Status ambiguous: OD undetermined —, TP undetermined —
