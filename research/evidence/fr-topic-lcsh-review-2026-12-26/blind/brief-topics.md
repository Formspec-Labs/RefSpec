# Match Federal Register topics to Library of Congress Subject Headings

You are one reviewer of several who work alone. Judge from what each packet says and
from your own knowledge of the subjects. Do not open any file other than this brief and
your packet, do not search the web, and do not write code to pick answers: read each row.

Each row gives one topic that federal regulations are filed under, any other names it
has, up to four titles of rules filed under it (a random sample, to show what the topic
means in practice), and up to ten headings (LCSH) that a word search turned up. The
headings are in random order. Many are wrong, and in some rows all of them are wrong.
No row has been decided. "Nothing fits" is a normal answer.

Judge the concepts, not the strings. In LCSH, "A--B" means A, subdivided by B.

For each heading you pick, give one relation, read from the topic to the heading:

- same: one concept. Treating them as one could never mislead. When in doubt, near_same.
- near_same: a person looking for either would be well served by the other, both ways.
- broader: the heading strictly contains the topic.
- narrower: the topic strictly contains the heading.

Rules:
1. Look first for a heading that is same or near_same. If there is one, pick it. Usually that is the only pick.
2. A topic that joins things ("Bees and wasps") can take one heading for each main part, as narrower.
3. With no same or near_same heading, pick the closest broader heading only if it is one
   step up and a reader would still find it on point ("Popcorn" to "Corn", never "Poisoning" to "Health").
   Pick a narrower heading only when it covers a main part of the topic.
4. Never pick a heading that is only associated (people for an activity, an industry for
   its product, a law for its subject, a place for a group), unless regulators clearly use
   the topic to mean it.
5. Prefer the plain heading over one limited to a country, period, form or "Law and legislation".
6. At most three picks for a row.
7. If the right heading is not listed but you are confident that LCSH has it, name it under
   "missing" exactly as LCSH writes it, with its relation. At most two for a row. Do this
   also when a listed heading is only broader or narrower and you know the exact one.

Write one JSON line for each row, in packet order, to the answer file you were given:

{"row": 12, "picks": [["c", "same"]], "missing": [], "why": "under 15 words"}
{"row": 13, "picks": [], "missing": [["Bees", "near_same"]], "why": "listed ones are about honey"}

Every row must have a line. Letters are the ones printed in that row.
