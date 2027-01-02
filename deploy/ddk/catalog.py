"""Build the RefSpec public catalog with the standard DDK external table publisher."""

from pathlib import Path
from typing import NamedTuple

import pyarrow as pa
import pyarrow.parquet as pq
from county_roster_tables import (
    COUNTY_ROSTER_ATTRIBUTE_CONCEPTS,
    COUNTY_ROSTER_COLUMNS,
    COUNTY_ROSTER_CONCEPTS,
    COUNTY_ROSTER_LOOKUPS,
    COUNTY_ROSTER_PUBLISHERS,
    COUNTY_ROSTER_RELATIONSHIPS,
    COUNTY_ROSTER_TABLES,
)
from courts_nos_tables import (
    COURTS_NOS_ATTRIBUTE_CONCEPTS,
    COURTS_NOS_CAUTIONS,
    COURTS_NOS_COLUMNS,
    COURTS_NOS_CONCEPTS,
    COURTS_NOS_DERIVED_TABLES,
    COURTS_NOS_LINKING_TABLES,
    COURTS_NOS_LOOKUPS,
    COURTS_NOS_PUBLISHERS,
    COURTS_NOS_RELATIONSHIPS,
    COURTS_NOS_TABLES,
    COURTS_NOS_TERMS,
    COURTS_NOS_UNKNOWNS,
)
from ddk import publication as dp
from ddk.docspec_recipe_gate import pyarrow_schema_to_odcs
from publisher_discovery import DISCOVERY as PUBLISHER_DISCOVERY_EXT
from publisher_discovery import (
    PROJECT,
    ROOT,
    apply_review,
    check_disclosure,
    dataset_target,
)
from rulemaking_posture_tables import (
    RULEMAKING_POSTURE,
    RULEMAKING_POSTURE_ATTRIBUTE_CONCEPTS,
    RULEMAKING_POSTURE_CAUTIONS,
    RULEMAKING_POSTURE_COLUMNS,
    RULEMAKING_POSTURE_CONCEPTS,
    RULEMAKING_POSTURE_DERIVED_TABLES,
    RULEMAKING_POSTURE_LOOKUPS,
    RULEMAKING_POSTURE_PUBLISHERS,
    RULEMAKING_POSTURE_RELATIONSHIPS,
    RULEMAKING_POSTURE_TABLES,
    RULEMAKING_POSTURE_TERMS,
)
from sources import AGENT, BASE, PEERS, digest, inputs, peers, validate_related

from refspec.civic.tables import SCHEMAS

PREFIX = "ddk-catalogs/refspec"
CATALOG = "urn:refspec:catalog:public"
ORG = "agency-registry-organizations"
PROJECTION = "agency-projection"
CONCEPTS = "atlas-concepts"
AGENCY_CODE = "urn:ddk:regulatory:concept:agency-code"
FR_AGENCY = "urn:ddk:regulatory:concept:federal-register-agency"
ANCHOR = "urn:refspec:agency-registry:anchor"
FR_RESOURCE = "urn:refspec:concept:federal-register-agency-resource"
ATLAS_RESOURCE = "urn:refspec:concept:atlas-resource"
ORDER_NUMBER = "urn:ddk:regulatory:concept:executive-order-number"
CFR_TITLE = "urn:refspec:concept:cfr-title-number"
CFR_PART = "urn:refspec:concept:cfr-part-number"
USC_TITLE = "urn:refspec:concept:usc-title"
NAICS_CODE = "urn:refspec:concept:naics-code"


# Tables whose rows only say that one thing goes with another. The viewer shows them
# inside the connections of the tables they join, not in the list of datasets.
LINKING_TAG = "kind:linking"
LINKING_TABLES = {
    PROJECTION,
    "agency-anchors",
    "agency-registry-bridges",
    "agency-registry-current-successors",
    "agency-registry-lcnaf-links",
    "atlas-relations",
    "cfr-part-agencies",
    "cfr-part-authorities",
    "cfr-part-citations",
    "cfr-subjects",
    "executive-order-changes",
    "law-code-sections",
    "subject-headings",
    "civic-hub-policy-spine",
    "usc-section-moves",
    "usc-section-references",
    "naics-hierarchy",
    "agency-crosswalks",
    "fr-topic-entity-links",
}
LINKING_TABLES |= COURTS_NOS_LINKING_TABLES


class Table(NamedTuple):
    title: str
    description: str
    row: str
    technical_notes: str
    keys: str


