"""Reader wording for Agency Registry View 1.9. Keep event dates, parties and citations intact."""

# Regulations.gov names the National Security Agency. Federal Register 369
# uses the same initials for the National Shipping Authority (issue 44).
CONFLICTING_CODE = ("NSA", "urn:ref:federal-register-agency:369")

# The registry records reviewers' deliberations alongside the public evidence.
# Key by event and, for splits, by recipient. Dates can refer to different steps.
_DATE_BASIS = {
    "event:fr108": "The 1996 law took effect on this date. The agency took its present name in 2003.",
    "event:fr200": (
        "The new name took effect in the heading of 7 CFR chapter II on June 24, 2026 (91 FR 37779). "
        "The department had already started publishing under the new name. "
        "RefSpec could not retrieve the department’s reorganization plan to confirm its date."
    ),
    "event:fr306": (
        "The Federal Register gives October 1, 1996 for the transfer (61 FR 57890). "
        "The U.S. Government Manual gives September 30."
    ),
    "event:fr407+fr440": (
        "Congress enacted the Balanced Budget Act on this date. Section 4022(c)(2) directed the Comptroller "
        "General to close both commissions. The records here give no separate date for the closures."
    ),
    "event:fr488": "Treasury’s notice gives October 28, 1998 as the date the board closed (63 FR 57236).",
    "event:fr489": (
        "The office transferred its duties on July 21, 2011. Treasury gives October 19, 2011 as the date "
        "it closed, 90 days later (82 FR 47083)."
    ),
    "event:fr510": (
        "Section 1301 of the 1998 restructuring law set October 1, 1999 as the deadline. "
        "The reorganization plan could have set an earlier date."
    ),
    "event:fr575+fr576": (
        "Secretary’s Order 3451 took effect when signed. Section 5 let both bureaus keep operating "
        "during the transition, which the Federal Register still described as ongoing (91 FR 73616)."
    ),
}

_REASONING = {
    ("event:fr108", "344"): (
        "The Defense Mapping Agency joined the National Imagery and Mapping Agency in 1996. "
        "Congress renamed it the National Geospatial-Intelligence Agency in 2003."
    ),
    ("event:fr200", "625"): (
        "The Department of Agriculture renamed the Food and Nutrition Service. The administration "
        "continued the same rulemaking (0584-AE82) and kept the same form code (0584)."
    ),
    ("event:fr488", "497"): (
        "The Homeowners Protection Act of 1998 abolished the board and transferred its duties for "
        "the Resolution Funding Corporation to the Secretary of the Treasury."
    ),
    ("event:fr489", "188"): (
        "The Dodd-Frank Act transferred oversight of savings and loan holding companies to the "
        "Federal Reserve Board of Governors."
    ),
    ("event:fr510", "41"): (
        "The Broadcasting Board of Governors kept responsibility for international broadcasting, "
        "including the International Broadcasting Bureau."
    ),
    ("event:fr510", "476"): (
        "The 1998 restructuring law abolished the U.S. Information Agency and transferred its remaining "
        "functions to the Secretary of State."
    ),
    ("event:fr564", "409"): (
        "Congress renamed the Postal Rate Commission in 2006. The Federal Register lists the Postal "
        "Regulatory Commission as its successor, but the two entries overlap and may describe the same agency."
    ),
}


def public_event(event):
    """Return the published explanation without changing the source row or its review evidence."""
    key = event["event_id"]
    recipient = event["result"].rsplit(":", 1)[-1]
    return event | {
        "date_basis": _DATE_BASIS.get(key, event["date_basis"]),
        "reasoning": _REASONING.get((key, recipient), event["reasoning"]),
    }
