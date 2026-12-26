# Which Federal Register agency is this?

Each row gives one agency as the electronic Code of Federal Regulations (eCFR) lists it, and
some agencies as the Federal Register lists them. The options are in random order. Some rows
have no right answer, and some have near misses. The two lists often word one name differently
("Department of Labor", "Labor Department").

Judge every row by reading it. Decide from the facts in the row and what you know of the US
government. Do not write a script to pick answers. Work alone: read only this file and the part
file you were given, and look for no other file, answer or key.

Write one JSON object a line, in row order:

{"row": 1, "same": "B", "heading": null, "why": "a few words"}

- `same`: the option that is the same organization, or null. A parent, an office inside it, a
  predecessor or successor, or one national section of an international body is not the same
  organization. A rename alone keeps the organization, but where the options list the old and new
  names apart, pick the one that carries the eCFR agency's name.
- `heading`: an option, other than `same`, that a CFR heading in the row names as the agency
  now in charge of that chapter, or null.
- `why`: at most 15 words.