# Displayed wording, the precise technical wording, and observed stable keys.
# Some publisher records legitimately repeat, so they have no key.
TABLES = {
    PROJECTION: Table(
        title="Agency codes matched to agencies",
        description=(
            "Shows which federal agency each Regulations.gov code stands for, with the evidence for each match. The"
            " matches were reviewed. Codes with no match are in Agency codes without a match."
        ),
        row="One agency code and the agency it was matched to.",
        technical_notes="One Regulations.gov code and its reviewed counterpart. Join on `fr_resource` for a direct or unique "
        "same-agency match in the Federal Register. Use `concept_resource` to include other rosters. "
        "Both keys exclude the conflicting NSA match.",
        keys="source_value",
    ),
    "agency-projection-unresolved": Table(
        title="Agency codes without a match",
        description="Regulations.gov agency codes that couldn't be matched to a federal agency, with the reason for each.",
        row="One agency code and why it has no match.",
        technical_notes="One agency code with no accepted counterpart and the reason.",
        keys="source_value",
    ),
    ORG: Table(
        title="Federal agencies in the Federal Register",
        description=(
            "Federal agencies as the Federal Register lists them, with their ID numbers, parent agencies and the "
            "agencies that replaced them."
        ),
        row="One agency.",
        technical_notes="One Federal Register agency with its numeric ID, slug, parent and reported successors.",
        keys="resource_iri",
    ),
    "agency-registry-aliases": Table(
        title="Other names for federal agencies",
        description="Other names and short names used for federal agencies. Each was reviewed, and the evidence is included.",
        row="One other name for one agency.",
        technical_notes="One reviewed agency alias with its scope, supporting records and decision.",
        keys="alias_id",
    ),
    "agency-registry-bridges": Table(
        title="Federal agencies matched across lists",
        description="Links between an agency in the Federal Register and the same agency in another list. Each link was reviewed.",
        row="One link between two lists.",
        technical_notes="One reviewed link between a Federal Register agency and another roster.",
        keys="candidate_id",
    ),
    "agency-registry-current-successors": Table(
        title="Agencies that replaced older agencies",
        description=(
            "Former federal agencies and the agencies that do their work now. A former agency can have several "
            "replacements."
        ),
        row="One former agency and one agency that replaced it.",
        technical_notes="One original and successor pair. An agency may have several successors.",
        keys="original successor",
    ),
    "agency-registry-events": Table(
        title="Changes to federal agencies",
        description="When federal agencies were created, renamed, merged or replaced, with the evidence for each change.",
        row=(
            "One result of one change. A change with several results has several rows, and a merger can repeat its "
            "result once for each former agency."
        ),
        technical_notes=(
            "One outcome of a dated agency change, including the supporting records. A merger repeats the event and "
            "result once per original, so the pair is not a key."
        ),
        keys="",
    ),
    "agency-registry-non-emissions": Table(
        title="Agency matches that were turned down",
        description=(
            "Possible matches between agency names that reviewers decided not to accept, with the reason. Useful "
            "for checking a name that seems to be missing."
        ),
        row="One match that was turned down.",
        technical_notes="One proposed match that reviewers declined, with the reason.",
        keys="item_id",
    ),
    "agency-registry-components": Table(
        title="Agencies missing from the Federal Register list",
        description=(
            "Agencies that have their own record in the government's Federal Hierarchy but aren't in the Federal "
            "Register's list, with their parent agency and former name. So far this is only the Cybersecurity and "
            "Infrastructure Security Agency (CISA)."
        ),
        row="One agency.",
        technical_notes="One Federal Hierarchy component with no Federal Register record, with its reviewed parent and redesignation.",
        keys="resource_iri",
    ),
    "agency-registry-lcnaf-links": Table(
        title="Federal agencies matched to Library of Congress names",
        description=(
            "The Library of Congress name record for a federal agency. Use it to find the agency in library "
            "catalogs. The matches were approved as a group."
        ),
        row="One agency and its Library of Congress name record.",
        technical_notes="One approved link from a Federal Register agency to a Library of Congress Name Authority File ID.",
        keys="link_id",
    ),
    "agency-registry-fiscal-codes": Table(
        title="Spending codes for federal agencies",
        description=(
            "The codes that federal spending and contract records use for each agency, from USAspending. Use them to "
            "connect an agency to its spending. Different agencies can share an accounting code."
        ),
        row="One code for one agency, from one row of the USAspending list.",
        technical_notes=(
            "One FPDS, CGAC or FREC code attached to a Federal Hierarchy record by exact code. FPDS codes identify "
            "the record. CGAC and FREC codes are attributes and must not be used to merge agencies."
        ),
        keys="row_locator namespace",
    ),
    "agency-registry-fiscal-code-residue": Table(
        title="Spending codes without a match",
        description="Rows of the USAspending agency list that couldn't be matched to one agency, with the reason for each.",
        row="One row of the USAspending list.",
        technical_notes="One USAspending source row that attached no FPDS code to a Federal Hierarchy record, with the reason.",
        keys="row_locator",
    ),
    "agency-anchors": Table(
        title="Agency ID numbers for finding hearing witnesses",
        description=(
            "Federal Register agency ID numbers written the way the Congressional Tech catalog writes them. Use it "
            "to connect agencies to the witnesses who spoke for them."
        ),
        row="One agency ID number. Past numbers are kept separately.",
        technical_notes="One Federal Register ID in Congressional Tech witness organization key format. Historical IDs stay separate.",
        keys="anchor",
    ),
    "atlas-schemes": Table(
        title="Subject lists and vocabularies",
        description="The official lists of subjects, agencies and codes that this catalog brings together.",
        row="One subject list or vocabulary.",
        technical_notes="One vocabulary in the US civic core pack with its human label.",
        keys="scheme",
    ),
    CONCEPTS: Table(
        title="Subject terms and codes",
        description=(
            "The terms and codes in each subject list, with the name each publisher prefers. Different lists can "
            "use the same word for different things."
        ),
        row="One term or code in one list.",
        technical_notes="One vocabulary resource, including its preferred label, source release and record identifier.",
        keys="resource",
    ),
    "atlas-labels": Table(
        title="Names for subject terms",
        description=(
            "The preferred and other names for each subject term, with the language. Use it to find a term by a "
            "different word."
        ),
        row="One name for one term.",
        technical_notes="One preferred or alternative label, with its role and language.",
        keys="label_id",
    ),
    "atlas-relations": Table(
        title="How subject terms are related",
        description=(
            "Links between subject terms, such as broader and narrower, and matches between different lists. It also "
            "has the subjects given to each part of the federal regulations. Some links come from the publisher and "
            "some were worked out by rules. Each row says which."
        ),
        row="One link between two terms.",
        technical_notes=(
            "One native relation, crosswalk assertion, derived relation or cross-ring link from a CFR part to a "
            "Federal Register topic. DDK adds missing skos:related inverses as DerivedRelation under SKOS S23. "
            "Remove the urn:refspec:ddk:skos-related-inverse: prefix to recover the source statement ID."
        ),
        keys="statement_id",
    ),
    "identifier-definitions": Table(
        title="What each ID number means",
        description=(
            "Explains the kinds of ID numbers used across these catalogs, such as docket and bill numbers, with the"
            " rules for writing them."
        ),
        row="One kind of ID number.",
        technical_notes="One shared identifier definition, including its source rules and canonical references.",
        keys="name",
    ),
    "usc-act-sections": Table(
        title="Where laws were placed in the U.S. Code",
        description=(
            "Shows which U.S. Code section each part of a law went to, from the official table known as Table III. "
            "Current through Public Law 119-73."
        ),
        row="One section of one law and where it went.",
        technical_notes="One Act section classified by the Office of the Law Revision Counsel in Table III at 119-73.",
        keys="",
    ),
    "usc-popular-names": Table(
        title="Popular names of federal laws",
        description=(
            'Common names of laws, such as those ending in "Act", and where to find each one. From the House office'
            " that maintains the U.S. Code, current through Public Law 119-102."
        ),
        row="One name, or one pointer to another name.",
        technical_notes="One popular name index entry or cross-reference at release point 119-102.",
        keys="",
    ),
    "usc-oracle-chapters": Table(
        title="Chapters of the U.S. Code",
        description=(
            "Chapter numbers in the U.S. Code, the official collection of general federal laws. "
            "Current through Public Law 119-102."
        ),
        row="One chapter.",
        technical_notes="One U.S. Code chapter at release point 119-102.",
        keys="title chapter",
    ),
    "usc-oracle-sections": Table(
        title="Sections of the U.S. Code",
        description=(
            "Section numbers in the U.S. Code, including sections marked as repealed or moved. Headings are in Names "
            "of U.S. Code sections. Current through Public Law 119-102."
        ),
        row="One printed section or note about its status. A number can appear more than once.",
        technical_notes="One printed section or status marker at 119-102. A number may recur.",
        keys="title section status",
    ),
    "usc-oracle-subsections": Table(
        title="Subsections of the U.S. Code",
        description=(
            "The lettered subsections in each section of the U.S. Code. Appendix titles aren't included, and "
            "neither is the text. Current through Public Law 119-102."
        ),
        row="One subsection.",
        technical_notes="One subsection designation in a non-appendix title at 119-102.",
        keys="title section sub",
    ),
    "usc-oracle-ranges": Table(
        title="Section ranges in the U.S. Code",
        description=(
            'Groups of U.S. Code sections printed as a range, such as "101 to 105", often because they were '
            "repealed. Current through Public Law 119-102."
        ),
        row="One printed range.",
        technical_notes="One printed section range at 119-102, retaining its bounds and status.",
        keys="",
    ),
    "usc-oracle-annual-sections": Table(
        title="U.S. Code sections by year, 1994 to 2024",
        description=(
            "Which section numbers were in force in each yearly edition of the U.S. Code from 1994 to 2024. The "
            "text isn't included. Appendix numbers are separate from main-text section numbers."
        ),
        row="One section in one yearly edition.",
        technical_notes="One live section in a 1994–2024 annual edition, with title and appendix flag.",
        keys="",
    ),
    "usc-oracle-annual-ranges": Table(
        title="U.S. Code section ranges by year, 1994 to 2024",
        description="Groups of U.S. Code sections printed as a range in each yearly edition from 1994 to 2024.",
        row="One printed range in one yearly edition.",
        technical_notes="One range as printed in a 1994–2024 annual edition.",
        keys="",
    ),
    "laws": Table(
        title="Federal laws",
        description=(
            "Every public law since 1957, and older acts that the House's U.S. Code tables list, with the name, date "
            "and official page of each where a source gives one. Older acts often have only a year and chapter number."
        ),
        row="One law.",
        technical_notes=(
            "One act from GovInfo's public law list, Table III or the popular name index. `law` is the address on "
            "ref.formspec.org. `table3_key` is the key in usc-act-sections and usc-popular-names, and is missing for "
            "names that the index gives without an act. `name` is the earliest name of the whole law, or its number "
            "and the start of its official title."
        ),
        keys="law",
    ),
    "law-code-sections": Table(
        title="U.S. Code sections that hold each law",
        description=(
            "Links each law to the U.S. Code sections that hold its text or a note about it, also when the text was "
            "later moved to a new number. Check the section’s current status separately."
        ),
        row="One part of one law and one section of the U.S. Code.",
        technical_notes=(
            "Table III and the House's classification tables, read against the Code of release point 119-102. `link` "
            "is `section` for the section's text, `note` for a note under it, and `moved` for text carried over when "
            "its title was rewritten. `table_status` is the table's own remark, such as `Rep.` for repealed or `Elim.` "
            "for eliminated. A blank means no remark, even for a section that is no longer current. RefSpec adds "
            "`removed by this law` for six entries the House marked repealed or omitted. A range covers the "
            "sections between its ends. "
            "A section whose source credit names only younger laws is left out. For moved text, `former_section_went_to` "
            "counts the places that took over the old section. Above 1, this section may hold other words of it."
        ),
        keys="",
    ),
    "usc-section-laws": Table(
        title="The act that each U.S. Code section is part of",
        description=(
            "Names the act of Congress behind a section of the U.S. Code, so 33 U.S.C. 1251 leads to the Federal Water "
            "Pollution Control Act, also called the Clean Water Act. Laws that only amended the section are left out."
        ),
        row="One section and the act it is part of.",
        technical_notes=(
            "The first law in the section's source credit, from the Code of release point 119-102. `act_section` is the "
            "section's number in that act, and empty where the source prints only another number. `name` is the act's name in the Code's own short titles or the "
            "House's index of popular names, or a name that a Claude model checked. Where an act is one title of a larger "
            "law, `name` is that title's and `whole_law` is the larger law's. Both are empty where no source gives a name. Titles that Congress enacted as law, such as title 49, "
            "and sections from the Revised Statutes are left out."
        ),
        keys="title section",
    ),
    "usc-section-names": Table(
        title="Names of U.S. Code sections",
        description=(
            "The heading of each section of the U.S. Code, and whether the section is still in force. Numbers that "
            "were in a yearly edition since 1994 but are gone now are included, without a heading."
        ),
        row="One section number.",
        technical_notes=(
            "One number in the main titles, from the Code of release point 119-102 and the 1994–2024 annual editions. "
            "`state` is the House's status, or `gone` when only an annual edition has the number. Congress gave a few "
            "numbers to two sections. Such a number shows both headings, with a slash between them."
        ),
        keys="title section",
    ),
    "usc-section-moves": Table(
        title="Old and new numbers of U.S. Code sections",
        description=(
            "Where the text of an old section went when Congress rewrote its title of the U.S. Code. Use it to follow "
            "a law or a citation that is older than the rewrite."
        ),
        row="One former section, year interval and destination citation (now_at), including an unknown destination.",
        technical_notes=(
            "Group by former_title, former_section, first_year, last_year and now_at. The years are inclusive. "
            "An empty first_year means no lower bound. The House tables can name a destination and also leave "
            "some text unplaced (empty now_at). Only individual entries at 119-102 have title and section links."
        ),
        keys="",
    ),
    "usc-section-references": Table(
        title="U.S. Code sections that cite each other",
        description=(
            "Which sections of the U.S. Code cite which others in their text. It covers only citations that the House "
            "marked as links. Many are unmarked, most of all in title 26, so a missing row doesn't mean no citation."
        ),
        row="One section and one section it cites.",
        technical_notes=(
            "One marked reference in the text of a section, from the House's XML. Editors' notes are left out, and so "
            "are references to numbers that usc-section-names lacks."
        ),
        keys="title section cited_title cited_section",
    ),
    "cfr-parts": Table(
        title="Parts of the federal regulations",
        description=(
            "Every part of the Code of Federal Regulations (CFR) in force, with its heading, its place, and the note "
            "that says which laws it rests on. Parts that are gone are kept and marked, because older rules cite them."
        ),
        row="One part.",
        technical_notes=(
            "One part from the eCFR edition named in `edition`. For a part that is gone, that is the last edition known "
            "to have it. A part `only in the subject index` was never found in the eCFR. `authority_note_covers` is "
            "filled when the note stands on a smaller unit than the part. `resource` is the part's identifier in atlas-concepts."
        ),
        keys="cfr_title cfr_part",
    ),
    "cfr-part-authorities": Table(
        title="Laws behind each part of the regulations",
        description=(
            "The laws, U.S. Code sections and executive orders that each part of the federal regulations gives as its "
            "authority. Filter on `basis = 'cited'` for direct citations. A section inside a cited range "
            "may have no separate mention in the note."
        ),
        row="One part and one law, section or order. Only one of the three is filled.",
        technical_notes=(
            "Read from the authority notes in cfr-parts. `basis` is `cited` when the note names it, `inside a cited "
            "range` for a section in force between the two ends that the note names, `cited by page` when the note "
            "gives only a page of the Statutes at Large on which this law is printed, and `misprinted number` when the "
            "note's law number is a misprint and its page shows the law it means. A cited law is the authority for the "
            "part as a whole, and not for each section in it."
        ),
        keys="",
    ),
    "cfr-part-citations": Table(
        title="Regulations that cite other regulations as authority",
        description=(
            "Parts of the federal regulations whose authority note names another part. Title 3 is left out, because "
            "notes cite it by page."
        ),
        row="One part and one part that its authority note cites.",
        technical_notes="One CFR part cited in another part's authority note. Citations in the rules' own text are not covered.",
        keys="cfr_title cfr_part cited_title cited_part",
    ),
    "cfr-subjects": Table(
        title="Subjects listed in final rules",
        description=(
            "For parts missing from the CFR subject index, find the topics a final rule lists for the part, "
            "the rule's document number and its publication date."
        ),
        row="One part and one subject listed for it.",
        technical_notes=(
            "The newest rule found with subjects for this part supplies the assignment. The topic identifier "
            "links to the Federal Register vocabulary in atlas-concepts. Indexed parts use atlas-relations."
        ),
        keys="cfr_title cfr_part topic_resource",
    ),
    "subject-headings": Table(
        title="Library headings for the subjects of regulations",
        description=(
            "Go from a Library of Congress subject heading, such as Pets, to the Federal Register topic that regulations "
            "are filed under, or back. AI reviewers made the matches, and no person has checked each one."
        ),
        row="One Federal Register topic and one heading that reviewers matched to it.",
        technical_notes=(
            "`relation` is a SKOS mapping property read from the topic: with `narrowMatch` the heading is one part of the "
            "topic, and with `broadMatch` it contains the topic. `match_basis` records the review (REF-092 v2). "
            "There are 876 matches across 818 topics. 226 of 1,044 topics have none. Follow `topic_resource` "
            "to the civic catalog or `heading` to the Library of Congress."
        ),
        keys="topic_resource heading",
    ),
    "civic-hub-policy-spine": Table(
        title="Policy links across Congress and federal agencies",
        description=(
            "Find Federal Register topics and Library of Congress headings related to congressional policy "
            "areas, federal audit topics and lobbying issue codes. Find federal agency records from names on Congress.gov."
        ),
        row="One search link from a policy term or organization to a topic, heading or agency.",
        technical_notes=(
            "Read `relation` from the source. With `broadMatch` the target is broader, and with `narrowMatch` "
            "it is narrower. Follow `source_resource` and `concept_resource` into atlas-concepts. "
            "The latter uses approved agency identities for 30 targets from other rosters. "
            "The 722 heading links and two workforce codes need the full Atlas. Keep the reviewed `target_resource`."
        ),
        keys="candidate_id",
    ),
    "county-succession": Table(
        title="Retired county codes and their replacements",
        description=(
            "Look up a five-digit county FIPS code to find its former or replacement codes, dates and Census "
            "notices. A county can split across several areas."
        ),
        row="One retired or replacement county or county-equivalent code.",
        technical_notes=(
            "Look up county_fips to see the nested change history in events. "
            "For Connecticut the date is the Census reference date, and planning regions can span former counties. "
            "Boundary adjustments that leave a code in use create no successor."
        ),
        keys="county_fips",
    ),
    "ecfr-agencies": Table(
        title="Agencies in the online regulations",
        description=(
            "Agencies as the eCFR, the online edition of the federal regulations, lists them, matched to the Federal "
            "Register's agencies. AI reviewers made the matches, and no person has approved each one."
        ),
        row="One agency in the eCFR's list.",
        technical_notes=(
            "The eCFR's names and reviewed matches (REF-091). `same_agency` and `belongs_to` are Federal Register "
            "slugs. `belongs_to` names the responsible agency. The FAR attribution is a later decision. Reviewed, "
            "owner-approved matches are in agency-registry-bridges, and these are not among them."
        ),
        keys="ecfr_agency",
    ),
    "cfr-part-agencies": Table(
        title="Agencies that write each part of the regulations",
        description=(
            "Which agency writes each part of the federal regulations in force. The eCFR states its own agency for "
            "each part. AI reviewers matched it to the Federal Register's agency."
        ),
        row="One part and one agency that writes it. A shared part has several rows.",
        technical_notes=(
            "`ecfr_agency` follows from the CFR chapters that the eCFR gives each agency. `agency` is a Federal Register "
            "slug from ecfr-agencies or the Title 32 chapter heading, and `agency_is` says whether it is "
            "the same agency, the responsible agency, or the department that writes the chapter. It is empty when "
            "the reviewers found no match."
        ),
        keys="cfr_title cfr_part ecfr_agency",
    ),
    "executive-orders": Table(
        title="Executive orders",
        description=(
            "Executive orders with their titles, dates and presidents, from 1937 on, and whether a later order revoked "
            "or replaced each. Older orders that a government source confirms are included with only their number."
        ),
        row="One executive order.",
        technical_notes=(
            "The National Archives' disposition tables through 1993 and the Federal Register since. `state` is `revoked "
            "or replaced` when their notes say that a later order ended the whole order and none has put it back. "
            "Otherwise it is `not noted as revoked by another executive order`. A proclamation or a law can also end an order, and that is not "
            "covered. The amendment notes for order 11157 supply the signing day for order 11292."
        ),
        keys="executive_order",
    ),
    "executive-order-changes": Table(
        title="Executive orders that changed or ended others",
        description=(
            "Which executive orders amended, extended, revoked, replaced or restored earlier ones, from the notes of the "
            "National Archives and the Federal Register. A change that the notes miss is missing here too."
        ),
        row="One later order and one earlier order that it touched.",
        technical_notes=(
            "`change` is `ended` when the later order revoked or superseded the whole earlier one. It is `restored` "
            "when it put a revoked order back in force, and `changed` for everything else, including a revocation in "
            "part. Notes that name an order missing from executive-orders "
            "are left out."
        ),
        keys="later_order earlier_order",
    ),
    "omb-control-numbers": Table(
        title="Government forms and surveys",
        description=(
            "Every control number that the White House budget office (OMB) had approved or listed for a federal form or "
            "survey, with the agency that runs it. It covers the lists of January 2001 and November 2026."
        ),
        row="One control number.",
        technical_notes=(
            "The inventory of the Office of Information and Regulatory Affairs, joined with its list of 2001. The title, "
            "request, status and date are those of the active request, or else the first by reference. `agency_code` is "
            "that request's. For a number that only the 2001 list has, it is the number's own first four digits, and the "
            "title is empty. Another agency may have taken such a form over."
        ),
        keys="control_number",
    ),
    "omb-agency-codes": Table(
        title="Agency codes in form control numbers",
        description=(
            "The four digits that start a form's control number, with the office each stands for and the matching "
            "Federal Register agency. See `match_basis` for how RefSpec matched each code."
        ),
        row="One agency code.",
        technical_notes=(
            "The code list of the Office of Information and Regulatory Affairs. `agency` is a Federal Register slug, and "
            "`agency_is` says whether it is the same office or the agency responsible for its work. Both are empty "
            "when the code is unused or has no Federal Register match. Those rows also have no `match_basis`."
        ),
        keys="agency_code",
    ),
    "naics": Table(
        "North American Industry Classification System codes",
        "Industry codes and names from the Census Bureau's 2022 U.S. industry classification.",
        "One industry classification code.",
        "The digest identifies the 2022 Census workbook.",
        "code",
    ),
    "naics-hierarchy": Table(
        "Industry code hierarchy",
        "Find the parent and sector for each 2022 industry code.",
        "One industry code and its place in the hierarchy.",
        "RefSpec follows code prefixes and the workbook's printed sector ranges.",
        "code",
    ),
    "psc": Table(
        "Product and Service Codes",
        "Product and Service Codes for federal procurement from the April 2025 manual.",
        "One code active in the pinned workbook.",
        "The workbook retains old rows. The registry reader selects active four-character codes.",
        "code",
    ),
    "fec-codes": Table(
        "Federal Election Commission committee codes",
        "Find codes for committee designations, committee types, political parties, filing frequencies and organization types.",
        "One code within a committee data field.",
        "Three Federal Election Commission documentation pages supply five code lists.",
        "kind code",
    ),
    "usc-titles": Table(
        "Titles of the United States Code",
        "Find the official names of the 53 numbered titles in the United States Code.",
        "One U.S. Code title and its name.",
        "The checkout's title index contains titles 1 through 52 and title 54.",
        "title",
    ),
    "agency-crosswalks": Table(
        "SAM.gov and workforce agency matches",
        "Find the Federal Register agency that RefSpec matched to a SAM.gov or workforce roster entry.",
        "One reviewed roster entry and the agency it matches.",
        "The evidence records the name, codes or other facts used to make each match.",
        "source_key",
    ),
    "fr-topic-entity-links": Table(
        "Federal Register topics matched to agencies and places",
        "Find the agency or place that a Federal Register topic names.",
        "One reviewed topic and its match.",
        "The evidence keeps the target identifier and distinguishes exact and close matches.",
        "topic target_iri",
    ),
    **COUNTY_ROSTER_TABLES,
    **COURTS_NOS_TABLES,
    **RULEMAKING_POSTURE_TABLES,
}
# Tables whose matches were made by models, not by a rule or a publisher.
MODEL_TABLES = {
    "ecfr-agencies",
    "cfr-part-agencies",
    "omb-agency-codes",
    "subject-headings",
    "civic-hub-policy-spine",
    "agency-crosswalks",
    "fr-topic-entity-links",
}
# Everything RefSpec works out from the sources. The rest are records as their source has them.
DERIVED_TABLES = (
    {
        name
        for name in TABLES
        if name.startswith("atlas-") or name in {"agency-anchors", "identifier-definitions", *SCHEMAS}
    }
    | MODEL_TABLES
    | {"naics-hierarchy", PROJECTION, "agency-registry-events"}
)
DERIVED_TABLES |= COURTS_NOS_DERIVED_TABLES | RULEMAKING_POSTURE_DERIVED_TABLES
PRESETS = [
    {
        "id": "epa",
        "title": "Environmental Protection Agency",
        "dataset": PROJECTION,
        "columns": ["source_value", "pref_label", "org", "fr_resource", "relation", "basis"],
        "filters": [{"column": "source_value", "op": "eq", "value": "EPA"}],
        "limit": 5,
    },
    {
        "id": "crosswalks",
        "title": "Vocabulary mappings",
        "dataset": "atlas-relations",
        "columns": ["subject", "predicate", "object", "statement_id"],
        "filters": [{"column": "assertion_kind", "op": "eq", "value": "MappingAssertion"}],
        "limit": 10,
    },
]
LOOKUPS = [
    {"dataset": name, "fields": fields.split(), "cardinality": "one-to-many"}
    for name, fields in [
        (PROJECTION, "source_value"),
        (PROJECTION, "concept_resource"),
        ("agency-projection-unresolved", "source_value"),
        (ORG, "slug"),
        (ORG, "fr_id"),
        ("agency-anchors", "anchor"),
        ("agency-registry-aliases", "name_key"),
        ("agency-registry-bridges", "subject"),
        ("agency-registry-bridges", "object"),
        ("agency-registry-current-successors", "original"),
        ("agency-registry-current-successors", "successor"),
        ("agency-registry-events", "event_id"),
        ("agency-registry-events", "result"),
        ("agency-registry-non-emissions", "item_id"),
        ("agency-registry-components", "resource_iri"),
        ("agency-registry-lcnaf-links", "lcnaf_id"),
        ("agency-registry-fiscal-codes", "holder"),
        ("agency-registry-fiscal-codes", "namespace value"),
        ("agency-registry-fiscal-code-residue", "row_locator"),
        ("atlas-schemes", "scheme"),
        (CONCEPTS, "resource"),
        ("atlas-labels", "resource"),
        ("atlas-relations", "subject"),
        ("atlas-relations", "object"),
        ("identifier-definitions", "name"),
        ("identifier-definitions", "concept"),
        ("usc-oracle-chapters", "title chapter"),
        ("usc-oracle-sections", "title section"),
        ("usc-oracle-subsections", "title section"),
        ("usc-oracle-ranges", "title lo hi"),
        ("usc-oracle-annual-sections", "year title section"),
        ("usc-oracle-annual-ranges", "year title lo hi"),
        ("usc-act-sections", "table3_key"),
        ("usc-popular-names", "name_key"),
        ("laws", "law"),
        ("laws", "table3_key"),
        ("law-code-sections", "law"),
        ("law-code-sections", "title section"),
        ("usc-section-laws", "law"),
        ("usc-section-laws", "title section"),
        ("usc-section-names", "title section"),
        ("usc-section-moves", "former_title former_section"),
        ("usc-section-references", "title section"),
        ("usc-section-references", "cited_title cited_section"),
        ("cfr-parts", "cfr_title cfr_part"),
        ("cfr-part-authorities", "cfr_title cfr_part"),
        ("cfr-part-authorities", "law"),
        ("cfr-part-authorities", "usc_title usc_section"),
        ("cfr-part-authorities", "executive_order"),
        ("cfr-part-citations", "cfr_title cfr_part"),
        ("cfr-part-citations", "cited_title cited_part"),
        ("cfr-subjects", "cfr_title cfr_part"),
        ("cfr-subjects", "topic_resource"),
        ("cfr-subjects", "topic"),
        ("subject-headings", "topic_resource"),
        ("subject-headings", "heading"),
        ("subject-headings", "heading_name"),
        ("civic-hub-policy-spine", "candidate_id"),
        ("civic-hub-policy-spine", "source_resource"),
        ("civic-hub-policy-spine", "target_resource"),
        ("civic-hub-policy-spine", "concept_resource"),
        ("county-succession", "county_fips"),
        ("ecfr-agencies", "ecfr_agency"),
        ("cfr-part-agencies", "cfr_title cfr_part"),
        ("cfr-part-agencies", "agency"),
        ("executive-orders", "executive_order"),
        ("executive-order-changes", "later_order"),
        ("executive-order-changes", "earlier_order"),
        ("omb-control-numbers", "control_number"),
        ("omb-control-numbers", "agency_code"),
        ("omb-agency-codes", "agency_code"),
        ("omb-agency-codes", "agency"),
        ("naics", "code"),
        ("naics-hierarchy", "code"),
        ("naics-hierarchy", "parent_code"),
        ("naics-hierarchy", "sector_code"),
        ("psc", "code"),
        ("fec-codes", "kind code"),
        ("usc-titles", "title"),
        ("agency-crosswalks", "source_key"),
        ("agency-crosswalks", "agency_slug"),
        ("fr-topic-entity-links", "topic target_iri"),
        ("fr-topic-entity-links", "topic_resource"),
        ("fr-topic-entity-links", "target_iri"),
    ]
]
LOOKUPS += COUNTY_ROSTER_LOOKUPS + COURTS_NOS_LOOKUPS + RULEMAKING_POSTURE_LOOKUPS
# DDK uses the first declared key to address a row. Keep law first because some laws lack a Table III key.
IDENTITIES = [
    {
        "dataset": dataset,
        "kind": "key",
        "scope": "dataset_version",
        "meaning": meaning,
        "fields": [{"path": [{"field": field}], "virtual": False, "physicalType": "string"}],
    }
    for dataset, field, meaning in [
        (ORG, "slug", "Unique Federal Register agency slug in this registry version."),
        ("laws", "law", "Address of the law in RefSpec."),
        ("laws", "table3_key", "Unique Table III key when the House identifies the law."),
    ]
]
CONCEPT = {
    (PROJECTION, "source_value"): AGENCY_CODE,
    ("agency-projection-unresolved", "source_value"): AGENCY_CODE,
    (ORG, "slug"): FR_AGENCY,
    # Registry IRIs and Federal Register slugs are different keys.
    (ORG, "resource_iri"): FR_RESOURCE,
    (PROJECTION, "fr_resource"): FR_RESOURCE,
    (PROJECTION, "concept_resource"): ATLAS_RESOURCE,
    ("agency-anchors", "resource_iri"): FR_RESOURCE,
    ("agency-registry-aliases", "fr_resource"): FR_RESOURCE,
    ("agency-registry-bridges", "subject"): FR_RESOURCE,
    ("agency-registry-current-successors", "original"): FR_RESOURCE,
    ("agency-registry-current-successors", "successor"): FR_RESOURCE,
    ("agency-registry-events", "result"): FR_RESOURCE,
    ("agency-registry-non-emissions", "subject"): FR_RESOURCE,
    ("agency-registry-components", "parent"): FR_RESOURCE,
    ("agency-registry-lcnaf-links", "fr_resource"): FR_RESOURCE,
    ("agency-registry-components", "resource_iri"): "urn:refspec:concept:federal-hierarchy-resource",
    ("agency-registry-fiscal-codes", "holder"): "urn:refspec:concept:federal-hierarchy-resource",
    # The source row is stable within this release. Shared accounting codes cannot identify an agency.
    ("agency-registry-fiscal-codes", "row_locator"): "urn:refspec:concept:usaspending-agency-row",
    ("agency-registry-fiscal-code-residue", "row_locator"): "urn:refspec:concept:usaspending-agency-row",
    ("agency-anchors", "anchor"): ANCHOR,
    # Statutory, legislative, regulatory, executive-order, OMB, entity, and atlas concepts (dd-5kt6)
    ("laws", "law"): "urn:ddk:legislative:concept:public-law",
    ("laws", "enacted_on"): "urn:ddk:common:concept:publisher-date-text",
    ("law-code-sections", "law"): "urn:ddk:legislative:concept:public-law",
    ("usc-section-laws", "law"): "urn:ddk:legislative:concept:public-law",
    ("usc-oracle-chapters", "chapter"): "urn:refspec:concept:usc-chapter",
    ("usc-oracle-sections", "section"): "urn:refspec:concept:usc-section",
    ("usc-oracle-annual-sections", "section"): "urn:refspec:concept:usc-section",
    ("usc-oracle-ranges", "lo"): "urn:refspec:concept:usc-section",
    ("usc-oracle-ranges", "hi"): "urn:refspec:concept:usc-section",
    ("usc-oracle-annual-ranges", "lo"): "urn:refspec:concept:usc-section",
    ("usc-oracle-annual-ranges", "hi"): "urn:refspec:concept:usc-section",
    ("usc-oracle-subsections", "sub"): "urn:refspec:concept:usc-subsection",
    ("usc-section-names", "citation"): "urn:refspec:concept:usc-citation",
    ("usc-section-names", "title"): USC_TITLE,
    ("usc-titles", "title"): USC_TITLE,
    ("usc-section-moves", "former_section"): "urn:refspec:concept:usc-former-section",
    ("usc-section-references", "cited_section"): "urn:refspec:concept:usc-cited-section",
    ("usc-popular-names", "table3_key"): "urn:refspec:concept:table3-act-key",
    ("usc-act-sections", "table3_key"): "urn:refspec:concept:table3-act-key",
    ("laws", "table3_key"): "urn:refspec:concept:table3-act-key",
    ("cfr-parts", "citation"): "urn:ddk:regulatory:concept:cfr-reference",
    ("cfr-parts", "resource"): "urn:refspec:concept:cfr-part-resource",
    **{(name, "cfr_title"): CFR_TITLE for name in SCHEMAS if name.startswith("cfr-")},
    **{(name, "cfr_part"): CFR_PART for name in SCHEMAS if name.startswith("cfr-")},
    ("cfr-part-citations", "cited_title"): CFR_TITLE,
    ("cfr-part-citations", "cited_part"): CFR_PART,
    ("cfr-subjects", "topic_resource"): ATLAS_RESOURCE,
    ("subject-headings", "topic_resource"): ATLAS_RESOURCE,
    ("civic-hub-policy-spine", "source_resource"): ATLAS_RESOURCE,
    ("civic-hub-policy-spine", "target_resource"): ATLAS_RESOURCE,
    ("civic-hub-policy-spine", "concept_resource"): ATLAS_RESOURCE,
    ("cfr-subjects", "date"): "urn:ddk:common:concept:publisher-date-text",
    # Both vintages occur here. Never treat every row as a current county.
    ("county-succession", "county_fips"): "urn:refspec:concept:county-succession-code",
    ("cfr-part-authorities", "law"): "urn:ddk:legislative:concept:public-law",
    ("cfr-part-authorities", "executive_order"): ORDER_NUMBER,
    ("cfr-part-agencies", "agency"): FR_AGENCY,
    ("ecfr-agencies", "ecfr_agency"): "urn:refspec:concept:ecfr-agency",
    ("ecfr-agencies", "same_agency"): FR_AGENCY,
    ("executive-orders", "executive_order"): ORDER_NUMBER,
    ("executive-order-changes", "later_order"): ORDER_NUMBER,
    ("executive-order-changes", "earlier_order"): ORDER_NUMBER,
    ("executive-orders", "signed_on"): "urn:ddk:common:concept:publisher-date-text",
    ("omb-control-numbers", "control_number"): "urn:refspec:concept:omb-control-number",
    ("omb-control-numbers", "agency_code"): "urn:ddk:fiscal:concept:omb-agency-code",
    ("omb-agency-codes", "agency_code"): "urn:ddk:fiscal:concept:omb-agency-code",
    ("omb-agency-codes", "agency"): FR_AGENCY,
    ("agency-registry-lcnaf-links", "lcnaf_id"): "urn:ddk:entity:concept:lcnaf-id",
    ("atlas-concepts", "resource"): ATLAS_RESOURCE,
    ("atlas-concepts", "scheme"): "urn:refspec:concept:atlas-scheme",
    ("atlas-schemes", "scheme"): "urn:refspec:concept:atlas-scheme",
    ("atlas-labels", "resource"): ATLAS_RESOURCE,
    ("atlas-relations", "subject"): ATLAS_RESOURCE,
    ("atlas-relations", "object"): ATLAS_RESOURCE,
    ("identifier-definitions", "concept"): "urn:refspec:concept:identifier-concept",
    ("naics", "code"): NAICS_CODE,
    ("naics-hierarchy", "code"): NAICS_CODE,
    ("naics-hierarchy", "parent_code"): NAICS_CODE,
    ("naics-hierarchy", "sector_code"): NAICS_CODE,
    ("psc", "code"): "urn:refspec:concept:product-service-code",
    ("fec-codes", "code"): "urn:refspec:concept:fec-committee-field-code",
    ("agency-crosswalks", "source_key"): "urn:refspec:concept:agency-roster-key",
    ("agency-crosswalks", "agency_slug"): FR_AGENCY,
    ("fr-topic-entity-links", "topic_resource"): ATLAS_RESOURCE,
    ("fr-topic-entity-links", "target_iri"): ATLAS_RESOURCE,
    **COUNTY_ROSTER_CONCEPTS,
    **COURTS_NOS_CONCEPTS,
    **RULEMAKING_POSTURE_CONCEPTS,
}
ATTRIBUTE_CONCEPTS: set[str] = (
    {
        FR_AGENCY,
        CFR_TITLE,
        CFR_PART,
        "urn:ddk:common:concept:publisher-date-text",
        "urn:ddk:fiscal:concept:omb-agency-code",
        "urn:refspec:concept:fec-committee-field-code",
    }
    | COUNTY_ROSTER_ATTRIBUTE_CONCEPTS
    | COURTS_NOS_ATTRIBUTE_CONCEPTS
    | RULEMAKING_POSTURE_ATTRIBUTE_CONCEPTS
)


