# Federal Register topics linked to agencies and places

The previous Library of Congress Subject Headings (LCSH) review left 146 Federal
Register topics without a link. This follow-up adds four narrower LCSH links,
22 agency links and 54 place links. The other 66 topics remain in
[`unmatched.tsv`](../fr-topic-lcsh-review-2026-12-26/unmatched.tsv).

Each row records the Federal Register topic ID and label, the target's exact
identifier and label, the relation, and the source used to verify it.
`exactMatch` identifies the same agency or place. `closeMatch` allows the specific
scope differences documented below. RefSpec reviewed these links for Explorer.

## Verification sources

- Federal Register topic IDs and preferred labels come from the later Atlas view
  pinned in [Explorer's inputs](../../../deploy/explorer/data/inputs.json).
- `agency-matches.tsv` uses `agency-registry-organizations.parquet` and
  `agency-registry-aliases.parquet` from the release whose `release.json` SHA-256 is
  `abe73d03fd798e9acd3a49339a69c63b68d1528a889b24f97024cd08626d154c`.
- `place-matches.tsv` uses `resources.parquet` and `labels.parquet` from the full
  Atlas view pinned in Explorer's inputs. It uses one geography per topic, with
  EuroVoc 4.24 where it supplies the geographic match and Medical Subject Headings
  (MeSH) 2026 for Alaska and the District of Columbia. The target labels
  are the preferred English forms held by Atlas. Publisher alternate labels support
  matches such as `Burma` to `Myanmar/Burma` and `Russian Federation` to `Russia`.
- The [LCSH evidence](../fr-topic-lcsh-review-2026-12-26/README.md#follow-up-coverage)
  identifies each added MARC 150 heading in the pinned Library of Congress source.

Each review file must contain at least one match. A topic can link to several
distinct LCSH headings or to a single agency or place. The build rejects repeated
pairs, even when the relations differ. It skips links for omitted lists and
checks the identifiers, lists and labels at both ends of every remaining link.
A missing or renamed record stops the build.
The record and connection views use these direct links. Idea membership still
depends on the Library of Congress grouping, and search ranks matching records by
their indexed names and words.

## Decisions that depend on source context

- The organization row for the Pipeline and Hazardous Materials Safety Administration
  carries Federal Register ID `408` and parent `492`, the Transportation Department.
  The parent confirms the suffix in the topic's name.
- Two topics name former agencies. The National Commission on Libraries and
  Information Science links to its own record (`320`). The registry lists its
  successor separately. [Technology Administration](agency-matches.tsv#L21)
  links to record `484`. The [agency history](../../../src/refspec/resources/agency_history/2026-12-05.json)
  records its termination on 2007-08-09 with no successor.
- The National Archives uses “General Accountability Office (GAO)” in its guidance
  on approval for the disposal of accountable officer records. The agency registry
  gives `GAO` as the short name for the Government Accountability Office. GAO's own
  history records its earlier name, General Accounting Office.
  [National Archives guidance](https://www.archives.gov/records-mgmt/scheduling/approval),
  [GAO history](https://www.gao.gov/about/what-gao-does/history).
- The Labor Department directory lists the Office of the Assistant Secretary under
  the Veterans' Employment and Training Service. The registry holds the service
  within the Labor Department. The topic names the office, so this is a `closeMatch`.
  [Labor Department directory](https://beta.dol.gov/contact-us/agencies-offices/vets).
- EuroVoc gives `territories of the former Yugoslavia` as an alternate label on
  concept `4778`. The original Federal Register review cites a flight rule. The
  historical aviation regulation used the country name for Serbia and Montenegro,
  a narrower area than the former territories. The link uses `closeMatch`.
  [1998 Code of Federal Regulations, title 14](https://www.govinfo.gov/content/pkg/CFR-1998-title14-vol2/html/CFR-1998-title14-vol2.htm).

## Topics without a link

The remaining rows preserve the original Federal Register identifiers. The review
withheld links when the held sources supplied only a related concept, a generic
parent body, an ineligible heading or no sufficiently precise candidate.

| Topics | Reason |
| --- | --- |
| Environmental Quality Council | The executive order renamed the Environmental Quality Council to the Cabinet Committee on the Environment and separately named the Chairman of the Council on Environmental Quality. The agency registry holds the latter council. [Executive order text in title 42](https://www.govinfo.gov/content/pkg/USCODE-2017-title42/html/USCODE-2017-title42-chap55.htm). |
| Federal Procurement Policy Office, Cost Accounting Standards Board, National Ocean Survey, Surface Mining and Reclamation Appeals Board | Held office or department records have different scopes. The registry alias for National Ocean Service has `partOf` to the National Oceanic and Atmospheric Administration. |
| Federal Open Market Committee, Federal Financing Bank, Federal Home Loan Mortgage Corporation, Federal National Mortgage Association, International Finance Corporation, National Gallery of Art, National Railroad Adjustment Board, Student Loan Marketing Association (Sallie Mae), United Service Organizations (USO), Woodrow Wilson International Center for Scholars | The pinned agency roster and its identity aliases yield no equivalent organization. Similar registry names include Government National Mortgage Association and U.S. International Development Finance Corporation, which identify distinct organizations. |
| Community Services Office, Construction Industry Collective Bargaining Commission, East-West Foreign Trade Board, Employment Policy, National Commission, Endangered Species Committee, Human Development Services Office, Lighthouse Service, Micronesian Status Negotiations Office, Morris K. Udall Scholarship and Excellence in National Environmental Policy Foundation, Pennsylvania Avenue Development Corporation, Solar Energy and Energy Conservation Bank, Upper Mississippi River Basin Commission, Water Resources Council, White House Fellowships, President's Commission, World Agricultural Outlook Board | The pinned roster and its identity aliases give insufficient evidence for a match. The similarly named Mississippi River Commission and Foreign-Trade Zones Board refer to other bodies. |
| Guantanamo Bay Naval Station, Cuba | The topic names a naval installation. A bay or country descriptor would have a different scope. |
| Board, Services | The labels identify no specific agency, program or subject. |
| Conduct standards | Neither reviewer chose any of the [candidates in row 687](../fr-topic-lcsh-review-2026-12-26/blind/packet-6.md#687-conduct-standards). Only one proposed “Standards of conduct.” |
| Charitable contributions, Economic statistics, Employment, Security measures, Voluntary standards | The like-named LCSH records or proposed parent terms are subdivisions or references. The LCSH authority audit documents these exclusions. |
| Community action programs, Equal access to justice, Lawn darts, Marketing agreements, Multi-purpose lighters, Relocation assistance, Specially Designated Nationals | The settling review found related candidates. For example, it distinguished legal costs in general from the specific fee-award rules, and housing relocation from payments to displaced people. |
| Caribbean Basin initiative, Code of Federal Regulations, Public Papers of Presidents of U.S., Public Papers of Presidents of United States, Swine Flu Immunization Program, Truth in savings, Truth-in-savings, Weekly Compilation of Presidential Documents | These refer to specific programs, requirements or publications. The reviewed holdings yielded no authorized LCSH heading with that scope. |
| Blocking of assets, Educational study programs, Federally affected areas, Human cells and tissue-based products, Loan programs-National defense, Loan programs-natural resources, Matchbooks, Mineral royalties, Nitric acid plants, Personally identifiable information, Petroleum allocation, Poison prevention, School construction | The reviewed candidates were too broad, covered a different subject or missed the regulatory context. Examples include sanctions in general, nitric acid as a substance, poison control centers, and school construction contracts where the topic includes grants for school construction. Nongeographic MeSH and EuroVoc concepts fall outside this crosswalk. |
