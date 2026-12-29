"""Shared agency keys, Library of Congress subject filtering and graph checks. Standard library only."""

import base64
import re
import unicodedata
import zlib
from collections.abc import Mapping, Sequence

# The match key every agency alias is published under (D6 of plans/agency-registry-alias-plan.md); a
# consumer keys its own strings with ``name_key`` and looks the key up. A change moves the contract.
NAME_KEY_VERSION = "1"
# The organization words FR names put last ("Land Management Bureau"); word_order_key moves one to the front.
ORGANIZATION_WORDS = (
    "administration", "agency", "board", "bureau", "center", "commission", "corps", "council", "department",
    "institute", "office", "service",
)
_WORD_ORDER = re.compile(rf"^(?P<head>.+) (?P<word>{'|'.join(ORGANIZATION_WORDS)})$")


def name_key(text: str) -> str:
    """The match key every alias is published under: case-folded words, qualifiers and "the" dropped.

    NFKC and case-folded; "&" read as "and"; parentheticals dropped; every run
    of other characters one space; then the words "the", "u s", "us", "united
    states" and "of america" dropped wherever they stand. Two strings name the
    same alias exactly when their keys are equal, so a consumer applies this
    function to its own strings and looks the key up. It is congressional-tech's
    em-fedagency normalizer with one repair: runs collapse before the qualifier
    words are dropped, so "U. S. Fish and Wildlife Service" loses its "u s".
    """

    folded = unicodedata.normalize("NFKC", text).casefold().replace("&", " and ")
    folded = " ".join(re.sub(r"[^a-z0-9]+", " ", re.sub(r"\([^)]*\)", " ", folded)).split())
    return " ".join(re.sub(r"\b(the|u s|us|united states|of america)\b", " ", folded).split())


def word_order_key(name: str) -> str | None:
    """An FR name's key with its trailing organization word moved to the front, or None if it ends otherwise."""

    match = _WORD_ORDER.fullmatch(name_key(name))
    return None if match is None else f"{match['word']} of {match['head']}"


def iterative_tarjan_sccs(adj: Mapping[int, Sequence[int]]) -> list[list[int]]:
    """Strictly iterative Tarjan's SCC over directed integer graph; returns SCCs of size >= 2."""

    index_counter = 0
    index: dict[int, int] = {}
    lowlink: dict[int, int] = {}
    on_stack: set[int] = set()
    tarjan_stack: list[int] = []
    cycle_sccs: list[list[int]] = []

    for start in adj:
        if start in index:
            continue
        call_stack: list[list[int]] = [[start, 0]]
        index[start] = lowlink[start] = index_counter
        index_counter += 1
        tarjan_stack.append(start)
        on_stack.add(start)

        while call_stack:
            frame = call_stack[-1]
            v = frame[0]
            nbrs = adj.get(v)
            if nbrs is not None and frame[1] < len(nbrs):
                w = nbrs[frame[1]]
                frame[1] += 1
                if w not in index:
                    index[w] = lowlink[w] = index_counter
                    index_counter += 1
                    tarjan_stack.append(w)
                    on_stack.add(w)
                    call_stack.append([w, 0])
                elif w in on_stack and index[w] < lowlink[v]:
                    lowlink[v] = index[w]
            else:
                call_stack.pop()
                if call_stack:
                    parent = call_stack[-1][0]
                    if lowlink[v] < lowlink[parent]:
                        lowlink[parent] = lowlink[v]
                if lowlink[v] == index[v]:
                    scc: list[int] = []
                    while True:
                        w = tarjan_stack.pop()
                        on_stack.remove(w)
                        scc.append(w)
                        if w == v:
                            break
                    if len(scc) >= 2:
                        cycle_sccs.append(scc)
    return cycle_sccs