# The House's tables print these values without explaining them.
LAW_KEY = (
    'The law, by its number: "116-286" is Public Law 116-286. Older laws go by year and chapter, so "1948:758" is '
    "chapter 758 of 1948. The House office uses it to match its list of names to Table III, its table of where laws went."
)
STATUTES = {
    "statutes_at_large_volume": "Volume of the Statutes at Large, the official printing of new laws.",
    "statutes_at_large_page": "Page in that volume.",
}
INDUSTRY_COLUMNS = {
    "label": "Name as printed in the workbook.",
    "edition": "Edition of the publisher's code list.",
    "source_url": "Publisher's address for the source.",
    "source_sha256": "SHA-256 digest of the verified source workbook.",
}
COLUMNS = {
    PROJECTION: {
        "org": "Original agency identifier in the registry. It can come from a different roster.",
        "evidence_records": "Open the row for the review evidence. SQL cannot read this nested field.",
        "concept_resource": "Federal Register match or exact civic pack record for CISA, EIB, MEXICO or MKU. Empty for NSA.",
        "fr_resource": "Federal Register identifier, either directly from org or through one sameEntityAs bridge.",
    },
    "omb-agency-codes": {
        "match_basis": "How the agency match was made. Empty if there is no match.",
    },
    "law-code-sections": {
        "table_status": "House remark or RefSpec’s ‘removed by this law’. Blank says nothing about current status.",
    },
    "civic-hub-policy-spine": {
        "candidate_id": "Unique pair identifier in the December 2026 review.",
        "source_scheme": "Vocabulary that supplied the policy term or organization.",
        "source_resource": "Identifier of the source record in atlas-concepts.",
        "source_label": "Source name as recorded in the review.",
        "relation": "Exact, close, broader or narrower match, read from source to target.",
        "target_scheme": "Vocabulary or agency roster category that supplied the target.",
        "target_resource": "Identifier of the target record in the full Atlas.",
        "concept_resource": "Local topic or agency for search. Empty for Library of Congress headings and OPM codes HW00 and ZP00.",
        "target_label": "Target name as recorded in the review.",
        "match_basis": "The two independent reviewers and the decision that records their method.",
        "eligibility": "Approved for search and discovery.",
    },
    "usc-popular-names": {
        "name": "The name, as the House office prints it.",
        "name_key": "The name in lower case with plain punctuation, for lookups.",
        "content_type": (
            'What the row gives. "cite" gives the law. "short-title-ref" gives the U.S. Code section where the name is '
            'noted. "see" and "renamed" point to another name. "also-known-as" gives only the name.'
        ),
        "table3_key": LAW_KEY + " One law can hold many named acts.",
        "usc_title": "Title of the U.S. Code.",
        "usc_section": 'Section in that title. "note" means a note there, with no section number given.',
        "see_also": "Cross-reference text as printed by the House.",
        "see_also_key": "Matching name_key, or empty when the text does not identify a single listed name.",
        "release_point": "The edition of the U.S. Code this came from, named for the last law it includes.",
        "division": "The lettered part of the law that is this act, when one law holds several.",
        **STATUTES,
    },
    "usc-act-sections": {
        "table3_key": LAW_KEY,
        "act_section": "Section number in the law itself.",
        "usc_title": "Title of the U.S. Code where that section went.",
        "usc_section": 'Section in that title. "nt" means a note under the section.',
        "status": (
            'Empty when the source gives no change. "Rep." is repealed, "Elim." is eliminated, and "Rev. T." means the '
            "title was later rewritten, so the section number is the old one. Other values name an older law or code."
        ),
        **STATUTES,
    },
    "naics": {
        "code": "Census industry code or two-digit sector range.",
        "level": "Classification level identified by the shape of the code.",
        **INDUSTRY_COLUMNS,
    },
    "naics-hierarchy": {
        "code": "Industry code whose position is described.",
        "label": INDUSTRY_COLUMNS["label"],
        "level": "Sector, subsector, industry group, NAICS industry or national industry.",
        "parent_code": "Immediate parent code. Empty for a sector.",
        "sector_code": "Top-level code or sector range.",
        "depth": "Number of parent links to the sector. A sector has depth zero.",
        "edition": INDUSTRY_COLUMNS["edition"],
        "derivation_rule": "Version of the RefSpec rule that follows code prefixes and sector ranges.",
        "source_sha256": INDUSTRY_COLUMNS["source_sha256"],
    },
    "psc": {
        "code": "Four-character federal procurement code.",
        "category": "Level 1 procurement category (or parent category code where Level 1 is absent) as recorded in the April 2025 PSC manual.",
        **INDUSTRY_COLUMNS,
    },
    "fec-codes": {
        "kind": "Committee data field in which this code has meaning.",
        "code": "Code printed by the Federal Election Commission for this field.",
        "label": "Publisher's label for the code.",
        "description": "Publisher's explanation of the code.",
        "source_url": "Federal Election Commission documentation page.",
        "source_sha256": "SHA-256 digest of the captured documentation page.",
    },
    "usc-titles": {"title": "Number of the title in the United States Code.", "label": "Official title name."},
    "agency-crosswalks": {
        "source_key": "Explorer record key for the SAM.gov or workforce agency.",
        "source_name": "Roster entry's name.",
        "agency_name": "Federal Register agency name.",
        "agency_slug": "Federal Register agency key used in the registry.",
        "basis": "Type of evidence that supported the match.",
        "evidence_note": "Reviewer's evidence for this match.",
    },
    "fr-topic-entity-links": {
        "topic": "Stable identifier of the Federal Register topic.",
        "topic_name": "Federal Register topic name.",
        "relation": "Exact or close match, as recorded in the review.",
        "topic_resource": "Atlas resource identifier of the topic.",
        "target_iri": "Atlas resource identifier of the matched agency or place.",
        "target_name": "Name of the matched agency or place.",
        "provenance": "Source and evidence that supported the match.",
    },
    **COUNTY_ROSTER_COLUMNS,
    **COURTS_NOS_COLUMNS,
    **RULEMAKING_POSTURE_COLUMNS,
}


