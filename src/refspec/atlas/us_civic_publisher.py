"""Current publisher navigation for retained civic vocabulary records."""

POPULAR_NAMES_SCHEME = "urn:ref:atlas-resource-scheme:usc-popular-names"
POPULAR_NAMES_CAPTURE = "https://uscode.house.gov/popularnames/popularnames.htm"
_POPULAR_NAMES_PAGE = "https://uscode.house.gov/popularnames/popularnames.html"

# These are the House's actual element IDs, checked against the headings and
# citations on the 119-149 page. Other entries use the publisher's index.
_POPULAR_NAME_ANCHORS = {
    "Building Chips in America Act of 2023": "BuildingChipsinAmericaActof2023",
    "CHIPS Act of 2022": "CHIPSActof2022",
    "CHIPS and Science Act of 2022": "CHIPSandScienceActof2022",
    "Law Enforcement Availability Pay Act of 1994": "LawEnforcementAvailabilityPayActof1994",
    "Law Enforcement Pay Equity Act of 2000": "LawEnforcementPayEquityActof2000",
}


def civic_publisher_url(scheme: str, label: str, source_record: str | None) -> str | None:
    """Open a verified House entry when mapped, or the current publisher index."""
    if scheme != POPULAR_NAMES_SCHEME or source_record != POPULAR_NAMES_CAPTURE:
        return None
    anchor = _POPULAR_NAME_ANCHORS.get(label)
    return f"{_POPULAR_NAMES_PAGE}#{anchor}" if anchor else _POPULAR_NAMES_PAGE
