# Agency registry batch 2 — owner adjudication

Reviewer: `urn:ref:reviewer:refspec-owner` · Decision date: 2026-11-27.

Source: SpicyRegs `ss-szdp`. The JSON records pin the source sheet and each original item digest.

## A. Identity bridges

| Candidate | Federal Register publisher name | Basis or decision | Counterpart(s) |
| --- | --- | --- | --- |
| `batch2:fr588` | National Endowment for the Arts | `exactPublisherNameEquality` | `urn:ref:ecfr-agency:national-endowment-for-the-arts`, `urn:ref:federal-hierarchy-org:100241110`, `urn:ref:federal-hierarchy-org:300000252`, `urn:ref:opm-ehri-agency-subelement:AH01` |
| `batch2:fr196` | Bureau of the Fiscal Service | `exactPublisherNameEquality` | `urn:ref:ecfr-agency:bureau-of-the-fiscal-service`, `urn:ref:federal-hierarchy-org:100076578`, `urn:ref:opm-ehri-agency-subelement:TRFD` |
| `batch2:fr591` | Institute of Museum and Library Services | `exactPublisherNameEquality` | `urn:ref:ecfr-agency:institute-of-museum-and-library-services`, `urn:ref:federal-hierarchy-org:300000036`, `urn:ref:federal-hierarchy-org:300000248`, `urn:ref:opm-ehri-agency-subelement:AH03` |
| `batch2:fr589` | National Endowment for the Humanities | `exactPublisherNameEquality` | `urn:ref:ecfr-agency:national-endowment-for-the-humanities`, `urn:ref:federal-hierarchy-org:100171765`, `urn:ref:federal-hierarchy-org:300000253`, `urn:ref:opm-ehri-agency-subelement:AH02` |
| `batch2:fr609` | Great Lakes St. Lawrence Seaway Development Corporation | `exactPublisherNameEquality` | `urn:ref:ecfr-agency:great-lakes-st-lawrence-seaway-development-corporation`, `urn:ref:federal-hierarchy-org:100159874` |
| `batch2:fr372` | National Technical Information Service | `exactPublisherNameEquality` | `urn:ref:ecfr-agency:national-technical-information-service`, `urn:ref:federal-hierarchy-org:100196017`, `urn:ref:opm-ehri-agency-subelement:CM62` |
| `batch2:fr448` | Refugee Resettlement Office | `obviousPublisherNameVariant` | `urn:ref:ecfr-agency:refugee-resettlement-office` |
| `batch2:fr600` | National Assessment Governing Board | `obviousPublisherNameVariant` | `urn:ref:federal-hierarchy-org:100525883`, `urn:ref:federal-hierarchy-org:100525304`, `urn:ref:opm-ehri-agency-subelement:EDEZ` |
| `batch2:fr143` | Engraving and Printing Bureau | `obviousPublisherNameVariant` | `urn:ref:ecfr-agency:engraving-and-printing-bureau`, `urn:ref:federal-hierarchy-org:100126434`, `urn:ref:opm-ehri-agency-subelement:TRAI` |
| `batch2:fr604` | Partnerships and Public Engagement Office | `obviousPublisherNameVariant` | `urn:ref:opm-ehri-agency-subelement:AGAO` |
| `batch2:fr581` | Advocacy and Outreach Office | `obviousPublisherNameVariant` | `urn:ref:ecfr-agency:advocacy-and-outreach-office` |

## B. Defer to the succession batch

| Candidate | Federal Register publisher name | Basis or decision | Counterpart(s) |
| --- | --- | --- | --- |
| `batch2:fr198` | Food and Consumer Service | `later_succession_batch` | None |
| `batch2:fr258` | International Development Cooperation Agency | `later_succession_batch` | `urn:ref:ecfr-agency:united-states-international-development-cooperation-agency` |
| `batch2:fr140` | Energy Research Office | `later_succession_batch` | None |
| `batch2:fr568` | Ocean Energy Management, Regulation, and Enforcement Bureau | `later_succession_batch` | `urn:ref:opm-ehri-agency-subelement:IN23` |
| `batch2:fr452` | Resolution Trust Corporation | `later_succession_batch` | None |
| `batch2:fr31` | Arms Control and Disarmament Agency | `later_succession_batch` | None |
| `batch2:fr290` | Mines Bureau | `later_succession_batch` | None |

## C. Retain the Federal Register record alone

| Candidate | Federal Register publisher name | Basis or decision | Counterpart(s) |
| --- | --- | --- | --- |
| `batch2:fr223` | Hearings and Appeals Office, Interior Department | `noCounterpartInHeldRosters` | None |
| `batch2:fr495` | Transportation Statistics Bureau | `noCounterpartInHeldRosters` | None |
| `batch2:fr601` | Unified Carrier Registration Plan | `noCounterpartInHeldRosters` | None |
| `batch2:fr351` | National Institute of Justice | `noCounterpartInHeldRosters` | None |
| `batch2:fr33` | Assassination Records Review Board | `noCounterpartInHeldRosters` | None |
| `batch2:fr597` | U.S. Codex Office | `noCounterpartInHeldRosters` | None |
| `batch2:fr380` | Northeast Dairy Compact Commission | `noCounterpartInHeldRosters` | None |
| `batch2:fr598` | Federal Council on the Arts and the Humanities | `noCounterpartInHeldRosters` | None |
| `batch2:fr618` | Civil Rights Cold Case Records Review Board | `noCounterpartInHeldRosters` | None |
| `batch2:fr509` | United States Enrichment Corporation | `noCounterpartInHeldRosters` | None |
| `batch2:fr400` | Panama Canal Commission | `noCounterpartInHeldRosters` | None |
| `batch2:fr592` | Office of Government Information Services | `noCounterpartInHeldRosters` | None |

Group A covers 11 Federal Register IDs and emits 29 directed edges.
Group B records 7 deferrals. Group C records 12 FR-only decisions.
Neither group emits an identity or succession link.

For example, FR 588 names the National Endowment for the Arts under the National Foundation
on the Arts and the Humanities. The eCFR lists the same endowment under the same foundation;
Federal Hierarchy lists the parent agency and its same-named filing record, and the personnel
roster lists it as AH01. The links do not include the foundation itself.

Candidates digest: `sha256:8be768e3ee4a11f288e168cc037bc04f01dc8311429727be329e0ef270fd778a`.