def _peer_dataset_aliases(peer_catalog) -> set[str]:
    if peer_catalog is None:
        return set()
    doc = getattr(peer_catalog, "catalog", peer_catalog)
    if not isinstance(doc, dict):
        return set()
    return {str(ds.get("alias")) for ds in (doc.get("datasets") or ()) if isinstance(ds, dict) and ds.get("alias")}


def _peer_dataset_columns(doc: dict, alias: str) -> set[str]:
    props = (
        doc.get("extensions", {})
        .get("urn:ddk:catalog:assembly", {})
        .get("datasetDefinitions", {})
        .get(alias, {})
        .get("properties", ())
    )
    if isinstance(props, dict):
        return {str(name) for name in props}
    return {str(item["name"]) for item in props if isinstance(item, dict) and item.get("name")}


def spicyentities_target(peer_catalog=None):
    """Select SE2 ``entity-identifiers`` or legacy v1 ``organization-crosswalk`` from the bound peer."""
    if peer_catalog is None:
        return (
            "entity-identifiers",
            "identifier_value",
            {"field": "scheme", "equals": "federal_agencies"},
        )
    doc = getattr(peer_catalog, "catalog", peer_catalog)
    aliases = _peer_dataset_aliases(peer_catalog)
    ei_cols = _peer_dataset_columns(doc, "entity-identifiers") if isinstance(doc, dict) else set()
    if {"identifier_value", "scheme"} <= ei_cols or "organization-crosswalk" not in aliases:
        return (
            "entity-identifiers",
            "identifier_value",
            {"field": "scheme", "equals": "federal_agencies"},
        )
    return ("organization-crosswalk", "agency_id", None)


