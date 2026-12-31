# Executive orders and what later ones did to them

`tools/build_executive_orders.py` reads this folder and writes the resource that `refspec.registry.executive_orders`
serves (REF-101).

| File | Holds |
| --- | --- |
| `pages.tar.xz` | The National Archives' disposition tables, 1937 to 1993: each order's title, date, page and notes |
| `sources.tsv` | For each page: its address, where the copy came from, SHA-256, size and day |
| `federal-register.tsv` | Every executive order that the Federal Register's service lists, 1994 to December 2026, with its notes |

`pages.tar.xz` was fetched on 2026-12-27. Nine pages are gone from the Archives' site and come from the Internet
Archive. Six others have lost their first order, so `older/` holds the Internet Archive's copies of 2008. Only that
first order is read from them, and its notes stop in 2008.

`federal-register.tsv` was cut from the service's own answers as Data Design Kit's SpicyRegs catalog holds them. Line
breaks in a note became semicolons. `python tools/build_executive_orders.py fetch` asks the service again. It had no
network where it was written, so it has not run yet.

## Mistakes in the sources

- Six printed dates cannot be right, such as "July 31, 1961" on the page for 1951: orders 8969, 9787, 9938, 10101,
  10276 and 10681. The page's own year fits each.
- The 1966 entry for EO 11292 says “Signed: August 1966” and gives August 4 as the publication date.
  The 1964 entry for EO 11157 lists EO 11292 under “Amended by” on August 1, 1966.
  The [Archives’ notes on sections 104 and 206](../investigations-2026-08-24/inv-eo/nara/orders/eo-11157.html)
  confirm that date and the same citation, 31 FR 10447.
- Some links on a page carry another order's number, as at 9826. The printed number counts.
- A few notes have an order act on a later one, such as "Amends: EO 13286" under 12977. The writer meant "Amended by".
  Such a note is left out, and the other order nearly always has the right one.
- Orders 13354 and 13355 were "revoked by EO 13470, read in conjunction with EO 12333". That says nothing of 12333.
- In four cases the later order's list says "revokes", and the earlier order's own note only "amended by". The earlier
  order's note counts: 9395-A, 10893 (twice) and 12148. Order 13708 is a fifth, from the newer notes.

## What is missing

- Titles of orders before 1937, which have no official title table. About 2,800 that the notes name are in no roster
  that RefSpec holds, and links to them are left out by the readers.
- An order ended by a proclamation, a law or a notice. The notes mention some, but only orders are read.