# Regenerate with deploy/explorer/data/lcsh_subdivisions.py and the 2026-08-06 MADS/RDF file.
# The exceptions include standalone subdivisions, untraced references and
# 141 deprecated geographic records that lack subdivision membership.
# Generated from the publisher's compressed file.
LCSH_SUBDIVISIONS_SOURCE_SHA256 = "b33adc284bfb98e39c1331927e9ffee3d73dd0b1b83342906b6ea52c408a5856"
_DATA = """
eNplnVuuxLgNRP+zlwAtig9pR/nP/oHY1uPUnQxmBqy+brFskyWZpt3//c/v+cei2b/+e8yO6ZiBmZiFOTDnNe2H2TDxZnjrDNYZ
rDOYM5gzmDOYM5hD3aHuUHe8Od4cb4G3wFvgLfAW11uxbbFtsW3ptolZmAPz0qn8YeIicZG4SFxkYOItr7cRv3/XaMAS2Js55rhm
xDWv18c8n3qMjumYskFiFubAnNecP0y2nWw777b5+2E2TMPsmI4ZmIlZmAMTbw1vDW8Nbw1vDW8Nbw1vDW8NbzeB4vcTs2HaNe+4
j5mYhTkw5zXFhTGuMe7N0cc8exFRd1vOZnA2IybbzsBk2ynbDszLjLMZnM3gbAZnMzibwdkMzmZwNoOzGZzN4GwGZzM4m8HZDM5m
cAqDUxicwsfEBYc6OdTJoU4OdXKo09ghw5vhzfBmeOt463jreOt463jreOt463jreOt4c7w53hwXjgvHhePCceG4cFwELgIXwQ4F
3gJvgbfAW+At8BZ4S7wl3hJvibfEW+It8ZZ4S7wl3gpvZFYW3gpvhbfCW+Gt8FZ4K7wNvA28DbwNvA28DbyR80nO58DbwNvE27ze
6iemYXZMxwzMxCzMgXkdFyldpHSRsUXGFhlbZGyRsUXGFhlbZGyRsUXGFhlbZGyRb0W+FflWXbaFGflW5FuRb+UwI/WKfCvyrci3
It+KfCvyjWVNsKwJljXBsuYx8Ua+scIJVjjBCidY4QQrnGCFE6xwHpMRyKEih4ocKnKoyKEih4ocKrKlyJYiW1gbPSbjki1FihQp
UhL2k69NvsZkWUyWxQw5yItBXgzyYpAX4ydfuzs0SIZBMgzmt8H8NpjfBquKQeIMEmc0cXGP2SBxBokzSJxB4gwSZ5A4g8QZJM5g
qhtMdYOpbjDVDaa6wVQ3SL1B6g1Sb5B6g9QbpN4g9QapN0i9QToN0mmQToN0GqTTIJ0G6TRIp0E6DdJpkE6DdBqk0yCdBuk0SKfB
9DWYvgbT12D6GqTeIPUGqTdIvUHqDVJvMFENJqpB6g1Sb5B6g9QbpN4g9QaZNaZ8yr6RWYNl6JAkYxk6WIZOlqGTOWsyZ01yc5Kb
k9yc5OYkNye5OZmzJmk6ybdJvk3ybZJvk3yb5Nsk3yb5Nsm3Sb5N8m2Sb5N8m+TbJN8m+TbJt0m+TfJtkm+TfJvk2yTfJvk2SbJJ
kk3mt8nScjLVTaa6yVQ3yc1Jbk7ibBJnkzibrIImEj+R+MkqaLIKmqyCJqugyXQwCdpJ0E6CdhK0k6CdBO0kaOcN2uRqMblaTK4W
H7NjOmZgJmZds7FBY4MmGwxM6Bh0DDoGHYOOQcfwZngzvBneOi5cTLw53hxvjjfHm+PN8eZ4c/Yt8BZ4C7wF3gJvgbfAW+At8BZ4
S7wl3hJvibfEW+It8ZZ4S7wl3gpvhbfCW+Gt8FZ4K7wV3gpvhbeBt4G3gbeBt4G3gbeBt4G3gbeBt4m3ibeJt4m3ibeJt4m3ibeJ
NxKykYWNLGxkYSMLG1nYyMJGFrY7dTwmLu7U8Zh4a3hreGt4I6UbKd1I6UZKN/K4kceNPG7kMcXDx8QFedzIY6qL2TjUjUPdONSN
Q92mfO0eB0P7jKNuHHXjqBtH3TjqxlE3jrqRx0YeG3ls5LGFfG1gQpI8NvLYyGMjj42MNTLWyFgbYuKCADei2ohq41Abh9o41Mah
No5vR1478tqR1468duS1I68dee3Ia0deO/LakdeOvHbktXNaOqelc1o6p6VzWjqnpXNaOqelc1o6p6VzWjry2pHXzsnqnKzOyerI
a0deO/LakdeOvHbktSOvHXntyGtHXjvy2pHXjrx25LUjrx157chrR147wdVRz06cdeKsE2edOOskbye4nOR1ktdJXid5HblyNMpZ
djhy5ciVI1eOXDly5ciVd77W+Vrna52vdfkazO7y9jEh2SFJOjnp5KSTk05OOjnp5KSTk05OOjnp5KSTk05OOjnp5KSTk05OOjnp
5KSTk05OOjnp5KSTk05OOjnp5KSTk05OOjnp5KSTk05OOjnp5KSTk05BtgTZEmRLkC3c5UruciV3uZL7IsmtreTWVnJr6zFxQQ4F
OcTtlOR2SnI7JbmdktxOSW6nJHc1krsayV2N5K5Gco8qucGR3OBIbnAkNziSGxzJDY7kBkdygyO5wZHc4EhucCQ3OJJiZ1IQTGp4
SbUui3VfcdSLo14cdepySV0uqcsldbmkGPeYjMvxHSjX+DW5jZqU6ZIyXVKmS8p0j8mArOeo2CUVu6Ril1TskopdUm9L6m1JvS2p
tyX1tqTeltTbknpbUm9L6kxJnSmpMyV1pqTOlNSZkjpTUmdK6kxJnSmpMyV1pqTOlNSZHhNvZDjVp6T6lFSfkupTUn3KIWcTCaD6
9Jh4QwIGEjCIy0FcDuJyEJeDuKSqldSZkjpTUmdK6kxJnSmpMyV1pqTO9JgNE29E1CSiqEklNamkJpXUpJKaVFKTSmpSSU0qqUkl
NamkJpXUpJKaVFKTSmpSSU0qqUklNamkJpXUpJKaVFKTSmpSSU0qJ4pEeSopTyXlqaQ8lZSnkvJUUp5KylNJeSonk/Zk0p5M2pNJ
ezJpTybtyaQ9mbQnk/Zk0p6k9CSlJyk9SelJSk9SepLSk5SepPQkpScpTa0rqXUlta6k1pXUuopaV1HrqrhLxsfsmI4ZmIlZmAPz
eoubOI+Jt4a3xtcaXzO2NegYdAw6Bh2DjjGuMW6HTsdFh07HW8dbx1vHW8dbx1vHm+PN8eZ4c7w53hxvjjfHm+PN8RZ4C7wF3gJv
gbfAW+At8BZ4C7wl3hJvibfCW+Gt8FZ4K7wV3gpvA28DbwNvA28DbwNvA28DbwNvA28TbxMXd6FTtNIUrTRFK03RSlO00hStNEUr
TdFKUyw6i0VnsegsFp3ForNo9ShaPYpWj6LVo2j1KFo9ilaPotWjaPUoWj2KVo+i1aNo9ShaPYpWj6LVo2j1KFo9ilaPotWjaPUo
Wj2KToOi06DoNCg6DYpOg6LToOg0KDoNHnNgXg6FahSqUahGoRr0KhS9CkWvQtGrUPQqFL0KxfK96FUoehWKXoXHxBuqQdtC0bZQ
tC0UbQtF20LRtlC0LRRtC0XbQtG2ULQtFG0LRdtC0bZQtC0UbQvFVUrRtlA0ZhaNmUVjZrH8esyOeb/GKqhYBRWroGIVVKyCilVQ
sQoqVkHFKqhYBRWroGIVVCx9iqVPsfQplj7F0qdY+hRLn2LpUyx9iqXP6Hch8JiFOTDvttSOBrWjQe3oMR0zrtn4tMmniVmYAxPH
xrbGtsa2xrYdkh2S97RMCuDPEXlHsGdV88KP0AFf4F4QCmSzVY6/oBQMBVPAR3CDVcg6IOQ7a6F0gf6lCRj9dBSfD/z/PmBze/77
89fe0/98EOue1QVDwRRQPwU6wHe1eEFX4ApCQSpQBqUMShkMZfBnF4YyGMpgKIOhDIYyGMpgKIOhDKYymMpgCgMb+ecQ51oOX4Cv
sfo5L3AFoSAV/BlgKJgC5ByNlHM0stRpqdNSp6VOS52WOi11Kudo5FAGQxkMZTCUwVAGQxkMZTCUwVAGUxlMZTCVwVQGUxlMZTCV
wVQGUxlMYbAmswPyp6ApMAVdgSsIBamgFAwFyqCUgQZFaVCUBkVpUJQGRWlQlAZFaVCUBkVpUGhijNKgKA2K0qAoDYrSoCgNitKg
KA2K0qAoDYrSoFgdZRc0BX826wpcQShIBaVgKBCiQ8NlaLgMDZeh4TI0XIaGy9BwGRouQ8NlaLgMDZeh4TI0XIaGy9BwGRouQ8Nl
aLgMDZeh4TI0XIaGy9BwGRouQ8NlNZhd0BSYgq7gzwChIBWUgqFAdmEVAy9QBk0ZNGXQlEFTBk0ZNGXQlIGNP9POmBoLU2NhaixM
jYWpsTA1FqbGwtRYmBoLU0/l1FM5/3DTUzn1VM4/p1Izf2rmT838qZk/NfOnZv7UzJ+a+VOng6nTwdTpYOp0MHU6mDodTJkO5k+i
cf4kAOdPAnD+JADnTwJw/iQA508C8AFDQFM/EnMPUKdNnTZ12tRp010wHdp0aNPRTEczHc10F0xZm/rp6qcr665+uvrp6qfr0enq
p6sfVz+u++Pqx9WPqx/X/XF16urU1Wmo09CdC3Ua6jTUaajTUKehTkOdpjpN3dNUBqkMUhmU/qX+/EW5lXIr5VbKrZTbUG5DuQ3l
NpTBUAZDGQxlMJTBUAZDGUxlMJXBVAZTGUxlMJXBVAZTGUxloOLQVBxa+3utNpsmbtPEbZq4TRO3yWQxm0wWs8lk8QBloSm9ms8u
UKea303zu2l+62Xx1MviqZfFUy+LH6AMNPObZn7TzG+a+a0rA5WBpjLQVAaaykBTGWgqA01loKkMNJWBpjLQVAaaykBTGbDfH9AU
mIKuwBWEglRQCoYCoWM6axizRnvkdyiYAjhzLyiAHwb2+z5Q0C/wdhL3BXd/PtA6KfB9EF2BbNrPDtpbvOmuIBSkgj/fGQqmgBMY
CzQFpqArUAauTl2dujp1nOYVMLvNthcMAfOnoCkwBV2BKwgF6nSq0/nHqRC9mmW3DfcCU9AVuIJQkApKwVCgDJoyaMqgKYOmDJoy
aMqgKYOmDJoyaMrAlIEpA1MGpgxMGXTdrOtm/c9mSrQr0a5EuxLtStSVqCtRVwauDFwZuDJwZeDKwJWBxnVLHSB1gNQBUgdIHaB0
F0p3oXQXSnehdBdKGZQyKGVQyqCUwVAGQxkMZTCUwVAGQxloojdN9KaJ3oYy0KxvmvVNs75p1jfN+qZZ3zTrm2Z906xvmvWmWW+a
9aZZb5r1Ku1pmvWmWW+a9aZZb5r1pllvmvWmWW+a9aZZb5r1pllvmvWmWW+a9aZZb5r1pllvmvWmWW+mDEwZmDIwZWDKoCuDrgxU
UEwFxVRQTAXFVFBMBcVUUEwFxVRQTAXFVFBMBcVUUEwFxVRQTAXFVFBMBaXHT0FTYAq6AlcQClJBKRgKlEEqg1QGqQxSGaQyUE3s
qoldNbGrJnbVxK6a2FUTu2piV03sqoldNbGrJnbVxK6a2FUTu2piV03sqoldNbGrJnbVxK6a2FUTu2piV03sqoldNbGrJnbVxK6a
2FUTu2piV03sqoldNdFVE1010VUTXTXRVRNdNVEXzw8oBUOBMlAZdJVBVxl0lUFXGXSVQVcZdJVBVxl0lUFXGXSVQVcZdJVBVxl0
lUFXGXSVQVcZdJVBVxl0lUFXGdRLhNRLhNRLhNRLhNRLhNRLhNRLhNRLhNRLhNRLhNRLhP24wQXKQGVQrxfyz/WCq/K5Kp+r8rkq
n6vyuSqfq/K5Kp+r8rkqn6vyuSqfq/K5Kp+r8rkqn6vyuSqfq/K5Kp+r8rkqn6vyuSqfq2y4yoarbLjKhs8/A+guqGy4yoarbMTv
D5D9CV3VhKZzaDqHpnNoOoemc2g6h6ZzaDqHpnNoOoemc2g6h6ZzaDqHpnNoOoemc2g6h6Zz6IweGtehcR0a16FxHRrXoXEdGteh
cR0a16FxHRrXoXEdGtehcR0a16FxHRrXoXEdGrChARsasKFTdehUHTpVR/0ZWndOp+rQqTp0qg6dqkOn6tCpOnSqDp2qQ6fq0Kk6
NOdCcm53I15gCroCVxAKUkEpGAqmADnbu0PxAmWQyiCVQSqDVAapDFIZpDIoZVDKoJRBKYNSBqUMShmUMihlUMpgKIOhDIYykKCo
8Re4glCQCkrBUCB0hkRIDY2QIapcU9SypqhlzfZns67AFYSCVFAKhgIhOk0ZmDJALdvbKKaFzNZkrfiCP38xBV2BKwgFqaAUDAVT
QFOnTZ02ddrUaVOnTZ02ddrUaVOnprttysCUgSkDUwamDEwZmDIwZWDKoCuDrgy6MujKoCuDrgy6MujKoCuDrgxcGbgycGXgysCV
gSsDVwauDEL9hPoJ9RPqJ9RPqJ9QP/HHj+5p6J6mMkhlkMoglUEqg1QGqQxSGaQySGVQyqCUQSmDUgalDEoZlDIoZVDKoJTBUAZ/
JGAog6EMhjIYymAog6EMhjIYymAqg6kMpjKYymAqg6kMpjKYymAqAy6Mm/1E7OwnYmc/ETv7idjZT8TOfiJ29hOxs5+Inf1E7J7/
K4OmDJoyaMqgKYOmDJoyaMqgKYOmDJoyMGVgysCUgSkDUwamDEwZmDIwZWDKoCuDrgy6MujKoCuDrgy6MujKoCuDrgxcGbgycGXg
6sfVj6sfFz8qdqZiZyp2pmJnKnamYmcqdqZiZyp2pmJnKnamYmcqdqZiZyp2pmJnKnamYmcqdqZiZyp2pmJnKnamYmcqdqZiZyp2
pvpmqm+mwmUqXKbCZSpcpsJlKlymwmUqXKbCZSpcpsJlKlymwmUqXKbCZSpc9ke4QoUrVLhC5SlUnkLlKVSeQuUpVJ5C5SlUnkLl
KVSeQuUpVJ5C5SlUnkLlKVSeQuUpVJ5C5SlUnkLlKVSeQuUpVJ5C5SlUnqYe69um2d9/z0zb74vSN7iXiwuYgq7AFYSCVCB+7qXf
Ajpa6mipo6WOln9GU9YnaT9wknYB3Z9SBqUMShmUMihloMftXvotoAyGMhjKYCiDoQyGMhjKYCiDoQyGMhjKYCqDqQymMpjKYCqD
qQwmDHz8+Atl0a6V0K7lif69zEKeienvVe/kr1W/n4KmwBR0Ba4gFKSCUjAUKIOmDJoyaMqgKYOmDJoyaMqgKYOmDJoyMGVgysCU
gSkDUwamDEwZmDIwZWDKoCuDrgy6MujKoCuDrgy6MujKoKtTV6euTl2JOt+ZRey8j/v8NLLa+wsdfz5opYWC/q5y4gewA/x9juxQ
+4DLX+5jAw/oVgL6WUB94AjMAl2BK9DvDPnLaFOA0HmfFWM33g+eCerPB6ns92vMLhgKZLM4ae733TwXlAIGqNvh+YHpCvjLGM7Q
81aFFkgFpWAomALsp6ApMAVdgQsYd7P2+3FAXjABxul8wVDAZs04ty9wAfMP2N+J9cgkJ+z94Da7L1AKhgIGaffCb4GmwACR8p0o
vsNye4EpIGWzu675wImSeOP1VwqGgKP/C+h3IhXoAMKgP7PonyPUb0XtBemmoCtwBeL4mSb+jOi9dwWuIBRA2K+aLgB7vxn6gvvM
xwIcmGgK7uXKAq4gFOA0bgk97s8BXFAKhoIpwH4KdDQzBV2BKwgFysCUgSmDrk67Ou3qtKvTrk67Ou3qtKvT/sep7rYrA1cGrgxc
GbgycGXgysDVqavTUKehfkL9hPqRBNnviT9AD+LQgzj0IA49iEMP4tCDOPQgDj2IQw+ixvV+e/wFykAP4tCDOPQgDj2IQw/icGWg
R3ToEb1PCsZ9//wF6jTUz58jGuon1E+on9Q91Zy7DwfGfRH9BepUk3akOlUJGKlOS52WOi11Wuq09PCWMihlUMqglEEpg6EMhjIY
ymCo06FOhzod6nSo06FOpzqd6nSq06m7PZWBTEo0YIfeSA+9kR56I/0FKmn5z8l5tBp/P6j7ijxbP0JlTLj2C86v/aL0L+fE5XrJ
iIK4oN1y6AIJsHPcFwgFfzYrgHdZFr9vUb/r3Bf0c+3zvlT9lh0XKAVDgXxn/H4CAj99yl9CvxNNdiOa7MZ+if4CeRfXeV8deEFX
4AoYbb9kbIG65doPdIau28C8QCjggDwzg/85kHWfN3/BVd0X3BXmA4Ylw4+7sH7BkHPLk6epT55+wEzB9TPdf3KFU997NgbAfuPv
X++9+AX+/MUU9Ava7ZN+wX1y9wP2B4SCVFAXcLPiBfdG5Atm8Jd+G5NfcDtJ6n2Lh/0UNAWmgKH9zs8vmA7rdzr6c4RoMC1tMC1t
MK33ZDd2cITzl3HrD6XPkZc+R/6CedLhA84+TZO9neGMNsfvcmu8UOUDEYCrKwu4AtlsnNrIWK/TAtznE15wl+svuFPFeM/rOW4L
dAWuYAg4Sj/e16WEK4CB3cO7AAP47dJ9QRzVXYDRPP2ngM0iZH/iNiwtMBRMAcloPEwy1ptZiZ/xnUqZO97HkW8n8QeOoC2gm51p
YoEOuBwXGICrlR9w2ey5gPzD4jn14+8H97nBF9jvL+l2a23vM9T3HusCTUEpgA3J/D53fTspXxCyoz7s98ex30XT+1T2PLH7PpV9
i6rzvjFygfnPfeMZ1Bfcxwhe4HKQ5u32fEHIrszQAaZfX0/ScCxecJ2+hU3eQ/O9yejc7VyvKNpS+YFTQn2BnX6FD2TvCvjOQ7z/
Gd7PO0g2mALqp0C/s4/9Bvjyk2ONX6fYoMl37mM/G/zZLBSkglIgfuZv/tmnPFPbC+6Je6XumYRCN212svAD56x8YDb7u+nE5/Ot
xqZ9/FxBKEjAZA9eIKOd2swLPFzAufjdYAroMPATXG2FjCsIQNfNTol8g3ZBO08Gv8CsSUC2r6YD6F2G76fpcYNUUArGBU/ykLpf
D8K50f6B8+jZB85q4OtOOA+ufKDvxdoGqWAIKPzYmcw3mAK26Gyg3wlT0BW4glRQgFN//NoozkMOGzBAP3cavwaLc0fzAxWhIBWU
gqFgO+3rZcoCTh52mbs3SAWlQEc7GdO/JaNsdt7R84J2ar0fOGu/F/RH4Tn9/smVA86bgjYYFzzn9Qe4kexv9JyMXqArYGg7JccN
GNpOTWcDGe28VWaBwyDWz18ryAvaeeTmBXbeC9XeS7XzlM0GrkA2O8vRF7S+p+oP3DzKbw3MZnYqmRu4AoZ+LgJFON8V8nkA+QNn
un2Bn/6ZDQbg3K7boCtwBaEgFcjQp/jSvgXkFHAeqfvAdMArX+zGtwY8Z2OBBJzW9A26AgfMmAL2qm2DpmCP9q51To2izW8mnBfY
ubn0gn6W2PaTguwHTnl3g3lBnguDDfyA91ZTV/DnL9vPN3edv7zymztwF9iH2L7Fv2wW5wLzBfsV4wfsmcf0ydoP9J0t9vUA70XS
BnvnPtXYmmqfHOzD+wI7pfsFsikwBV1BAU7/uLm8xPED5zG0D5xlmn3y4Wx2ixr23V7Zi5YN+gXtPGq8wOA7jzI54MT2Cx5+e4Av
x88R/cA5p/m9YLIAJ3Y+cMLSvnpO7wKGKwgFqaAUDAU69L662qApMAXKYCqDqQymMpjKYCoD2dN2XlewQVNgCroCVxAKUkEpGAqU
QVMGTRk0ZdCUQVMGTRk0ZdCUQVMGTRmYMjBlYMrAlIEpA1MGpgxMGZgyMGXQlUFXBl0ZaCSeNyFsoAy6MujKoCuDrgxcGbgycGXg
ysCVgSsDVwauDFwZuDIIZRDKIJRBKINQBqEMQhmEMghloIneUhmkMkhlkMoglUEqg1QGqQxSGaQyKGVQyqCUQSmDUgalDEoZlDIo
ZVDKYCiDoQyGMhjKQDWxqSY21cSmmthUE5tqYlNNbKqJTTWxqSY21cSmmthUE5tqYlNNbKqJpppoqommmmiqiaZiZyp2pmJnKnam
YmcqdqZiZyp2pmJnKnamYmcqdqZiZyp2pmJnKnamYmcqdqZiZyp2ppJmKmnrXQwjvvKkmHXM9eDIZ67f8h5fV8Q42z4jnIvjBb8o
+0w+fZb2QzbytTb8zKW2n7leDPuZ692gnzkt5KuxXhO3zC/dlzmPuass2xzHXKXq16zndMiAtVZV2zwbjVUgfs3p1+O8DJ+J9oz9
SH/+jrnWeK+5X+r9met3rT7zuXjF+XsXy4+5bsp85rrbs8zz1Yd1G8ccZ2+eACqTAW11kG7zfLXb4W3uTbeP9Src19wvLfnMtYj9
zHVR9Zq1uuI/c3WtfuZ6N+kyT6w8QRCH7LNUdsy8Zm1v/W2vPeb6Hclt9mPeneq2bk++5r7D9plLMT5zXNPX5chr7qf9t2nX7I55
vpbrpdWfeU9nr/XMx2uO3uY1x++YuJjrlu5jPoHe2jHHGdfbumXxmlbnXLv/zm4+J+ns/GvGNU+ouvs5UM8lauQ1Dx2Pdk7Acwl6
+Pp+En+ZJzx8P1H/mXGCwOt3dt7H78SPj3ZEwPebSF9zv4nvMb/Pj7nazbeZ12yOWcccZ4eei/1zhl7zjBDrvW6vuX9seJnzfG23
kW7zeHtC7mwwV8v9Y76/gixp+P5M8XaT7QZN2k389zdYz7b9hvP7EovfMbPup3V2NX2cPcn907efWSf0ny9dSvsh4s8crQm7UWcX
cr+fb7xvte/tmjk629de6y9ziDmPObpoQNmzywKfdHOF2e2Yq5nuNZ900e/4enL8NWM92/SZq9i4zHk/XRWgz7w6VvFEsQyYzyJP
YN1IqrmKviPWra5jeskJHb/VCrLMOtt3dzGF/+jr5xFfM9ZCbZt5TPvdT1dBbZlH+V/zjmCMYGeWeMyjXON9uF+cj3Uh8Jr7vbTL
PMn+3qbW7WcedX5fItuveQ72a+Yx/Xe3dRdzc3lf0TgZe3o7U+Br5jXP2XvNeUw7kviaibn3ZkY7GfmYeVzEXVw85pmrZ9Q8I+Q9
1jPzhP4zzXUJyzcKzkbDUg7PHNXyD1TTrnkWDPN9W6lsP8fWjnbeBPmZvs9eO+vO13zLTferz5LA9il7rrx9H5v2u5rb9DbNC2s9
MLzMfsZ/NEM3GmcB1k7zwmO+l2RxzNxn5L2o3un+XlLv0HwvjiOuWWdbO1H0mmxb8346tui/F8T9bNDb1unXjGtaXRNvvbZavVe3
OxS+58HPYPGzQyd6nQ3yF2cv3hfqcSza+zIdgcVIw/N4nf2Snb2fQWfF2bE5t65/T0H+jtn39Pw9Crh5mz2rRTy+C6mpsB8CzzE+
R8v6bOdTjxMRr1mYZ/zoJ66s+p4X23vD5Xw6+jkYNs4c2vovz2D9N89BfiaEc5Afc54NrO0V+XNqfnlG6LGXIG93/l53vL35J/if
hdjvbOB19uJZU0kWtmcQkd0Hej9en/la/5K/3zXtEs4jj485L8vydj7dL1F4zfE7J/Dhe8L8MbdsvE/8n2x6Fz8ds45pZ9y3v4VP
9/z2micanD15VjzzfDrWXfqR9xbbNu+nTy6evc7vCqgUjtkFPteVTeFepH93Mv4MY6ve/ZnP0dO/PAsCgX09PrnMyadTPu2YsU1f
T2Ytc4nJa+5lxzIPgd3zM74+NDtf26+V+sxx+6g2DIWzK6zmeoDKSr+7f/9wm9/Bqa+kbddck+7XoLXi5zXXLx1u04/5zAtn7LeV
anDZSjfWNhOzMAfmvOZK9c90BnO7ZvC1ZNxk3JQNzri2L22X6ZiFeb5m65V420xM2eCOu+VmmffT9fzqNhvm2YtHpkoOlu1L1WUG
ZmJeohzNvifOuk/vveZ+j/I2A7Mw5zXv4X7m2jtCvwHh6wnZz1y3o7d5Btu/pbTNwyzaZRayGnihxbxmHuexHvb5zCjMcTdYv7n2
mvuNUZ9Z91Sei6u6P175mevHspfJp6vRe5uHc62WnjHWr6AezuOWgj8z729rbPhnw+eqRuH6gZnPXD/3/JpndhjfMdfRYv3wzWs+
C4iUv6Qswcab5fFTuG41L7PxaXPMb4fnV366LuetE37mVv55761/5r4InPc+7zK5uHjhanh+TRcBmp+3uc1YtcZlrnXXa+5UmetF
t/LV3fc8v5vfX+Z8ZufT9ZbPuboE5jZtrZG/XbV7WfDB9bN8s13J+8x1mJYZZzpZ91vLMQMzt9lWCWObZ9snJkJGeW+LK2xD4fuY
q8BYjWrv6+CNxu4Pek2Bb7+LQF9T6mvGqq5us2/zfeHs2f7rpFj7378gTfmLrZfPLPNbeH7malmdX3eFN9n+md+GwCQyP7geRXnN
WqvI1xxrlfeZq7Lzmc+Fg3x1/67A/O65rlP0mZ8Kf+ZSv9dsq5rwmetnGF/TVkH8M9fri5b5rb0+c9aND7+Pai+z7qfrp7Ze09c7
Mea6cXuPWnxeY5v9CTv5S1/1+s9cne/zK8c2x8xtPgvaJl+t9Ub913zWcpO/PFc3n67PXPejz19euJ4g+cz17qv5rXfGMbvdr/Z1
jbnMFXd5XyO4zbzmtxZ8zVcrxeNcD2885nO9dotAC376/pn8WOFkbfGa+w7EZ673386vZWPo9rHur37mqgpu0zD7Nh9F7vLV90V7
CjP+wjSFqzV0fq0hK82XWdccd4PVov6aba14X/O9K38GHN+d/2uum/PLXGryTgZ9EV+mbzNWJ/pr7l8D2GZhzmvOhmmYHdMxA5Nx
J+N+wr/N62If/vE9ZzBk/95fpT7wk+R2zdVF8pnrIcVt1jb3HetlWr9m8Om3UljmiqR5b1Zu0zAZ4VsTbDMwExMXK+PnvZm3TbYd
bDvutvt8LzMxC1O2vXux3pi9zYbJYN4xHTMw8eZ4c7w53gIXwbjBuMG4wQgcdeOoG0fdOOrGoTYOtXGojUNtHOpV2Vtm4aJwUbgo
xi3GLcYtxi3GHYwwICmncLDtxPHka5NjNhlhQmdCZ0JnXhf998NsmIZ5XXTCvnMCOoe6c3w7x7dzoDr71tm39WrsbcKBHVoXLZ/p
8HX4rlcPbjMwE7MwBybjNsZtjNsMs2PireGt4Q3VWFWNbeLN8GZ4M7wZLgwXxgidETojkPPrDYHbZASUwFECRwkcJXCUwFECJ/2d
9HfS38l5J+ednF/vwlomGeuEkaOTTvI6weUEl5O8TvI6yeskr5O8Tkyu901tE2/ksZPH60mObTIYebxeN7VNBkO2Hdn2IeNCnbxw
8sJJ6SA0VqVkm4U5MO9gQcAEARMETBAwq36yTRwTMEHABAETBEwQMEHABKERhEYQD8F0sBpWt8kITAfrOaRtMm7IuDBjkghCLgi5
ILiC4AoiKoioIKKCMArCKJgOgjAKwiiIhyAeYsgGOCYeElVOVDnRvkT7Eu1LtC/RvkT7EpVLVC5RuUTlkuhLYie7fMq2iE0SO0mU
JFGSREkiK8lSIl1GYC+InSR2kthJlhJJ7CSxkyGDcUiIkiQeErFJQiMJjSQ0ErFJQiNRmCRKkihJVgrJSiHRnUR3Et1JdCfRnSTO
kjhL4iyJs5Q4Q3eS+ThZayRTczI1F/NxEZ5FeBbhWYRnEZ5FeBbhWUzNxdRcRGoRqUWkFvNxMR8X83ExHxfzcbHML2beQj2LsC8k
swj7Yq1cRHUR1eWyLSQJ8CLAi3mzCPAiwAtxLGK9iPVCHItYL2K9EMdiui0UsciAIgOKDCjCvgj7QhyLDCgyoMiAIgMKnawSF/Al
Gbiqa0VUF1FdRHUR1cUKuojqIqqL6bZYKxexPgjlQSgPHA8cDxwPHA9cDBbpA2+Tle4ksyZzwCTJJkk2YTZhNkmySZJNhH+SLZNs
mU22vTs0yZbJ6nWy7JgsOyaJM1l2TOaLSeJM5ovJAmMyX0zmi0mSTZJskmSTJJsk2STJJpk1mUUmSTZJskmSTTJrMotMkmySZJMk
myTZZG6ZrEAmi95JFk6ycJKFkyycZOFkHppk4SQLJ/k2yaxJZk3mi0k6TaJ6EtWTqJ53ktgvGN7mvOYNmP024W12TMcsTAYzBusM
1nHcGbcz7g2u/aLeZQYjBCMEIwQjBMyCwUIGg2/AN+CbmIXjwnExbjFYMVgxwmCEwQgD6oPBBiQHI0xGuBJk7SqMtSsr1n5scKXi
3LtYpmMmZmEOzMuhGd6IBwps1oiHZnDofNrlU7x1vF3VMGNcY1zrYgZmYhbmwLx7YeLiqpFRHjPKY0Z5zCiPGeWx/fTVNhsmgxGI
1MQek8FCBoMvgUilzKiUGZWyx8Rb4i3xlnhLvE0+nfIpHO68adSYjBqTUWOyfmcy60Rfv9PXfmJ1m4x714jWGy6I1E54dsKzE5Md
jeqEZyc8O2HUCaNOeHbDBcrVUa6OcnWUq6NcHeXqhGcnPClSG0Vq64RnJxA7gdgJxE4gdgKxu4wAX2KyE5MdnezEZCcQKRNaJxCp
GFonEDuBSB1xP+W4zMIFOtkLbygilT2jsmdU9ozKnlHOM8p5Rg3PqOEZNTyjhmfU8IzC3X4jzzYZl9Bw5jcnSijnGeU8owJnVODM
OcfU2owC235x/DYDEw6cIecMOWfIOUMU44zalVG7MmpXRu3KqF3t5pJtMhj64OhDoA9BrFN5MspNjyBiEqmBcg1O97xr+8c8h6T/
rrf+u0HQfzcIOsuZ/jO2vafbmYe83SRzLku87tTsda/RH1O2vSPUFdLHLMyBefbYx7068HH34jENs2MmZmHecUfj0yaf4s3wZngz
XNxYf8zAxLHhwhi3M26Hemfczridrzlfc+g4IzgjcFqGw8HZzWCE4GvB14IdCkYI6CR0ksESOsm4ybjJuMmBSlwkJBNvhbfCW7HB
zU3natG5WnSuFp2rRedq0edNHOcS0WdjhMYIJiaDcea5LnSuC52LwcfEBWeei8HHZIcIAq4LnetC57rQuS50rgud60LnutC5LnSu
C53LPp/EA1eAzhWgc4HnXNU512/O9Ztz/eaTs8lFm3PR9phwKDgU4xbHlyCYg3FRo4kaTdRookZcAT4mfCWiBt4G3ibeJt7Qs4me
TfRsXj0LpDh+N2jjd2MyEOj43SJfoNXxuyIWXHoGl56BggcKHlyFBlehu8l1m7gwXBguOi46LjouOi46LjouOi46Lu6ybr/7cZmO
N8eF48Jx4bhwXDguHBeOi8BFsEOBt8BF4CJwEbgIXCSDJYMl1JNxk3GTcZNxByQH4w7GHYw7GGHICDCbDDYZbDLClG3vgWp3Eg4u
oKMRv1xLR7uiG1xWB50k+9G9ZSbjcsxoHwkaRYJGkWjF14qvFXSKEYaYMBsw45jRXxKN49A4DsZxMI6DcRyM42DkppGbRm4aqWek
nt1ZJIzUM1LPSD06X/ZTW9t0TFyQerS7BJfrwTV60MIStLAEV+7BlXtw5R5cuQdX7sGVe3CxHVxsB1fYQVtK0JYStKUEbSlBW0oY
p5sGlKABZT/5sE1GIIeMKKFDJYzQMEKDvpWgbyWMzKJDJehQCaoHQfUgqB4E1YOgWSUoJASFhKCQEBQSojOLUEgIqgdB9eAxGawx
GJNPZ/Lpd60clAGCMsBj4s1kWxwTtFzlB1f5wVV+dOaAzhzQCVqu/YNr/+DaP7j2D679oxOpXM8H1/PB9XxwPR9czwfX88FFfNAM
FDQDRSeqO1HdiepOVNM4tJ8T2yYkCxeFi8IFYd8Je0oGj8nhI+w7Yd8J+444djKAlqagpSloaQpamh4TF8wtNDrt58K2iQvyopMX
NEUFTVFBU1Q4eeHkBa1SQatU0CoVlEOC7qagMhJURoLKSFAZCSojQWUkqIwElZGguykokgRFkqBIErQ/BfWSoF4StD8F7U/hCD+d
UEEnVNAJFXRCBZ1QQR0mqMMEdZhwhN9DPoUDmUUdJmhIChqSgoakoCEpnFinNynoTQon1p1Yp2Mp6FgKOpaCjqWgYynoWApKPUGp
Jyj1BPWdcAKcUk84AU4fUzgB7gQ4taAIopqyUARRHUR1ENVBVAdRHQh/3MJHBEEbBC1dU0HXVNA1FXRNBV1TQddU0DUVlLEi0N9w
+RRmLDAobgVNUfs9ddtkMCKKTqigEyrohAp6niJYT1I0C9qfItBqOqGC9qfHhBnxGwQtnVBBJ1TQCRVBIAaBGAQirVJBq1TQKhW0
SgWtUhHobxCeQUwGMRkEYiCvQSAmgZgEIn1XQd9V0HcV9F0FzVaRrDWyMRjLDlqwghasoAXrMXGBFCdSnER1EtWJFCdSTD9XJFKc
6G+iv0leJGFPw1fQ8BU0fD0mIyCk9H5FIqS0gUWSLbSBBW1gQRvYY8KM5TgdYUFHWND7FUm20AYWtIFFsrJJEidJHHq/gt6voPcr
krygDSxo7Qpau4LWrqC1K+jnCvq5giauoIkraOIKmriCJq6giSto4opElZNkSFSZ1q4o9Jcur6DLK+jyCtq1oghwOreCHq2gRyvo
0Qoas/YPLW2TbQlPerT27yNtE29EahGpRaRWl8HukSyCliauoHMr6NwKOreCzq39I0bbhBkxSRNX0MQVNHEFTVxBE1fQxBU0cUUR
qUWk0toV9HMF/VxBP1fcwmj73XvC7XcvU1+zjtnZoN8N+i3Wvz8AfwZ7K5z/A5MbqRI=
"""
_EXCEPTIONS = frozenset(zlib.decompress(base64.b64decode(_DATA)).decode().splitlines())


def is_lcsh_subdivision_or_untraced(key: str) -> bool:
    """Check an LCSH local identifier against the publisher's collection memberships."""
    return key.endswith("-781") != (key in _EXCEPTIONS)
