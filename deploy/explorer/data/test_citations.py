"""What a regulation's authority note and a Code section's own text cite."""

import re

import duckdb
import pytest
from build import Sources
from cfr import PARTS, in_force, read_rows
from extra import (
    BY_PAGE,
    MISPRINT,
    cited_orders,
    closed_up,
    code_lists,
    in_run,
    normalize_authority_text,
    note_only_usc,
    read_authorities,
    read_orders,
    read_reused,
)
from pages import Pages
from read import REFERENCES, ROOT, Records, in_quotes, read_code_sections, read_laws, read_references

from refspec.registry.cfr_authority_notes import Citation, note_body, read_note_citations
from refspec.registry.citation_grammar import parse_authority_citation
from refspec.registry.usc_section_oracle import UscSectionOracle, normalize_section

# The pattern that `cited_orders` replaced, kept to compare the two.
OLD_ORDER = re.compile(r"\b(?:E\.\s?O\.?|Executive Orders?\.?|EO)\s*(?:Nos?\.\s*)?(\d{1,2},\d{3}|\d{4,5})(?!\d)")


def old_orders(text):
    return {number.replace(",", "") for number in OLD_ORDER.findall(text)}


@pytest.fixture(scope="module")
def notes():
    return {f"{r['title']}-{r['part']}": closed_up(r["authority"]) for r in read_rows(PARTS) if r["authority"]}


@pytest.fixture(scope="module")
def pages():
    return Pages.read()


@pytest.fixture(scope="module")
def links():
    """Every link from an authority note or a Code section, as address -> kind -> address -> sources."""
    db, records, sources = duckdb.connect(), Records(), Sources()
    read_code_sections(db, records, read_laws(db, records))
    read_references(db, records, sources)
    read_orders(records, sources)
    read_authorities(records, sources)
    names, said = {index: key for key, index in records.keys.items()}, list(sources)
    found = {}
    for a, b, out, back, source in records.edges + records.explorer_edges:
        for here, there, kind in ((a, b, out), (b, a, back)):
            found.setdefault(names[here], {}).setdefault(kind, {}).setdefault(names[there], []).append(said[source])
    return found


def test_a_number_that_went_to_another_law_is_not_linked(links):
    # 32 CFR 655 cites 10 U.S.C. 3013 for the Secretary of the Army. Since 2021 that section is on technical data.
    for part, told in read_reused().items():
        leads = {there for kind in ("authority", "spans") for there in links.get(f"cfr/{part}", {}).get(kind, {})}
        for numbers, _ in told:
            assert leads.isdisjoint(f"usc/{number.replace(':', '-')}" for number in numbers), part
    # The acquisition rules mean the section of today.
    assert "usc/10-3016" in links["cfr/48-1"]["authority"]


def test_the_shared_reader_finds_every_order_the_old_pattern_did(notes):
    changed = {}
    for part, note in notes.items():
        old, new = old_orders(note), cited_orders(note)
        if old != new:
            changed[part] = (sorted(old - new), sorted(new - old))
    assert changed == {
        "5-9301": ([], ["12600", "13392"]),  # "Exec. Order 12600"
        "22-64": ([], ["12048"]),  # "Executive Orders 11034 and 12048"
        "34-84": ([], ["12549", "12689"]),  # "E.O.s 12549 and 12689"
        "45-32": ([], ["12988", "13808"]),  # "E.O. 12866, 12988, 13808"
    }


@pytest.mark.parametrize(
    ("note", "orders"),
    [
        ("E.O. 11246, 3 CFR, 1964-1965 Comp., p. 339", {"11246"}),
        ("Executive Order. 12,600, 52 FR 23781", {"12600"}),
        ("E.O. 10530, 19 FR 2709, 1954-1958 Comp.", {"10530"}),
        ("EO 1311, 42 U.S.C. 1302", {"1311"}),
        ("GEO 12345; sec. 12345; Secretary's Order 12-71", set()),
        ("E.O. 123456", set()),
        ("E.O. 12,60", set()),
        ("E.O. 12600-1", {"12600"}),
    ],
)
def test_an_order_is_read_only_from_its_own_number(note, orders):
    assert cited_orders(note) == orders