def relationship(
    source,
    field,
    target,
    key,
    meaning,
    peer=None,
    cardinality="many_to_one",
    target_when=None,
    *,
    source_when=None,
    required=False,
    id_suffix=None,
):
    def endpoint(name, fields):
        return {"dataset": name, "paths": [[{"field": f}] for f in fields.split()]}

    origin = endpoint(source, field)
    if source_when:
        origin["when"] = dict(source_when)
    dest = endpoint(target, key)
    if target_when:
        dest["when"] = dict(target_when)
    if peer:
        dest["catalog"] = peer
    rel_id = f"urn:refspec:rel:{source}:{field.replace(' ', '-')}:{peer or 'local'}:{target}"
    if id_suffix:
        rel_id = f"{rel_id}:{id_suffix}"
    return {
        "id": rel_id,
        "source": origin,
        "target": dest,
        "match": "equal",
        "cardinality": cardinality,
        "nulls": "skip",
        "scope": "version_pair" if peer else "same_release",
        "meaning": meaning,
        "resolution": "required" if required else "unresolved_allowed",
        **({} if required else {"unresolvedReason": "scope_boundary"}),
    }


def relationships(peer_catalogs=None):
    yield from COUNTY_ROSTER_RELATIONSHIPS
    yield from COURTS_NOS_RELATIONSHIPS
    yield from RULEMAKING_POSTURE_RELATIONSHIPS
    for field, meaning in [
        ("code", "Open the published industry code."),
        ("parent_code", "Open the code's immediate parent."),
        ("sector_code", "Open the code's sector."),
    ]:
        yield relationship("naics-hierarchy", field, "naics", "code", meaning)
    yield relationship("usc-section-names", "title", "usc-titles", "title", "Open the title containing this section.")
    yield relationship("agency-crosswalks", "agency_slug", ORG, "slug", "Open the matched Federal Register agency.")
    yield relationship(
        "civic-hub-policy-spine",
        "source_resource",
        CONCEPTS,
        "resource",
        "Open the Congressional, GAO, or lobbying hub term.",
        required=True,
    )
    for source in (PROJECTION, "civic-hub-policy-spine"):
        yield relationship(
            source, "concept_resource", CONCEPTS, "resource", "Open the matching civic record.", required=True
        )
    for field, meaning in [
        ("topic_resource", "Open the Federal Register topic."),
        ("target_iri", "Open the matched entity when this release includes it."),
    ]:
        yield relationship("fr-topic-entity-links", field, CONCEPTS, "resource", meaning)
    for table, field in [
        (ORG, "parent"),
        (PROJECTION, "fr_resource"),
        ("agency-registry-aliases", "fr_resource"),
        ("agency-registry-bridges", "subject"),
        ("agency-registry-current-successors", "original"),
        ("agency-registry-current-successors", "successor"),
        ("agency-registry-events", "result"),
        ("agency-registry-components", "parent"),
        ("agency-registry-lcnaf-links", "fr_resource"),
        ("agency-anchors", "resource_iri"),
        ("agency-registry-non-emissions", "subject"),
    ]:
        yield relationship(
            table, field, ORG, "resource_iri", f"Open the Federal Register organization named by {field}."
        )
    yield relationship(
        ORG,
        "resource_iri",
        "agency-anchors",
        "resource_iri",
        "Find the corresponding witness organization key.",
        cardinality="one_to_many",
    )
    yield relationship(
        "agency-registry-fiscal-codes",
        "holder",
        "agency-registry-bridges",
        "object",
        "Find the Federal Register agency matched to the agency that holds this code. Most agencies here have no match yet.",
        cardinality="many_to_many",
    )
    yield relationship(
        CONCEPTS, "scheme", "atlas-schemes", "scheme", "Open the vocabulary that contains this resource."
    )
    for source, field in [("atlas-labels", "resource"), ("atlas-relations", "subject"), ("atlas-relations", "object")]:
        yield relationship(
            source,
            field,
            CONCEPTS,
            "resource",
            f"Open the {field} in the referenced vocabulary.",
            required=source == "atlas-relations",
        )
    yield relationship(
        CONCEPTS,
        "resource",
        "atlas-labels",
        "resource",
        "Read labels in the available languages.",
        cardinality="one_to_many",
    )
    # Title 10 retains both current and repealed entries for sections 2891 and 2892.
    # Mint `:current` URNs so adding `when` filters never mutates previously published join IDs in place.
    for source in ("usc-oracle-subsections", "usc-oracle-annual-sections", "law-code-sections"):
        yield relationship(
            source,
            "title section",
            "usc-oracle-sections",
            "title section",
            "Find the current entry for this number at release 119-102. A reused number can refer to different text.",
            source_when={"field": "appendix", "equals": False} if source == "usc-oracle-annual-sections" else None,
            target_when={"field": "status", "equals": "current"},
            id_suffix="current",
        )
    # A law can have many names and many sections. Resolve each to the law independently.
    for source, field, target, key, meaning in [
        ("usc-popular-names", "table3_key", "laws", "table3_key", "Open the law that has this name."),
        ("usc-act-sections", "table3_key", "laws", "table3_key", "Open the law that this section belongs to."),
        ("law-code-sections", "law", "laws", "law", "Open the law."),
        ("law-code-sections", "title section", "usc-section-names", "title section", "Open the U.S. Code section."),
        ("usc-section-laws", "law", "laws", "law", "Open the act that the section is part of."),
        ("usc-section-laws", "title section", "usc-section-names", "title section", "Open the U.S. Code section."),
        ("usc-section-moves", "title section", "usc-section-names", "title section", "Open the destination and check its status."),
        ("usc-section-references", "title section", "usc-section-names", "title section", "Open the section that cites."),
        ("usc-section-references", "cited_title cited_section", "usc-section-names", "title section", "Open the cited section."),
        ("cfr-part-authorities", "cfr_title cfr_part", "cfr-parts", "cfr_title cfr_part", "Open the part."),
        ("cfr-part-authorities", "law", "laws", "law", "Open the law that the part rests on."),
        ("cfr-part-authorities", "usc_title usc_section", "usc-section-names", "title section", "Open the section. Filter on basis = 'cited' for direct citations. Other sections can fall inside a cited range."),
        ("cfr-part-authorities", "executive_order", "executive-orders", "executive_order", "Open the executive order that the part rests on."),
        ("executive-order-changes", "later_order", "executive-orders", "executive_order", "Open the later order."),
        ("executive-order-changes", "earlier_order", "executive-orders", "executive_order", "Open the order that was changed or ended."),
        ("omb-control-numbers", "agency_code", "omb-agency-codes", "agency_code", "Open the agency that runs the form."),
        ("omb-agency-codes", "agency", ORG, "slug", "Open the Federal Register agency for this code."),
        ("cfr-part-citations", "cfr_title cfr_part", "cfr-parts", "cfr_title cfr_part", "Open the part that cites."),
        ("cfr-part-citations", "cited_title cited_part", "cfr-parts", "cfr_title cfr_part", "Open the cited part."),
        ("cfr-subjects", "cfr_title cfr_part", "cfr-parts", "cfr_title cfr_part", "Open the part named in the rule."),
        ("cfr-subjects", "topic_resource", CONCEPTS, "resource", "Open the Federal Register topic listed in the rule."),
        ("subject-headings", "topic_resource", CONCEPTS, "resource", "Open the Federal Register topic."),
        ("cfr-part-agencies", "cfr_title cfr_part", "cfr-parts", "cfr_title cfr_part", "Open the part."),
        ("cfr-part-agencies", "ecfr_agency", "ecfr-agencies", "ecfr_agency", "Open the agency as the eCFR lists it."),
        ("cfr-part-agencies", "agency", ORG, "slug", "Open the Federal Register agency that the reviewers matched."),
        ("ecfr-agencies", "same_agency", ORG, "slug", "Open the same agency in the Federal Register's list."),
        ("ecfr-agencies", "belongs_to", ORG, "slug", "Open the agency that this office is part of."),
        ("ecfr-agencies", "parent", "ecfr-agencies", "ecfr_agency", "Open the parent agency in the eCFR's list."),
        ("cfr-parts", "resource", CONCEPTS, "resource", "Open the part in the subject index. Parts newer than the index have no match."),
    ]:  # fmt: skip
        # A slug finds one organization, but the declared key of that table is its identifier.
        yield relationship(
            source, field, target, key, meaning, cardinality="many_to_many" if target == ORG else "many_to_one",
            required=source in {"usc-section-moves", "usc-section-references"},
        )
    for peer in ("spicygov", "spicyregs"):
        yield relationship(
            PROJECTION,
            "source_value",
            "agency-stats",
            "agency_code",
            "Inspect docket, comment and document counts by Regulations.gov code.",
            peer,
        )
    se_target, se_key, se_when = spicyentities_target(peer_catalogs.get("spicyentities") if peer_catalogs else None)
    yield relationship(
        ORG,
        "slug",
        se_target,
        se_key,
        "Look up the organization by Federal Register slug in SpicyEntities.",
        "spicyentities",
        "many_to_many",
        target_when=se_when,
    )
    yield relationship(
        "agency-anchors",
        "anchor",
        "organizations",
        "anchor",
        "Find Congressional Tech witness organizations with this Federal Register anchor.",
        "congressional-tech",
        "one_to_many",
    )


