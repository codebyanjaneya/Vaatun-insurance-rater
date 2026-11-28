# pvt-car-comprehensive-reliance.pdf

Status **ambiguous** · insurer `reliance` · confidence **low**  
Extraction: groq `qwen/qwen3.8-27b`, prompt 2026-11-28.3, privacy `redact`, completeness `ok`. Engine 0.1.0. Grid: `raters/reliance-indusind/feb-2026/Reliance Broking Premier  FEB 26 Grid.xlsx`.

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

- `fuel` (missing): No fuel type field printed on page 2.
- `rto_state` (conflict): conflicting values: ['UTTAR PRADESH', 'Uttar Pradesh']
- `od_term_years` (missing): Field not printed on page 2
- `policy_type` p.10: value rejected: quote not found in local OCR text of the page
- `vehicle_category` p.10: value rejected: quote not found in local OCR text of the page
- `ncb_percent` p.3: value rejected: value is printed next to a different field's label ('The Preceding Year')
- `ncb_percent` p.3: value rejected: value is printed next to a different field's label ('Preceding Two Consecutive Years')
- `ncb_percent` p.3: value rejected: value is printed next to a different field's label ('Preceding Three Consecutive Years')
- `ncb_percent` p.3: value rejected: value is printed next to a different field's label ('Preceding Four Consecutive Years')
- `ncb_percent` p.3: value rejected: value is printed next to a different field's label ('Preceding Five ConsecutiveYears')
- `ncb_percent` p.13: value rejected: value is printed next to a different field's label ('NOCLAIM BONUSallowedunderpreviouspolicy ')
- `net_premium` p.2: value rejected: label 'TOTAL PREMIUM PAYABLE (₹)' does not describe 'net_premium'
- `policy_start` p.5: value rejected: value is printed in a previous-policy section, not for this policy
- `addons` p.3: value rejected: 'Special Conditions' is not an add-on cover list
- `addons` p.3: value rejected: 'Special Conditions' is not an add-on cover list
- `addons` p.3: value rejected: 'Special Conditions' is not an add-on cover list
- `cpa_opted` p.3: value rejected: 'IMPORTANT NOTICE' does not describe compulsory personal accident cover for the owner-driver
- `cpa_opted` p.9: value rejected: 'Type of Cover' does not describe compulsory personal accident cover for the owner-driver
- missing: `brand_new`
- missing: `fuel`
- missing: `rto_code`
- missing: `od_term_years`

## Extracted policy facts (with evidence)