@pytest.mark.parametrize(
    ("volume", "page", "law"),
    [
        (80, 379, "89-554"),  # Inside the law that enacted title 5
        (63, 390, "1949:288"),  # Section 205(c) of the Federal Property and Administrative Services Act of 1949
        (49, 1967, "1936:831"),  # The first page of the Oklahoma Indian Welfare Act
        (60, 237, None),  # Another act ends on the first page of the Administrative Procedure Act
        (80, 5, None),  # Three laws begin here
        (69, 666, None),  # One act ends here and the next begins
        (100, 3400, "99-603"),  # Begins at 3359, with House placements on 3394 and 3403.
        (84, 1742, None),  # Table III puts 91-560 section 2 inside 91-605.
        (84, 2086, None),  # A reorganization plan, printed after the laws
        (12, 1, None),
    ],
)
def test_a_page_stands_for_a_law_only_when_no_other_could_be_on_it(pages, volume, page, law):
    assert pages.law(volume, page) == law


def test_the_two_lists_of_pages_agree(pages):
    agree = differ = 0
    for volume in pages.starts:
        for key, held in pages.acts.get(volume, {}).items():
            for page in held:
                here, _, first = pages.around(volume, page)
                if len(here) == 1 and not first and min(held) < page < max(held):
                    agree, differ = agree + (here == [key]), differ + (here != [key])
    assert agree > 20_000
    assert differ < agree / 200


def test_a_misprinted_law_number_is_set_right_only_when_its_page_settles_it(pages, notes):
    meant = {(part, *pair) for part, note in notes.items() for pair in pages.cited(note)[1].items()}
    assert meant == {
        ("8-103", "112-45", "112-54"),
        ("12-615", "103-399", "100-399"),
        ("12-628", "103-399", "100-399"),
        ("17-145", "98-502", "93-502"),
        ("22-1503", "95-533", "96-533"),
        ("25-124", "103-402", "103-412"),
        ("29-1625", "99-502", "99-592"),
        ("49-303", "105-159", "106-159"),
        ("49-575", "104-414", "106-414"),
    }


@pytest.mark.parametrize(
    "note",
    [
        "Pub. L. 89-80, 79 Stat. 254",  # The last page of 89-80, where 89-81 begins
        "Pub. L. 110-279, 122 Stat. 2602",  # Off by two pages, where the law before begins
        "Pub. L. 90-247, 88 Stat. 559",  # The page of a law that changed it
        "Pub. L. 101-649, 104 Stat. 4878",  # A misprinted page
        "Pub. L. 111-203, 124 Stat. 1326",
        "86 Stat. 815, Pub. L. 92-500",  # The page before the law begins, where another one does
    ],
)
def test_a_law_number_beside_a_page_that_does_not_fit_adds_no_link(pages, note):
    assert pages.cited(note) == (set(), {})


def test_a_note_leads_to_the_law_on_the_page_it_cites(links):
    [[kind, how, _]] = links["cfr/48-1413"]["authority"]["law/1949-ch288"]
    assert (kind, how) == ("rule", BY_PAGE)
    laws = links["cfr/17-145"]["authority"]
    assert "law/98-502" not in laws
    assert laws["law/93-502"][0][1] == MISPRINT
    # A law named by number needs no rule.
    assert {kind for kind, *_ in links["cfr/10-430"]["authority"]["usc/42-6291"]} == {"stated"}