def annotate(prop, field):
    prop["required"] = not field.nullable
    if pa.types.is_struct(field.type):
        for sub, child in zip(prop["properties"], field.type, strict=True):
            annotate(sub, child)
    elif pa.types.is_list(field.type):
        annotate(prop["items"], field.type.value_field)
    else:
        prop["physicalType"] = str(field.type)


# ODCS usage and limitations describe what readers can do with this release.
# The reviewed publisher records remain the authority for redistribution.
AGENCY_SCOPE = (
    "Registry 1.9 covers selected rosters. The underlying U.S. agency records are public domain under 17 U.S.C. § 105. "
    "Credit Formspec Labs LLC under CC BY 4.0 for RefSpec crosswalks and annotations."
)
CODE_SCOPE = "This U.S. Code snapshot ends at 119-102. Its federal source is public domain under 17 U.S.C. § 105."
ANNUAL_SCOPE = "Annual editions cover 1994–2024. Changes between editions may be missing."
ATLAS_SCOPE = "The civic pack covers selected vocabularies. Check each publisher’s terms before redistribution."
GUIDANCE = {
    PROJECTION: (
        "Join Regulations.gov codes to civic records using concept_resource.",
        AGENCY_SCOPE + " The NSA code names two different agencies across rosters.",
    ),
    "agency-projection-unresolved": (
        "Check why a code lacks a reviewed match.",
        "An unmatched code can still name a real agency.",
    ),
    ORG: ("Look up a Federal Register agency by slug or numeric ID.", AGENCY_SCOPE),
    "agency-registry-aliases": (
        "Search other agency names within their recorded scope.",
        "An alias may apply to only one roster or period.",
    ),
    "agency-registry-bridges": ("Follow approved identities across agency rosters.", AGENCY_SCOPE),
    "agency-registry-current-successors": (
        "Trace which agencies took over an agency’s duties.",
        "A split can produce several successors. Keep historical IDs distinct.",
    ),
    "agency-registry-events": (
        "Trace changes by effective date and check the evidence for each date.",
        "One event may span several rows. The review date can differ from the effective date.",
    ),
    "agency-registry-non-emissions": (
        "Check why a proposed link was withheld.",
        "Some decisions are pending. These rows cannot establish identity.",
    ),
    "agency-registry-components": (
        "Find CISA and its parent department.",
        "Only CISA is covered. Its parent has a separate identity.",
    ),
    "agency-registry-lcnaf-links": (
        "Find an agency’s Library of Congress authority record.",
        "The review covered a selected batch. Check the separate terms for Wikidata identifiers.",
    ),
    "agency-registry-fiscal-codes": (
        "Trace an agency code to its USAspending source row.",
        "Agencies can share accounting codes. Confirm the holder and namespace.",
    ),
    "agency-registry-fiscal-code-residue": (
        "Investigate fiscal codes left out of the agency matches.",
        "These source rows lack an accepted assignment.",
    ),
    "agency-anchors": (
        "Join congressional organization records by anchor.",
        "An anchor refers to one Federal Register ID, even after succession.",
    ),
    "atlas-schemes": ("Identify the list that supplied a concept.", ATLAS_SCOPE),
    CONCEPTS: ("Join labels and relationships by resource ID within the release.", ATLAS_SCOPE),
    "atlas-labels": (
        "Search names by language and role, then follow the resource ID.",
        ATLAS_SCOPE + " Different records can share a label.",
    ),
    "atlas-relations": (
        "Traverse subject and object IDs. Filter by assertion_kind to separate inferred links.",
        ATLAS_SCOPE
        + " A release or statement date may supply the start. Missing bounds are unknown. Count each related pair once.",
    ),
    "identifier-definitions": (
        "Validate identifier formats using the full definition.",
        "A valid format cannot establish that an identifier was issued. Credit Formspec Labs LLC under CC BY 4.0.",
    ),
    "usc-act-sections": (
        "Follow a Table III classification to a Code section.",
        "Classifications end at 119-73, earlier than the popular names index.",
    ),
    "usc-popular-names": (
        "Match see_also_key to name_key, then follow table3_key to the law.",
        (
            CODE_SCOPE + " A name can refer to part of a law. A typo, a list of names or a Code citation can leave "
            "see_also_key empty. The original see_also text remains."
        ),
    ),
    "usc-oracle-chapters": ("Check a chapter number within its title.", CODE_SCOPE),
    "usc-oracle-sections": (
        "Check a section number and its status within a title.",
        CODE_SCOPE + " Congress can reuse a section number.",
    ),
    "usc-oracle-subsections": ("Check a subsection path within a section.", CODE_SCOPE + " Appendices are excluded."),
    "usc-oracle-ranges": (
        "Check the printed bounds and status of a section range.",
        CODE_SCOPE + " A range can include repealed sections.",
    ),
    "usc-oracle-annual-sections": ("Check a section by title, year and appendix flag.", ANNUAL_SCOPE),
    "usc-oracle-annual-ranges": ("Compare printed section ranges across editions.", ANNUAL_SCOPE),
    "laws": (
        "Find the law behind a classification or citation.",
        "Coverage before 1957 depends on House tables. Some names reflect model review.",
    ),
    "law-code-sections": (
        "Trace a law to the sections it affected.",
        "A placement can be historical. Check the table status and current Code.",
    ),
    "usc-section-laws": (
        "Trace a section to the first law in its source credit.",
        "Positive-law titles and Revised Statutes sections are excluded. Some names reflect model review.",
    ),
    "usc-section-names": (
        "Find a section heading and check its status.",
        "Annual editions can supply former numbers without headings. A number can have multiple headings.",
    ),
    "usc-section-moves": (
        "Follow a former section number for the year cited.",
        (
            "Reused numbers and splits can lead to several destinations. Keep now_at even when title and section "
            "are empty. Ten historical destinations appear only in repealed ranges at 119-102."
        ),
    ),
    "usc-section-references": (
        "Follow marked citations between Code sections.",
        (
            "Unmarked citations and editors’ notes are excluded. At 119-102, 149 citations point to 114 historical "
            "numbers absent from usc-oracle-sections. They match annual editions in usc-section-names with state "
            "'gone'. A citation does not establish that the section is still in force."
        ),
    ),
    "cfr-parts": (
        "Locate a regulatory part by title, part and edition.",
        "Retired parts may show the last known edition. Check state before relying on a heading.",
    ),
    "cfr-part-authorities": (
        "Trace a part’s authority note and check the citation basis.",
        "Part-level authority may apply to only some sections. Range and page matches are inferred.",
    ),
    "cfr-part-citations": (
        "Follow references to other parts in authority notes.",
        "Rule text and title 3 page citations are excluded.",
    ),
    "cfr-subjects": (
        "Find final rules that supply missing subject assignments.",
        "Coverage is limited to 72 parts absent from the subject index.",
    ),
    "subject-headings": (
        "Find Library of Congress headings related to a Federal Register topic.",
        "AI reviewers matched selected topics. Broader and narrower links are directional.",
    ),
    "civic-hub-policy-spine": (
        "Use these links for search and discovery only. Follow concept_resource within the civic pack.",
        "AI-reviewed matches do not establish identity. Library headings and OPM codes HW00 and ZP00 require the full Atlas.",
    ),
    "county-succession": (
        "Trace a retired county code through its dated changes.",
        "Effective dates and recording dates can differ. Splits can yield several successors.",
    ),
    "ecfr-agencies": (
        "Find the office that writes rules and check the match basis.",
        "AI reviewers distinguished the same office from its parent. Registry approval is separate.",
    ),
    "cfr-part-agencies": (
        "Find writers for a part in force.",
        "Several agencies can share a part. Federal Register links include model matches and chapter-based decisions.",
    ),
    "executive-orders": (
        "Look up an order by number and compare signing and publication dates in the source.",
        "Only numbers are available before 1937. Coverage runs through December 2026. Laws and proclamations can also end orders.",
    ),
    "executive-order-changes": (
        "Trace later orders that changed or ended an earlier one.",
        "Only actions documented in the captured order notes are included. Partial revocations count as changes.",
    ),
    "omb-control-numbers": (
        "Look up an information collection and its latest captured request.",
        "The January 2001 and November 2026 inventories cannot establish current approval.",
    ),
    "omb-agency-codes": (
        "Identify the office behind a control number’s first four digits.",
        "Some codes lack matches. A model match can identify the responsible agency instead of the office itself.",
    ),
    "naics": (
        "Look up an industry by its code.",
        "Coverage follows the 2022 U.S. classification. Codes can change across editions.",
    ),
    "naics-hierarchy": (
        "Group industries by parent or sector.",
        "RefSpec derives links from 2022 code prefixes and printed sector ranges.",
    ),
    "psc": (
        "Classify purchases by product or service code.",
        "Only codes active in the April 2025 manual are included.",
    ),
    "fec-codes": (
        "Decode a committee field using both kind and code.",
        "Only five code lists are covered. Some codes lack a published description.",
    ),
    "usc-titles": ("Look up the name of a numbered Code title.", "The index covers titles 1–52 and 54."),
    "agency-crosswalks": (
        "Find candidate Federal Register matches and inspect the supporting evidence.",
        "AI reviewers proposed these links. Check the evidence before treating a match as an identity.",
    ),
    "fr-topic-entity-links": (
        "Find candidate agencies and places for Federal Register topics.",
        "These AI-reviewed links include close matches. Place targets require the full Atlas.",
    ),
    "us-states": (
        "Look up state and territory codes for geographic joins.",
        "Some jurisdictions have no entries in the county roster.",
    ),
    "us-counties": (
        "Join county records by geographic code.",
        "The 2022 roster covers active counties and equivalents in 56 survey jurisdictions.",
    ),
    "courtlistener-courts": (
        "Look up courts by case-sensitive CourtListener ID.",
        "This snapshot has missing fields. CourtListener has no explicit dataset reuse license on record.",
    ),
    "nature-of-suit-authorities": (
        "Find citations printed for each nature-of-suit code.",
        "Only explicit citations on form JS-044 are included. Repeated citations within a field count once.",
    ),
    RULEMAKING_POSTURE: (
        "Filter sub_office_name IS NULL for the org-level default (or match posture_id/agency_code for sub-office overrides such as dos-ddtc), then check collector_type, oira_posture, cra_exempt, submit_target_kind, and portal_url before displaying comment counts or OIRA logs.",
        AGENCY_SCOPE
        + " EO 14215 (Feb. 18, 2025) affects independent agencies historically excluded under EO 12866 § 3(b). "
        "Treasury/IRS tax rules reflect the 2018 -> June 2023 -> July 2025 Treasury–OMB MOA timeline. "
        "Verify each notice's ADDRESSES section.",
    ),
}