| Fact | Value | Source | Evidence |
|---|---|---|---|
| insurer | Reliance General Insurance Company Limited | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Reliance General Insurance Company Limited.” |
| insurer | Reliance General Insurance Company Limited | extracted | pvt-car-comprehensive-reliance.pdf p.3 - “Reliance General Insurance Company Limited, 6th Floor, Oberoi Commerz” |
| insurer | Reliance General Insurance Company Limited | extracted | pvt-car-comprehensive-reliance.pdf p.5 - “Reliance General Insurance Company Limited.” |
| insurer | Reliance General Insurance Company Limited | extracted | pvt-car-comprehensive-reliance.pdf p.7 - “Registered & Corporate Office: Reliance General Insurance Company Limited, 6” |
| insurer | Reliance General Insurance Company Limited | extracted | pvt-car-comprehensive-reliance.pdf p.9 - “Reliance General Insurance Company Limited.” |
| insurer | Reliance General Insurance Company Limited | extracted | pvt-car-comprehensive-reliance.pdf p.10 - “Reliance General Insurance Company Limited. IRDAI Registration No. 103” |
| insurer | Reliance General Insurance Company Limited | extracted | pvt-car-comprehensive-reliance.pdf p.11 - “Reliance General Insurance Company Limited. IRDAI Registration No. 103” |
| insurer | Reliance General Insurance Company Limited | extracted | pvt-car-comprehensive-reliance.pdf p.12 - “Reliance General Insurance Company Limited.” |
| insurer | Reliance General Insurance Company Ltd. | extracted | pvt-car-comprehensive-reliance.pdf p.13 - “Full Name of previous insurer Reliance General Insurance Company Ltd.” |
| insurer | Reliance General Insurance Company Limited | extracted | pvt-car-comprehensive-reliance.pdf p.14 - “Reliance General Insurance Company Limited. IRDAI Registration No. 103” |
| previous_insurer | Reliance General Insurance Company Ltd. | extracted | pvt-car-comprehensive-reliance.pdf p.13 - “Full Name of previous insurer Reliance General Insurance Company Ltd.” |
| policy_type | comprehensive | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Reliance Private Car Package Policy- Schedule” |
| policy_type | comprehensive | extracted | pvt-car-comprehensive-reliance.pdf p.3 - “Deductible under Section-I : (i) Compulsory deductible ₹ 1000/- (ii) 5% Available Kilometer limit or Grace Limit, whichever is lower.” |
| policy_type | comprehensive | extracted | pvt-car-comprehensive-reliance.pdf p.5 - “Vehicle Own Damage + Third Party Coverage” |
| policy_type | comprehensive | extracted | pvt-car-comprehensive-reliance.pdf p.9 - “Type of Cover Package Policy” |
| vehicle_category | private_car | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Reliance Private Car Package Policy- Schedule” |
| vehicle_category | private_car | extracted | pvt-car-comprehensive-reliance.pdf p.3 - “https://www.reliancegeneral.co.in/downloads/reliance-pvt-car-assistance-cover-annexure.pdf” |
| vehicle_category | private_car | extracted | pvt-car-comprehensive-reliance.pdf p.5 - “Private Car Liability” |
| vehicle_category | private_car | extracted | pvt-car-comprehensive-reliance.pdf p.9 - “Type of Vehicle Four wheeler” |
| vehicle_category | private_car | extracted | pvt-car-comprehensive-reliance.pdf p.12 - “Private Car :” |
| make | RENAULT | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Make / Model & Variant RENAULT KWID 1.0 RXT O”; pvt-car-comprehensive-reliance.pdf p.5 - “Make / Model & Variant RENAULT KWID 1.0 RXT O”; pvt-car-comprehensive-reliance.pdf p.10 - “Make of Vehicle RENAULT” |
| model | KWID | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Make / Model & Variant RENAULT KWID 1.0 RXT O”; pvt-car-comprehensive-reliance.pdf p.5 - “Make / Model & Variant RENAULT KWID 1.0 RXT O” |
| variant | 1.0 RXT O | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Make / Model & Variant RENAULT KWID 1.0 RXT O”; pvt-car-comprehensive-reliance.pdf p.5 - “Make / Model & Variant RENAULT KWID 1.0 RXT O” |
| cc | 999 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “CC / HP 999” |
| cc | 999 | extracted | pvt-car-comprehensive-reliance.pdf p.5 - “CC / HP / Wat 999” |
| mfg_year | 2020 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Mfg. Month & Year OCT-2020” |
| mfg_year | 2020 | extracted | pvt-car-comprehensive-reliance.pdf p.5 - “Mfg. Month & Year OCT-2020” |
| mfg_month | 10 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Mfg. Month & Year OCT-2020” |
| mfg_month | 10 | extracted | pvt-car-comprehensive-reliance.pdf p.5 - “Mfg. Month & Year OCT-2020” |
| registration_number | UP-16 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Registration No. UP16” |
| registration_number | UP-16 | extracted | pvt-car-comprehensive-reliance.pdf p.5 - “Registration No. UP16” |
| rto_location | UTTAR PRADESH - Noida | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “RTO Location UTTAR PRADESH - Noida”; pvt-car-comprehensive-reliance.pdf p.5 - “RTO Location UTTAR PRADESH - Noida” |
| rto_state | UTTAR PRADESH | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “RTO Location UTTAR PRADESH - Noida” |
| rto_state | UTTAR PRADESH | extracted | pvt-car-comprehensive-reliance.pdf p.5 - “RTO Location UTTAR PRADESH - Noida” |
| rto_state | Uttar Pradesh | extracted | pvt-car-comprehensive-reliance.pdf p.9 - “State UTTAR PRADESH” |
| ncb_percent | 25 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Deduct 25 % for NCB -350.00” |
| od_premium | 4714.0 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “TOTAL OWN DAMAGE PREMIUM 4714.00” |
| tp_premium | 2519.0 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “TOTAL LIABILITY PREMIUM 2,519.00” |
| net_premium | 7233.00 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “TOTAL PACKAGE PREMIUM (Sec I +II + III) 7,233.00” |
| gross_premium | 8535.00 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “TOTAL PREMIUM PAYABLE (₹) 8,535.00” |
| policy_start | 2025-12-23 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “From 00:00 Hrs on 23-Dec-2025 to Midnight of 22-Dec-2026” |
| policy_start | 2025-12-23 | extracted | pvt-car-comprehensive-reliance.pdf p.9 - “Period of Insurance : From 00:00 Hrs on 23-Dec-2025 to Mid” |
| issue_date | 2025-12-12 | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “GSTIN 12 Dec 2025 06:00” |
| addons | Nil Depreciation, Consumable Expenses, Engine Protector, Loss of Personal Belongings, Key Protect cover, Emergency Medical Assistance, Assistance cover- 24/7 RSA | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Nil Depreciation”; pvt-car-comprehensive-reliance.pdf p.2 - “Consumable Expenses”; pvt-car-comprehensive-reliance.pdf p.2 - “Engine Protector” |
| cpa_opted | True | extracted | pvt-car-comprehensive-reliance.pdf p.2 - “Compulsory PA cover to Owner Driver 375.00” |
| cpa_opted | True | extracted | pvt-car-comprehensive-reliance.pdf p.12 - “Personal Accident Cover for Owner Driver. Please give details of nomination” |