def test_a_regulation_leads_to_the_parts_its_note_cites(links):
    assert "cfr/28-14" in links["cfr/10-1014"]["cites"]
    assert "cfr/10-1014" in links["cfr/28-14"]["citedby"]
    # "3 CFR 142" is a page in a volume of orders.
    assert not any(key.startswith("cfr/3-") for key in links["cfr/18-1"].get("cites", ()))
    assert all(here not in kinds.get("cites", ()) for here, kinds in links.items())
    count = sum(
        key.startswith("cfr/")
        for here, kinds in links.items()
        if here.startswith("cfr/")
        for key in kinds.get("cites", ())
    )
    # "7 CFR 2.22, 2.80, and 371.3." The shared reader now follows the last part too.
    assert {"cfr/7-2", "cfr/7-371"} <= links["cfr/7-300"]["cites"].keys()
    assert count == 1064


def test_a_section_leads_to_the_sections_its_text_cites(links):
    assert "usc/42-12133" in links["usc/2-1331"]["cites"]
    assert sum(any(s[0] == "stated" for s in sources) for sources in links["usc/5-552"]["citedby"].values()) == 362
    held = duckdb.sql(
        f"SELECT count(*), count(DISTINCT (title, section, to_title, to_section)) FROM {in_quotes(REFERENCES)}"
    )
    assert held.fetchone() == (60_452, 60_452)
    count = sum(len(kinds.get("cites", ())) for here, kinds in links.items() if here.startswith("usc/"))
    assert count == 59_922


# Original title, note and continuation checks, independent of production changes.
CODE = re.compile(r"\b(\d+)\s*(?:App\.?\s*)?U\.?\s?S\.?\s?C\b", re.IGNORECASE)
ASIDE = re.compile(r"\((?![^()]*U\.?\s?S\.?\s?C)[^()]*\)", re.IGNORECASE)
ELSEWHERE = re.compile(
    r"\bPub\b|Public|\bStat\.|\bFR\b|\bF\.\s?R|\bCFR|Order|\bE\.\s?O|\bL\.|\bsecs?\.|\bsections?\b|\bAct\b|Plan|Title|\bparts?\b|D\.C|Appendix",
    re.IGNORECASE,
)
LEADING_SEC = re.compile(r"\.?\s*(?:secs?\.|sections?)\s+", re.IGNORECASE)
ACT_SECTION_CLAUSE = re.compile(r"\bsecs?\.", re.IGNORECASE)
TRAILING_ACT_SEC = re.compile(r"(^\.?\s*\d+[A-Za-z0-9-]*\s*),\s*(?:and\s+)?\d+[A-Za-z]*\s*,\s*$")
PAREN_NOTE = re.compile(r"\(\s*notes?\s*\)", re.IGNORECASE)


def old_notes(text):
    """U.S.C. identities cited only as a note (e.g. "28 U.S.C. 2461 note", "42 U.S.C. 1320d-2(note)")."""
    body = PAREN_NOTE.sub(" note", note_body(text))
    cited, noted = set(), set()
    for parsed in parse_authority_citation(body):
        if parsed.authority_type != "usc" or parsed.usc_title is None:
            continue
        section = normalize_section(parsed.usc_section)
        if not section:
            continue
        ident = f"{int(parsed.usc_title)}{'A' if parsed.usc_appendix else ''}:{section}"
        (noted if parsed.usc_note else cited).add(ident)
    return noted - cited


def old_lists(text):
    """Title -> the runs of section numbers printed right after it. A run ends where the note turns to anything else.

    Without this, a page of the Statutes at Large, a Secretary's Order such as 9-83 or a section of an act
    reads as a section of the last title named.
    """
    text = ASIDE.sub(" ", text)
    heads = list(CODE.finditer(text))
    ends = [head.start() for head in heads[1:]] + [len(text)]
    runs = {}
    for head, end in zip(heads, ends, strict=False):
        run = text[head.end() : end]
        # Allow a leading section keyword immediately after "U.S.C." (e.g. "31 U.S.C. Sec. 1111" in 5 CFR 1320).
        lead = LEADING_SEC.match(run)
        turn = ELSEWHERE.search(run, lead.end() if lead else 0)
        piece = run[: turn.start()] if turn else run
        # Drop interleaved act section numbers before the next U.S.C. head or Pub. L. inside a "secs." clause (17 CFR 240).
        clause_start = max(text.rfind(";", 0, head.start()) + 1, text.rfind("Section ", 0, head.start()), 0)
        at_next = (not turn and end < len(text)) or (
            turn is not None and bool(re.match(r"Pub(?:lic|\b)", run[turn.start() :], re.IGNORECASE))
        )
        if at_next and ACT_SECTION_CLAUSE.search(text[clause_start : head.start()]):
            piece = TRAILING_ACT_SEC.sub(r"\1", piece)
        runs.setdefault(head[1], []).append(piece)
    return runs