def table_spec(name, path, key):
    parquet = pq.ParquetFile(path)
    schema = parquet.schema_arrow
    wording = TABLES[name]
    usage, limitations = GUIDANCE[name]
    keys = wording.keys.split()
    key_sets = [keys] if keys else []
    if name == ORG:
        key_sets.append(["slug"])
    if name == "laws":
        key_sets.append(["table3_key"])
    # A move's interval and destination can be open. Enforce uniqueness including
    # nulls without declaring a non-null primary key or merging unplaced text.
    if name == "usc-section-moves":
        key_sets.append(["former_title", "former_section", "first_year", "last_year", "now_at"])
    for fields in key_sets:
        columns = parquet.read(columns=fields)
        if name == "laws" and fields == ["table3_key"]:
            columns = columns.drop_null()  # Relationships skip laws with no Table III key.
        optional = {"first_year", "now_at"} if name == "usc-section-moves" else set()
        if (
            any(columns[field].null_count for field in fields if field not in optional)
            or columns.group_by(fields).aggregate([]).num_rows != columns.num_rows
        ):
            raise ValueError(f"Missing or repeated key in {name}: {fields}")
    props = pyarrow_schema_to_odcs(schema, pa)
    for prop, field in zip(props, schema, strict=True):
        annotate(prop, field)
        if text := COLUMNS.get(name, {}).get(field.name):
            prop["description"] = text
        if name == "county-succession" and field.name == "events":
            prop["description"] = (
                "Change history for this county, displayed as a nested JSON array in the row. "
                "Each event keeps the original and replacement codes, dates and Census sources together. "
                "Use county_fips for lookups."
            )
        if field.name in keys:
            prop.update(primaryKey=True, primaryKeyPosition=keys.index(field.name) + 1)
        if iri := CONCEPT.get((name, field.name)):
            prop["customProperties"] = [
                {"vendor": "ddk", "property": "concept", "value": iri},
                {
                    "vendor": "ddk",
                    "property": "conceptKind",
                    "value": "attribute" if iri in ATTRIBUTE_CONCEPTS else "identifier",
                },
            ]
    contract = {
        "apiVersion": "v3.2.0",
        "kind": "DataContract",
        "id": f"urn:refspec:odcs:{name}",
        "name": wording.title,
        # FEC v1 requires strings even when the publisher gives no explanation.
        "version": "2.0.0" if name == "fec-codes" and schema.field("description").nullable else "1.0.0",
        "status": "active",
        "domain": "RefSpec",
        "description": {"purpose": wording.description, "usage": usage, "limitations": limitations},
        **({"tags": [LINKING_TAG]} if name in LINKING_TABLES else {}),
        "schema": [
            {
                "id": name,
                "name": name,
                "logicalType": "object",
                "properties": props,
                "businessName": wording.title,
                "description": wording.description,
                "dataGranularityDescription": wording.row,
                "customProperties": [
                    {"vendor": "refspec", "property": "technicalNotes", "value": wording.technical_notes}
                ],
            }
        ],
    }
    member = dp.ExternalParquetObjectSpec(
        name, key, digest(path), path.stat().st_size, parquet.metadata.num_rows, url=f"{BASE}/{key}"
    )
    derived = name in DERIVED_TABLES
    return dp.ExternalTableSpec(
        name,
        contract,
        (member,),
        title=wording.title,
        description=wording.description,
        row_meaning=wording.row,
        role="derived" if derived else "source_record",
        origin="model" if name in MODEL_TABLES else "rule" if derived else "publisher",
    )


LAWS = [
    {
        "name": "Office of the Law Revision Counsel, U.S. House of Representatives",
        "url": "https://uscode.house.gov/",
    },
    {"name": "U.S. Government Publishing Office (GovInfo)", "url": "https://www.govinfo.gov/"},
]
REGULATIONS = [{"name": "Office of the Federal Register (eCFR)", "url": "https://www.ecfr.gov/"}]
ORDERS = [
    {"name": "National Archives", "url": "https://www.archives.gov/federal-register/executive-orders/disposition"},
    {
        "name": "Office of the Federal Register",
        "url": "https://www.federalregister.gov/presidential-documents/executive-orders",
    },
]
FORMS = [{"name": "Office of Information and Regulatory Affairs", "url": "https://www.reginfo.gov/public/do/PRAXML"}]
PUBLISHERS = {
    "subject": [
        {"name": "Office of the Federal Register (topics)", "url": "https://www.federalregister.gov/topics"},
        {"name": "Library of Congress (Subject Headings)", "url": "https://id.loc.gov/authorities/subjects.html"},
    ],
    "cfr": REGULATIONS,
    "ecfr": REGULATIONS,
    "executive": ORDERS,
    "omb": FORMS,
    "law": LAWS,
    "laws": LAWS,
    "usc": LAWS,
    "county": [
        {
            "name": "U.S. Census Bureau",
            "url": "https://www.census.gov/programs-surveys/geography/technical-documentation/county-changes.html",
        },
    ],
    "naics": [{"name": "U.S. Census Bureau (NAICS)", "url": "https://www.census.gov/naics/"}],
    "psc": [
        {
            "name": "General Services Administration (Product and Service Codes)",
            "url": "https://www.acquisition.gov/psc-manual/all",
        }
    ],
    "fec-codes": [
        {
            "name": "Federal Election Commission",
            "url": "https://www.fec.gov/campaign-finance-data/committee-master-file-description/",
        }
    ],
    "usc-titles": [LAWS[0]],
    **COUNTY_ROSTER_PUBLISHERS,
    **COURTS_NOS_PUBLISHERS,
    **RULEMAKING_POSTURE_PUBLISHERS,
}
RULES = [
    {"name": "Office of the Federal Register (final rules)", "url": "https://www.federalregister.gov/documents/current"}
]
REFSPEC = {"name": "Formspec Labs LLC (RefSpec)", "url": "https://github.com/Formspec-Labs/RefSpec"}
REGISTER_AGENCIES = {
    "name": "Office of the Federal Register (agency list)",
    "url": "https://www.federalregister.gov/agencies",
}
GOVINFO = {"name": "U.S. Government Publishing Office (GovInfo)", "url": "https://www.govinfo.gov/"}
REGULATIONS_GOV = {"name": "Regulations.gov (agency list)", "url": "https://api.regulations.gov/v4/agencies"}
FEDERAL_HIERARCHY = {
    "name": "General Services Administration (SAM.gov Federal Hierarchy)",
    "url": "https://open.gsa.gov/api/fh-public-api/",
}
ECFR_AGENCIES = {"name": "Office of the Federal Register (eCFR agency list)", "url": "https://www.ecfr.gov/agencies"}
OPM = {
    "name": "Office of Personnel Management (workforce codes)",
    "url": "https://data.opm.gov/data-standards/ehri-data-standards",
}
USASPENDING = {"name": "USAspending.gov, U.S. Treasury", "url": "https://www.usaspending.gov/"}
CONGRESS_CRS = {
    "name": "Library of Congress and Congressional Research Service (Congress.gov)",
    "url": "https://www.congress.gov/help/field-values",
}
GAO = {"name": "Government Accountability Office", "url": "https://www.gao.gov/"}
LDA = {"name": "U.S. Congress lobbying disclosures (LDA.gov)", "url": "https://lda.gov/"}
ROSTERS = [REGISTER_AGENCIES, FEDERAL_HIERARCHY, OPM, ECFR_AGENCIES, REGULATIONS_GOV]
PUBLISHERS.update(
    {
        "naics-hierarchy": [*PUBLISHERS["naics"], REFSPEC],
        "agency-crosswalks": [FEDERAL_HIERARCHY, OPM, REGISTER_AGENCIES, REFSPEC],
        "civic-hub-policy-spine": [
            CONGRESS_CRS,
            *PUBLISHERS["subject"],
            GAO,
            LDA,
            REGISTER_AGENCIES,
            FEDERAL_HIERARCHY,
            ECFR_AGENCIES,
            OPM,
            REFSPEC,
        ],
        "fr-topic-entity-links": [
            {"name": "Office of the Federal Register (topics)", "url": "https://www.federalregister.gov/topics"},
            REGISTER_AGENCIES,
            {
                "name": "Publications Office of the European Union (EuroVoc)",
                "url": "https://op.europa.eu/en/web/eu-vocabularies/eurovoc",
            },
            {"name": "National Library of Medicine (MeSH)", "url": "https://www.nlm.nih.gov/mesh/meshhome.html"},
            REFSPEC,
        ],
    }
)
# Where each agency table's facts come from, read from the code and the
# reviewed files in plans/ that build it. A table missing here fails the build.
AGENCY_SOURCES = {
    "agency-projection": ROSTERS,
    "agency-projection-unresolved": ROSTERS,
    "agency-registry-aliases": [REGISTER_AGENCIES, GOVINFO],
    "agency-registry-bridges": [*ROSTERS, GOVINFO],
    "agency-registry-current-successors": [REGISTER_AGENCIES, GOVINFO],
    "agency-registry-events": [REGISTER_AGENCIES, GOVINFO],
    "agency-registry-non-emissions": ROSTERS,
    "agency-registry-components": [FEDERAL_HIERARCHY, REGISTER_AGENCIES],
    "agency-registry-lcnaf-links": [
        REGISTER_AGENCIES,
        {"name": "Library of Congress (Name Authority File)", "url": "https://id.loc.gov/authorities/names.html"},
        {"name": "Wikidata (Library of Congress identifiers)", "url": "https://www.wikidata.org/wiki/Property:P244"},
    ],
    "agency-registry-fiscal-codes": [USASPENDING, FEDERAL_HIERARCHY],
    "agency-registry-fiscal-code-residue": [USASPENDING, FEDERAL_HIERARCHY],
    "agency-anchors": [REGISTER_AGENCIES],
    ORG: [REGISTER_AGENCIES, REGULATIONS_GOV],
}
# The publishers of the vocabularies that US_CIVIC_CORE_SCHEMES and
# us_civic_pack.SCHEME_LABELS select. The atlas tables hold no others.
VOCABULARY_SOURCES = [
    CONGRESS_CRS,
    *LAWS,
    {"name": "Office of the Federal Register", "url": "https://www.federalregister.gov/"},
    *REGULATIONS,
    GAO,
    {
        "name": "Office of Management and Budget (Circular A-11)",
        "url": "https://www.whitehouse.gov/omb/information-resources/guidance/circulars/",
    },
    {"name": "Bureau of the Fiscal Service, U.S. Treasury", "url": "https://fiscal.treasury.gov/accounting/"},
    USASPENDING,
    {
        "name": "General Services Administration (SAM.gov Assistance Listings)",
        "url": "https://open.gsa.gov/api/assistance-listings-api/",
    },
    {"name": "Office of Information and Regulatory Affairs (Unified Agenda)", "url": "https://www.reginfo.gov/"},
    {"name": "Federal Energy Regulatory Commission (eLibrary)", "url": "https://www.ferc.gov/"},
    LDA,
    {"name": "Administrative Office of the U.S. Courts", "url": "https://www.uscourts.gov/"},
    {"name": "Oversight.gov", "url": "https://www.oversight.gov/"},
    {"name": "Free Law Project (CourtListener)", "url": "https://www.courtlistener.com/help/api/jurisdictions/"},
]
MATCHED_BY_MODELS = {
    "summary": "AI reviewers matched the eCFR's agencies to the Federal Register's.",
    "details": "Two Claude models answered independently. RefSpec added the Federal Acquisition Regulation attribution after review. See match_basis for each decision.",
}
MATCHED_BY_ONE = {
    "summary": "An AI model matched the codes to the Federal Register's agencies.",
    "details": "One Claude model made the initial matches by name. See match_basis for corrections. No person approved each match.",
}

