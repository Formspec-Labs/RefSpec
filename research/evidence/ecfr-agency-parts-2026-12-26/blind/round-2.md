# Which Federal Register agency stands behind these rules?

`rows.txt` gives entries from the eCFR's agency list, each with the CFR headings that hold its
rules. `agencies.txt` is the whole Federal Register agency list, numbered. Some entries are real
agencies, some are offices, and some are only the names of a set of rules.

Read both files in full. Judge every row by reading it, from its facts and what you know of the
US government. Do not write a script to pick answers. Look for no other file, answer or key.

Write one JSON object a line to verdicts.jsonl in this folder, in row order:

{"row": 1, "same": 12, "writer": null, "why": "a few words"}

- `same`: the number of the agency that is the same organization, or null. A parent, an office
  inside it, a predecessor or successor, or one national section of an international body is not
  the same organization.
- `writer`: the number of the agency that the CFR headings name, or that the entry is directly
  part of, as the one whose rules these are now. Use the closest one in the list, such as a
  bureau before its department. Use null when the list has none, when several agencies write the
  rules together, or when it would be a guess. It can equal `same`.
- `why`: at most 15 words.
