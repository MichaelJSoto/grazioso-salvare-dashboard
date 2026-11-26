# Evidence

Measured 2026-11-25 with `python scripts/evidence.py` (version 2.5.1), MongoDB 9.0.2, Python 3.12.10, PyMongo 4.20.1, Windows 11, AMD64. Times are medians of 21 runs on one machine; the counts of keys and documents examined do not depend on the machine.

## Import

10,000 rows read, 9,999 inserted, 1 rejected:

- line 8056 (A749253): refused by the database: age_upon_outcome_in_weeks failed minimum (value -7.04); date_of_birth is after the outcome datetime

## Rescue queries: what the server examined (finding D3)

| Profile | Returned | CS 340 regex, no index | Exact parts, no index | CS 340 regex, breed index | Exact parts, rescue_filter index |
|---|---|---|---|---|---|
| Water Rescue | 25 | COLLSCAN: 0 keys, 9,999 docs | COLLSCAN: 0 keys, 9,999 docs | IXSCAN: 9,999 keys, 923 docs | IXSCAN: 29 keys, 25 docs |
| Mountain or Wilderness Rescue | 19 | COLLSCAN: 0 keys, 9,999 docs | COLLSCAN: 0 keys, 9,999 docs | IXSCAN: 9,999 keys, 503 docs | IXSCAN: 26 keys, 19 docs |
| Disaster or Individual Tracking | 32 | COLLSCAN: 0 keys, 9,999 docs | COLLSCAN: 0 keys, 9,999 docs | IXSCAN: 9,999 keys, 488 docs | IXSCAN: 39 keys, 32 docs |

| Profile | CS 340 regex, no index (ms) | Exact parts with index (ms) | Same animals |
|---|---|---|---|
| Water Rescue | 6.02 | 0.74 | True |
| Mountain or Wilderness Rescue | 6.5 | 0.62 | True |
| Disaster or Individual Tracking | 6.22 | 0.72 | True |

## What the indexes cost (the trade-off)

- Import of the 10,000-row file, no secondary indexes: 359.5 ms.
- The same import with the three indexes: 472.2 ms.
- Index sizes: _id_ 114,688 bytes, animal_id 135,168 bytes, rec_num_unique 102,400 bytes, rescue_filter 225,280 bytes.

## Paging (finding D1)

- CS 340 start-up: 9,999 records, 4,466,980 bytes of JSON.
- One page now: 10 records, 3,102 bytes of JSON.

## Breed counts: server-side aggregation against shipping the records

| View | Records | Shipped to count (bytes) | Aggregation result (bytes) | Shipping (ms) | Aggregation (ms) |
|---|---|---|---|---|---|
| All animals | 9,999 | 3,551,693 | 548 | 36.83 | 7.41 |
| Water Rescue | 25 | 9,120 | 601 | 0.54 | 1.76 |
| Mountain or Wilderness Rescue | 19 | 6,705 | 559 | 0.64 | 1.8 |
| Disaster or Individual Tracking | 32 | 11,332 | 552 | 1.12 | 2.81 |

## Outage (finding D5)

- New data layer: DataAccessError after 3.06 s.
- CS 340 module: returned a list of 0 after 30.5 s, the same empty list a filter with no matches returns.

## CS 340 module on a default-settings server (reference part)

- Injection (finding D10): `{"$where": "sleep(1) || true"}` through `read()` ran for 26.1 s and returned 10,000 records.
- Race (finding D6): 8 threads created 200 records with 32 distinct numbers; 31 numbers were given to more than one record.
- Connection string (finding D9), the CS 340 module with a password holding each reserved character:
  - `@`: InvalidURI: Username and password must be escaped according to RFC 3986, use urllib
  - `:`: InvalidURI: Username and password must be escaped according to RFC 3986, use urllib
  - `/`: ValueError: Port contains non-digit characters
  - `?`: InvalidURI: MongoDB URI options are key=value pairs
  The new data layer logs in with all four; see tests/test_repository.py.