MATCHED_HEADINGS = {
    "summary": "AI reviewers matched the Federal Register's topics to the Library's headings.",
    "details": (
        "Anthropic Claude and OpenAI GPT reviewed the pairs independently. RefSpec admitted pairs only where the "
        "reviewers agreed across providers under the REF-092 v2 rules. No person approved each match. See match_basis."
    ),
}
CAUTIONS = {
    **COURTS_NOS_CAUTIONS,
    **RULEMAKING_POSTURE_CAUTIONS,
    "omb-agency-codes": MATCHED_BY_ONE,
    "subject-headings": MATCHED_HEADINGS,
    "civic-hub-policy-spine": {
        "summary": "Independent AI reviewers matched these records for search.",
        "details": (
            "OpenAI (gpt-6.2-sol) and Google (Gemini Neon High) reviewed the pairs without seeing each other's "
            "answers. The rkaf:searchOnly designation limits the links to search and discovery. No person approved "
            "each match. RefSpec withheld four links in the Animals conflict under SKOS rule S46 and excluded "
            "congressional committees and geographic entities from agency links."
        ),
    },
    "agency-crosswalks": {
        "summary": "AI reviewers matched SAM.gov and federal workforce entries to Federal Register agencies.",
        "details": "Use basis and evidence_note to review each match before using it as an agency identifier.",
    },
    "fr-topic-entity-links": {
        "summary": "AI reviewers matched Federal Register topics to agencies and places.",
        "details": "The civic catalog includes the agency targets. EuroVoc and MeSH place targets remain in the evidence for use with the full Atlas.",
    },
    "usc-section-laws": {
        "summary": "Some act names in this table were checked or dropped by a Claude model, not verified one by one by a person.",
        "details": (
            "82 act names in research/evidence/law-names-and-house-rules-2026-12-29/names.tsv "
            "(13 whole-law names and 69 part- or section-range names) were checked by a Claude model against "
            "short-title notes, and 51 whole-law index names that appear to name only one title were dropped "
            "without individual verification. All other names come from the "
            "Code's own short titles or the House's index of popular names."
        ),
    },
    "laws": {
        "summary": "RefSpec uses 13 Claude-checked whole-law names and drops 51 index names without individual verification.",
        "details": (
            "The 13 overrides in research/evidence/law-names-and-house-rules-2026-12-29/names.tsv did not receive "
            "individual human review. The 51 blank entries flag House index names that may cover only one title. "
            "For those laws, RefSpec uses a unique whole-law short title from the U.S. Code when available. "
            "Otherwise it shows the law number or chapter."
        ),
    },
}


def _source_record(spec: dp.ExternalTableSpec) -> dict:
    name = spec.table_name
    record = {"target": dataset_target(spec)}
    caution = CAUTIONS.get(name, MATCHED_BY_MODELS if name in MODEL_TABLES else None)
    cautions = {"cautions": caution if isinstance(caution, list) else [caution]} if caution else {}
    if name in COURTS_NOS_TERMS or name in RULEMAKING_POSTURE_TERMS:
        terms = COURTS_NOS_TERMS[name] if name in COURTS_NOS_TERMS else RULEMAKING_POSTURE_TERMS[name]
        return {
            **record,
            "publishers": PUBLISHERS[name],
            "terms": terms,
            **cautions,
            **({"unknowns": COURTS_NOS_UNKNOWNS[name]} if name in COURTS_NOS_UNKNOWNS else {}),
        }
    if name in PUBLISHERS and (name not in SCHEMAS or name == "civic-hub-policy-spine"):
        return {**record, "publishers": PUBLISHERS[name], **cautions}
    if name in SCHEMAS:
        publishers = RULES if name == "cfr-subjects" else PUBLISHERS[name.partition("-")[0]]
        record["publishers"] = [*publishers, REFSPEC]
        record.update(cautions)
    elif name.startswith("usc-"):
        record["publishers"] = [LAWS[0]]
    elif name.startswith("agency-"):
        record["publishers"] = [*AGENCY_SOURCES[name], REFSPEC]
    elif name == "identifier-definitions":
        record["publishers"] = [REFSPEC]
    else:
        record["publishers"] = [
            *VOCABULARY_SOURCES,
            REFSPEC | {"name": "Formspec Labs LLC (RefSpec US Civic Core Vocabulary Pack)"},
        ]
    return record


def discovery_extension(tables: list[dp.ExternalTableSpec], *, root: Path = ROOT, require_all: bool = False) -> dict:
    discovery = apply_review(
        [_source_record(spec) for spec in tables],
        root=root,
        require_all=require_all,
    )
    # D36 covers the full Atlas. Scope its examples to the selected civic pack,
    # retaining the review hold, both scopes, links and the packaging-only grant.
    for record in discovery["records"]:
        if record["target"]["definition"]["object"] in {"atlas-schemes", CONCEPTS, "atlas-labels", "atlas-relations"}:
            hold, upstream, packaging = record["terms"]
            record["terms"] = [
                hold,
                upstream
                | {
                    "label": "Check each vocabulary’s reuse terms. Free Law Project has not stated "
                    "reuse terms for the CourtListener courts in this pack."
                },
                packaging,
            ]
            record["cautions"] = [
                {
                    "summary": "Check each vocabulary before redistribution.",
                    "details": "Use the scheme and source release to identify the publisher. "
                    "RefSpec’s CC BY license covers its packaging and original metadata only.",
                }
            ]
            record["unknowns"] = [
                *COURTS_NOS_UNKNOWNS["courtlistener-courts"],
                {
                    "fact": "Redistribution clearance",
                    "reason": "Check each scheme and release with its publisher. "
                    "The CourtListener courts have no explicit dataset reuse license.",
                },
            ]
    return discovery


def discovery_record(spec: dp.ExternalTableSpec) -> dict:
    return discovery_extension([spec])["records"][0]


def build(cache: Path, out: Path, prior=None, expected=None, *, civic_sources_dir: Path | None = None):
    bound = peers(cache / "peers")
    imports = {
        alias: {"id": pin["id"], "audience": "public", "lockSha256": pin["lockSha256"]} for alias, pin in PEERS.items()
    }
    tables, paths, by_name = [], {}, {}
    for name, path, key in inputs(cache / "release", out / "data", civic_sources_dir=civic_sources_dir):
        tables.append(table_spec(name, path, key))
        paths[key] = path
        by_name[name] = path
    if {t.table_name for t in tables} != TABLES.keys():
        raise ValueError("Incomplete RefSpec table inventory")
    concepts = set(pq.read_table(by_name[CONCEPTS], columns=["resource"])["resource"].to_pylist())
    for name, fields in (
        ("civic-hub-policy-spine", ["source_resource", "concept_resource"]),
        (PROJECTION, ["concept_resource"]),
    ):
        links = pq.read_table(by_name[name], columns=fields)
        for field in fields:
            values = links[field].drop_null() if field == "concept_resource" else links[field]
            if missing := set(values.to_pylist()) - concepts:
                raise ValueError(
                    f"{name}.{field} has {len(missing)} unresolved values in "
                    f"atlas-concepts.resource, including {min(map(repr, missing))}"
                )
    validate_related(pq.read_table(by_name["atlas-relations"], columns=["subject", "predicate", "object"]))
    destination = dp.RemoteDestination(
        owned_prefix="s3://spicy-regs",
        release_prefix=f"{PREFIX}/releases",
        pointer_key=f"{PREFIX}/current.json",
        properties={"public_base_url": BASE, "bucket": "spicy-regs"},
    )
    discovery = discovery_extension(tables, require_all=True)
    bundle = dp.build_external_generation_bundle(
        dataset="refspec",
        catalog_id=CATALOG,
        project_id=PROJECT["id"],
        version=PROJECT["version"],
        authority="urn:refspec",
        tables=tables,
        destination=destination,
        output_dir=out / "catalog",
        bundle_dir=out / "bundle",
        expected_prior_release_id=prior,
        expected_pointer=expected,
        observed_at="2026-12-31T12:57:15Z",
        user_agent=AGENT,
        local_parquet_paths=paths,
        imports=imports,
        peer_catalogs=bound,
        identities=IDENTITIES,
        relationships=list(relationships(peer_catalogs=bound)),
        extensions={
            dp.LOOKUP_KEYS_EXT: LOOKUPS,
            PUBLISHER_DISCOVERY_EXT: discovery,
        },
        read_presets=PRESETS,
        synthesize_iceberg=False,
    )
    check_disclosure(bundle.catalog_dir, discovery)
    return bundle, paths