def old_in_run(citation, runs):
    title, _, section = citation.identity.partition(":")
    word = re.compile(rf"(?<![\w.-]){re.escape(section)}(?!\w)", re.IGNORECASE)
    return any(word.search(run) for run in runs.get(title.rstrip("A"), ()))


def test_all_note_only_hosts_stay_out_of_named_authorities(links):
    blocked = set()
    for row in in_force():
        part = f"cfr/{row['title']}-{row['part']}"
        text = normalize_authority_text(row["authority"])
        for identity in old_notes(text):
            blocked.add((part, identity))
            assert "usc/" + identity.replace(":", "-") not in links.get(part, {}).get("authority", {}), (part, identity)
    assert len(blocked) == 399
    assert ("cfr/39-233", "28:2461") in blocked


def test_the_only_changes_to_which_sections_are_in_the_list():
    oracle = UscSectionOracle.from_repository(ROOT)
    changed = {}
    for row in in_force():
        text = normalize_authority_text(row["authority"])
        old, new = old_lists(text), code_lists(text)
        if old == new:
            continue
        for cite in read_note_citations(text, oracle=oracle):
            if cite.family == "usc" and old_in_run(cite, old) != in_run(cite, new):
                key = f"{row['title']}-{row['part']}", in_run(cite, new)
                changed.setdefault(key, set()).add(cite.identity)
    assert changed == {
        ("14-121", False): {"49:42301"},  # Only the note preceding this section.
        ("14-121", True): {f"49:{s}" for s in ["44101", "44705", "44709", "44713", "44716", "44722", "44729", "46105"]},
        ("19-54", True): {"19:1623", "19:1624"},
        ("19-141", False): {"19:4"},  # The tariff schedule's U.S. Notes 3 and 4.
        ("22-51", True): {
            f"22:{s}" for s in ["214a", "217a", "218", "2651a", "2671", "2705", "2714", "2714a", "2721", "3926"]
        },
        ("39-230", True): {"5A:3"},
        # Sections of the Investment Company Act, each printed before its own place in the Code, 15 U.S.C. 80a-19 and 80a-37.
        ("17-270", False): {"15:19", "15:38"},
        # The same with sections of Pub. L. 110-53, which are in title 6 under other numbers.
        ("49-1500", False): {"6:1501", "6:1517", "6:1534"},
        ("49-1503", False): {"6:1501", "6:1517", "6:1534"},
        ("49-1570", False): {
            f"6:{s}" for s in ["1405", "1408", "1413", "1414", "1501", "1512", "1517", "1522", "1531", "1534"]
        },
        ("49-1580", False): {"6:1512", "6:1517"},
        ("49-1582", False): {"6:1405", "6:1408"},
        ("49-1584", False): {"6:1531", "6:1534"},
        ("49-386", False): {f"49:{s}" for s in ["51", "131", "145", "311", "313", "315"]},
    }


