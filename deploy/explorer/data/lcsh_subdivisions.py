"""Library of Congress headings excluded from Explorer Ideas, 2026-08-06.

Regenerate the block in refspec.text_norm with
    uv run --with orjson python lcsh_subdivisions.py lcsh-subjects-madsrdf-2026-08-06.jsonld.gz

The source has 49,007 subdivisions without an authorized heading and 628
untraced references. Store exceptions to the geographic -781 suffix rule,
including 141 deprecated geographic records that lack subdivision membership.
"""

import base64
import gzip
import hashlib
import sys
import textwrap
import zlib


def generate(path):
    """Read only the collection memberships of the graph's own subject."""
    import orjson

    with open(path, "rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    exceptions = set()
    with gzip.open(path) as stream:
        for line in stream:
            record = orjson.loads(line)
            uri = "http://id.loc.gov" + record["@id"]
            node = next(item for item in record["@graph"] if item["@id"] == uri)
            refs = node.get("madsrdf:isMemberOfMADSCollection", [])
            groups = {ref["@id"].rsplit("/", 1)[-1] for ref in ([refs] if isinstance(refs, dict) else refs)}
            exclude = "collection_UntracedReference" in groups or (
                "collection_Subdivisions" in groups and "collection_LCSHAuthorizedHeadings" not in groups
            )
            key = uri.rsplit("/", 1)[-1]
            if exclude != key.endswith("-781"):
                exceptions.add(key)
    data = zlib.compress("\n".join(sorted(exceptions)).encode(), 9)
    print(f'LCSH_SUBDIVISIONS_SOURCE_SHA256 = "{digest}"')
    print('_DATA = """')
    print(textwrap.fill(base64.b64encode(data).decode(), 100))
    print('"""')


if __name__ == "__main__":
    generate(sys.argv[1])
else:
    from refspec.text_norm import (
        LCSH_SUBDIVISIONS_SOURCE_SHA256,
    )
    from refspec.text_norm import (
        is_lcsh_subdivision_or_untraced as is_lcsh_subdivision_or_untraced,
    )

    SOURCE_SHA256 = LCSH_SUBDIVISIONS_SOURCE_SHA256
