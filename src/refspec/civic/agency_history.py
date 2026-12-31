"""Reader wording for Agency Registry View 1.9. Keep event dates, parties and citations intact."""

# Regulations.gov names the National Security Agency. Federal Register 369
# uses the same initials for the National Shipping Authority (issue 44).
CONFLICTING_CODE = ("NSA", "urn:ref:federal-register-agency:369")

# The registry records reviewers' deliberations alongside the public evidence.
# A date may mark enactment, a transfer, a deadline or the end of a transition.
_DATE_BASIS = {
    "event:fr108": "The National Imagery and Mapping Agency Act of 1996 took effect on this date (110 Stat. 2677).",
    "event:fr150": "The name change took effect on the date of the Commerce Department’s order.",
    "event:fr175": (
        "Section 1311(a) of the Housing and Economic Recovery Act closed the board one year after the law "
        "passed on July 30, 2008. The U.S. Government Manual gives the date the law passed."
    ),
    "event:fr198": "The rule gave the heading and references in 7 CFR chapter II a separate effective date (63 FR 9721).",
    "event:fr200": (
        "The heading of 7 CFR chapter II changed on June 24, 2026 (91 FR 37779). The Federal Register lists "
        "no filings under the old name after June 1 and shows the new name from June 15. RefSpec could not "
        "access Agriculture’s reorganization plan (SM 1078-015) to confirm when it took effect."
    ),
    "event:fr232": "The delegation rule and reorganization plan give this date for both the transfer and the closure.",
    "event:fr259": "The Federal Register dates the change to the publication of rule E8-27525 (73 FR 70716).",
    "event:fr289": "The Federal Register gives this date for Secretary’s Order 3302 (75 FR 61051).",
    "event:fr306": (
        "The Federal Register dates the transfer under Secretary’s Order 3202 to October 1, 1996 (61 FR 57890). "
        "The U.S. Government Manual gives September 30."
    ),
    "event:fr31": "The note under 22 U.S.C. § 6511 gives this date for the agency’s closure.",
    "event:fr320": "Section 401(c) of Public Law 111-340 transferred staff and assets when the law took effect.",
    "event:fr404": "The Secretary of Labor’s Order 1-2003 took effect when the Federal Register published it.",
    "event:fr407+fr440": (
        "Congress enacted the Balanced Budget Act of 1997 on this date (111 Stat. 251). Section 4022(c)(2) "
        "directed the Comptroller General to close both commissions. The records give no separate closure date."
    ),
    "event:fr451": (
        "The Norman Y. Mineta Research and Special Programs Improvement Act became law on this date "
        "(Public Law 108-426, 118 Stat. 2423)."
    ),
    "event:fr452": "The Federal Deposit Insurance Corporation dates the transfer to the closure on December 31, 1995.",
    "event:fr457": "The Federal Register gives this effective date for the new name (61 FR 2899).",
    "event:fr488": (
        "Section 14(a) allowed three months from enactment on July 29, 1998. Treasury’s notice gives "
        "October 28, 1998 as the date the board closed (63 FR 57236)."
    ),
    "event:fr489": (
        "The office transferred its duties on July 21, 2011 under section 311(a) of the Dodd-Frank Act. "
        "Section 313 closed the office 90 days later, on October 19, 2011 (82 FR 47083)."
    ),
    "event:fr510": (
        "Section 1301 of the Foreign Affairs Reform and Restructuring Act of 1998 set October 1, 1999 "
        "as the deadline. The reorganization plan under section 1601 could have set an earlier date."
    ),
    "event:fr543": "Section 2 of the ICC Termination Act of 1995 set this effective date.",
    "event:fr557": (
        "Proclamation 6662 took effect on this date (59 FR 16507). The U.S. Government Manual incorrectly "
        "cites volume 57."
    ),
    "event:fr559": (
        "The Secretary announced the name on June 14, 2001 (66 FR 39450) and signed the order on June 29. "
        "The order gave no separate effective date."
    ),
    "event:fr564": (
        "The Postal Accountability and Enhancement Act became law on this date. Section 604 gave no separate "
        "date for the name change. Section 603(d)(1) applies only to appropriations."
    ),
    "event:fr568": "The rule dates the division of the bureau to October 1, 2011 (76 FR 64432).",
    "event:fr575+fr576": (
        "Under section 10, Secretary’s Order 3451 took effect when signed on July 10, 2026. Section 5 let both "
        "bureaus keep operating during the transition, which the Federal Register still described as ongoing "
        "(91 FR 73616)."
    ),
    "event:fr85": "The transfer took effect under section 7511 of Public Law 110-246 (74 FR 55537).",
    "event:fr96": (
        "The revised reorganization plan took effect on March 1, 2003 (68 FR 51868). Section 4 of the Homeland "
        "Security Act set a separate date for the law itself, 60 days after enactment."
    ),
}