@pytest.mark.parametrize(
    ("part", "rejected", "retained"),
    [
        ("12-611", "12:412", "12:2071"),  # Section 412 of a public law, not the Farm Credit Act list.
        ("39-233", "28:108", "39:3017"),  # Secs. 106 and 108 of PL 106-168.
        ("12-338", "42:1003", "42:3608"),  # 12 CFR parts 1002, 1003.
    ],
)
def test_false_continuations_stay_rejected(links, notes, part, rejected, retained):
    authority = links["cfr/" + part]["authority"]
    assert "usc/" + rejected.replace(":", "-") not in authority
    assert "usc/" + retained.replace(":", "-") in authority
    for text in (notes[part], notes[part].replace("; ", ";  "), notes[part].replace("U.S.C.", "USC")):
        cite = Citation("usc", rejected)
        assert not old_in_run(cite, old_lists(text)) and not in_run(cite, code_lists(text))


def test_resuming_after_a_credit_does_not_admit_its_pages_or_sections(links):
    passport = links["cfr/22-51"]["authority"]
    assert "usc/22-214" in passport
    assert {
        f"usc/22-{s}" for s in ["214a", "217a", "218", "2651a", "2671", "2705", "2714", "2714a", "2721", "3926"]
    } <= passport.keys()
    assert not {"usc/22-236", "usc/22-1536", "usc/22-1501a-430"} & passport.keys()
    assert "usc/49-44101" in links["cfr/14-121"]["authority"]
    assert "usc/49-42301" not in links["cfr/14-121"]["authority"]
    assert "usc/12-1608" not in links["cfr/12-615"]["authority"]


def test_glued_note_is_not_a_section_but_a_second_explicit_citation_is(links):
    assert note_only_usc("40 U.S.C. 486nt") == {"40:486"}
    assert "usc/40-486" not in links["cfr/20-368"].get("authority", {})
    assert "usc/33-1251" not in links["cfr/40-7"]["authority"]
    assert "usc/49-40101" in links["cfr/14-243"]["authority"]


def test_chapters_and_appendices_do_not_borrow_main_text_section_numbers(links):
    for part, title, wrong in [
        ("14-200", "49", "401"),
        ("45-507", "50", "2001"),
        ("5-1900", "40", "106"),
        ("32-243", "10", "931"),
        ("32-635", "10", "47"),
        ("5-251", "5", "7"),
    ]:
        found = links["cfr/" + part]
        assert "usc-title/" + title in found["cites"]
        assert f"usc/{title}-{wrong}" not in found.get("authority", {})
    assert "law/112-81" in links["cfr/32-243"]["authority"]
    assert "law/113-291" in links["cfr/32-114"]["authority"]
    assert "usc/49-51" not in links["cfr/49-386"]["authority"]


def test_before_congress_85_the_house_identifies_the_chapter(links):
    assert "law/1950-ch188" in links["cfr/7-624"]["authority"]  # P.L. 81-516, no page in this note
    assert "law/1906-ch3060" in links["cfr/18-1312"]["authority"]
    assert "law/1948-ch826" in links["cfr/45-507"]["authority"]
    assert "law/1938-ch30" not in links["cfr/7-630"]["authority"]
    assert "law/1951-ch321" not in links["cfr/45-51"].get("authority", {})


def test_complete_house_ranges_are_weaker_than_direct_citations_and_never_guessed(links):
    # references.parquet has 16:396d -> 16:461-467 and 2:1311 -> 42:12112-121.
    source = links["usc/16-396d"]
    # The House also separately marks 461. Its direct link wins.
    assert "usc/16-461" in source["cites"] and "usc/16-461" not in source["spans"]
    assert {"usc/16-462", "usc/16-464", "usc/16-467"} <= source["spans"].keys()
    assert links["usc/16-464"]["citedby"]["usc/16-396d"][0][0] == "rule"
    assert "usc/16-396d" not in links["usc/16-464"].get("spanned", ())
    assert "usc/16-464" not in source.get("cites", ())
    assert "usc/42-2000e-2" in links["usc/2-1311"]["cites"]
    assert not links["usc/2-1311"].get("spans")
    assert not links["usc/15-637"].get("spans")  # 31:3801-381 is also incomplete.