## Decision trace

1. **facts** - Received policy facts for pvt-car-comprehensive-reliance.pdf  
   _cites: pvt-car-comprehensive-reliance.pdf p.2 - “Reliance General Insurance Company Limited.”; pvt-car-comprehensive-reliance.pdf p.3 - “Reliance General Insurance Company Limited, 6th Floor, Oberoi Commerz”; pvt-car-comprehensive-reliance.pdf p.5 - “Reliance General Insurance Company Limited.”; pvt-car-comprehensive-reliance.pdf p.7 - “Registered & Corporate Office: Reliance General Insurance Company Limited, 6”_
2. **validation** - 3 fact issue(s) recorded
3. **routing** - Insurer 'Reliance General Insurance Company Limited' → Reliance General Insurance grid  
   _cites: pvt-car-comprehensive-reliance.pdf p.2 - “Reliance General Insurance Company Limited.”; pvt-car-comprehensive-reliance.pdf p.3 - “Reliance General Insurance Company Limited, 6th Floor, Oberoi Commerz”; pvt-car-comprehensive-reliance.pdf p.5 - “Reliance General Insurance Company Limited.”; pvt-car-comprehensive-reliance.pdf p.7 - “Registered & Corporate Office: Reliance General Insurance Company Limited, 6”_
4. **grid_validity** - Grid applicability: label_conflict — only a period label inside the grid content (not an effective-date statement) is available; it is inconsistent with the policy dates. Also: file-name period label only does not cover the policy dates (FEB 26 (file name; FEB'26 - Grid!A1 "PO Grid for FEB '26 FY 25-26" is the CV grid))  
   _cites: raters/reliance-indusind/feb-2026/Reliance Broking Premier  FEB 26 Grid.xlsx · PRIVATE CAR COMP, SAOD & STP!A1; raters/reliance-indusind/feb-2026/Reliance Broking Premier  FEB 26 Grid.xlsx ·_
5. **enumeration** - Evaluating 96 scenario(s) over decisive dimensions  
   _cites: pvt-car-comprehensive-reliance.pdf p.13 - “Full Name of previous insurer Reliance General Insurance Company Ltd.”; pvt-car-comprehensive-reliance.pdf p.2 - “Reliance General Insurance Company Limited.”; pvt-car-comprehensive-reliance.pdf p.3 - “Reliance General Insurance Company Limited, 6th Floor, Oberoi Commerz”; pvt-car-comprehensive-reliance.pdf p.5 - “Reliance General Insurance Company Limited.”_
6. **ambiguity** - 7 distinct outcomes depending on ['fuel', 'interp_H3']
7. **result** - Status ambiguous: OD undetermined —, TP undetermined —
