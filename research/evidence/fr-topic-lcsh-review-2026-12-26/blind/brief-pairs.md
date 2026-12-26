# Judge pairs: a Federal Register topic and a Library of Congress heading

You work alone. Open only this brief and your packet, do not search the web, and do not
write code to pick answers. Each row has a topic that federal regulations are filed
under, its other names, up to six titles of rules filed under it (a random sample), and
one LCSH heading. "A--B" means A, subdivided by B. Some pairs are good, some are bad,
some have nothing in common. Nobody's opinion of them is given.

Judge the concepts, not the strings, reading from the topic to the heading. Answer one of:

- same: one concept. Treating them as one could never mislead. When in doubt, near_same.
- near_same: a person looking for either would be well served by the other, both ways.
- broader: the heading strictly contains the topic, and is close enough above it that a reader would find it on point.
- narrower: the topic strictly contains the heading, and the heading covers a main part of the topic.
- related: associated, but neither contains the other. Also use this when one contains the other but only remotely.
- unrelated: no useful relation.
- insufficient_evidence: cannot be decided from the row.

Write one JSON line for each row, in order, to your answer file:
{"row": 12, "verdict": "near_same", "why": "under 15 words"}