# Some events divide one office's work among several recipients. For a merger,
# the two rows name the same recipient and each retains its own functions_taken.
_REASONING = {
    ("event:fr108", "344"): (
        "The Defense Mapping Agency joined the National Imagery and Mapping Agency in 1996. "
        "Congress renamed it the National Geospatial-Intelligence Agency in 2003 (117 Stat. 1568)."
    ),
    ("event:fr150", "241"): "Commerce renamed the Bureau of Export Administration the Bureau of Industry and Security.",
    ("event:fr175", "174"): "The Federal Housing Finance Agency took over the Federal Housing Finance Board’s work.",
    ("event:fr198", "200"): "Agriculture renamed the Food and Consumer Service the Food and Nutrition Service.",
    ("event:fr200", "625"): (
        "Agriculture renamed the Food and Nutrition Service the Food and Nutrition Administration. It continued "
        "the same rulemaking (0584-AE82, docket FNS-2022-0007) and kept the same form code (0584)."
    ),
    ("event:fr232", "499"): (
        "Section 451 of the Homeland Security Act created the Bureau of Citizenship and Immigration Services "
        "to handle immigration benefits."
    ),
    ("event:fr232", "501"): (
        "Section 441 of the Homeland Security Act and subsection (b) of the plan moved the Border Patrol "
        "and inspections to Customs and Border Protection."
    ),
    ("event:fr232", "503"): (
        "Section 441 of the Homeland Security Act and subsection (a) of the plan assigned investigations, "
        "detention, removal and intelligence to Immigration and Customs Enforcement (68 FR 51868)."
    ),
    (
        "event:fr259",
        "603",
    ): "Treasury renamed its Office of International Investment the Office of Investment Security.",
    ("event:fr289", "568"): (
        "Interior renamed the Minerals Management Service the Bureau of Ocean Energy Management, Regulation "
        "and Enforcement. The U.S. Government Manual also records the change (December 31, 2025, page 65, entry 830)."
    ),
    (
        "event:fr306",
        "212",
    ): "The National Biological Service became the Geological Survey’s Biological Resources Division.",
    ("event:fr31", "476"): "The Secretary of State took over the work of the Arms Control and Disarmament Agency.",
    ("event:fr320", "591"): (
        "The Museum and Library Services Act of 2010 transferred the work of the National Commission on Libraries "
        "and Information Science to the Institute of Museum and Library Services."
    ),
    ("event:fr404", "131"): (
        "Labor renamed the Pension and Welfare Benefits Administration the Employee Benefits Security Administration. "
        "The regulations adopted the new name on April 3, 2003."
    ),
    ("event:fr407+fr440", "284"): (
        "The Physician Payment Review Commission and the Prospective Payment Assessment Commission transferred "
        "their staff, assets and funds to the Medicare Payment Advisory Commission."
    ),
    (
        "event:fr451",
        "408",
    ): "The Pipeline and Hazardous Materials Safety Administration took over safety responsibilities.",
    ("event:fr451", "450"): "The Research and Innovative Technology Administration took over the research programs.",
    ("event:fr452", "164"): (
        "The Federal Deposit Insurance Corporation took over as conservator or receiver for the affected "
        "institutions and managed the fund that received the Resolution Trust Corporation’s assets."
    ),
    (
        "event:fr457",
        "458",
    ): "Agriculture shortened the Rural Housing and Community Development Service’s name to Rural Housing Service.",
    ("event:fr488", "497"): (
        "The Homeowners Protection Act of 1998 abolished the board and transferred its duties for "
        "the Resolution Funding Corporation to the Secretary of the Treasury."
    ),
    (
        "event:fr489",
        "164",
    ): "The Federal Deposit Insurance Corporation took over supervision of state savings associations.",
    (
        "event:fr489",
        "188",
    ): "The Federal Reserve Board of Governors took over supervision of savings and loan holding companies.",
    (
        "event:fr489",
        "573",
    ): "The Consumer Financial Protection Bureau took over the office’s consumer protection duties.",
    ("event:fr489", "80"): "The Comptroller of the Currency took over supervision of federal savings associations.",
    ("event:fr510", "41"): (
        "The Broadcasting Board of Governors kept responsibility for international broadcasting, including the "
        "International Broadcasting Bureau. The Board had overseen this work under the 1994 International Broadcasting Act."
    ),
    ("event:fr510", "476"): (
        "The 1998 restructuring law abolished the U.S. Information Agency and transferred its remaining "
        "functions to the Secretary of State."
    ),
    ("event:fr543", "481"): (
        "Congress abolished the Interstate Commerce Commission and created the Surface Transportation Board "
        "to carry on the remaining economic regulation."
    ),
    ("event:fr543", "492"): (
        "The Secretary of Transportation took responsibility for motor carriers and consumer protection. "
        "Section 203(b) transferred the staff and assets for that work."
    ),
    ("event:fr557", "91"): "The Corporation for National and Community Service took over ACTION’s work.",
    ("event:fr559", "45"): (
        "The Secretary of Health and Human Services renamed the Health Care Financing Administration "
        "the Centers for Medicare & Medicaid Services."
    ),
    ("event:fr564", "409"): (
        "Congress renamed the Postal Rate Commission in 2006. The Federal Register calls the Postal Regulatory "
        "Commission its successor but lists some earlier documents under the new name. Its two entries may "
        "describe the same commission."
    ),
    (
        "event:fr568",
        "575",
    ): "The Bureau of Ocean Energy Management took over offshore resource management (30 CFR chapter V).",
    (
        "event:fr568",
        "576",
    ): "The Bureau of Safety and Environmental Enforcement took over field operations and enforcement (30 CFR chapter II).",
    ("event:fr575+fr576", "627"): (
        "Secretary’s Order 3451 combined the offshore management and enforcement duties of both bureaus "
        "in the Marine Minerals Administration. During the review period after July 10, the Bureau of Ocean Energy "
        "Management published 15 documents and the Bureau of Safety and Environmental Enforcement published 12."
    ),
    ("event:fr85", "350"): (
        "The National Institute of Food and Agriculture took over the programs of the Cooperative State Research, "
        "Education, and Extension Service."
    ),
    ("event:fr96", "501"): (
        "Section 403(1) of the Homeland Security Act moved the Customs Service to Homeland Security. Subsection (b) "
        "of the plan assigned inspections to Customs and Border Protection (68 FR 51868). Section 412 kept "
        "authority over customs revenue with Treasury."
    ),
    ("event:fr96", "503"): (
        "Subsection (a) of the plan moved customs investigations to Immigration and Customs Enforcement "
        "(68 FR 51868). Treasury retained authority over customs revenue under section 412 of the Homeland Security Act."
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
