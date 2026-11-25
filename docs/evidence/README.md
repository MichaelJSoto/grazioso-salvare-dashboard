# Evidence

Measured 2026-11-25 with `python scripts/evidence.py` (version 2.4.0), MongoDB 9.0.2, Python 3.12.10, PyMongo 4.20.1, Windows 11, AMD64. Times are medians of 21 runs on one machine; the counts of keys and documents examined do not depend on the machine.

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
| Water Rescue | 8.0 | 0.96 | True |
| Mountain or Wilderness Rescue | 5.93 | 1.23 | True |
| Disaster or Individual Tracking | 5.67 | 1.87 | True |

## What the indexes cost (the trade-off)

- Import of the 10,000-row file, no secondary indexes: 428.8 ms.
- The same import with the three indexes: 719.3 ms.
- Index sizes: _id_ 114,688 bytes, animal_id 135,168 bytes, rec_num_unique 102,400 bytes, rescue_filter 225,280 bytes.

## Paging (finding D1)

- CS 340 start-up: 9,999 records, 4,852,642 bytes of JSON.
- One page now: 10 records, 1,840 bytes of JSON.

## Breed counts: server-side aggregation against shipping the records

| View | Records | Shipped to count (bytes) | Aggregation result (bytes) | Shipping (ms) | Aggregation (ms) |
|---|---|---|---|---|---|
| All animals | 9,999 | 3,991,094 | 548 | 247.18 | 6.74 |
| Water Rescue | 25 | 10,399 | 601 | 1.47 | 1.93 |
| Mountain or Wilderness Rescue | 19 | 7,570 | 559 | 1.1 | 1.83 |
| Disaster or Individual Tracking | 32 | 12,778 | 552 | 1.47 | 1.84 |

## Outage (finding D5)

- New data layer: DataAccessError after 3.07 s.
- CS 340 module: returned a list of 0 after 30.5 s, the same empty list a filter with no matches returns.

## CS 340 module on a default-settings server (reference part)

- Injection (finding D10): `{"$where": "sleep(1) || true"}` through `read()` ran for 148.8 s and returned 10,000 records.
- Race (finding D6): 8 threads created 200 records with 66 distinct numbers; 57 numbers were given to more than one record.
- Connection string (finding D9), the CS 340 module with a password holding each reserved character:
  - `@`: InvalidURI: Username and password must be escaped according to RFC 3986, use urllib
  - `:`: InvalidURI: Username and password must be escaped according to RFC 3986, use urllib
  - `/`: ValueError: Port contains non-digit characters
  - `?`: InvalidURI: MongoDB URI options are key=value pairs
  The new data layer logs in with all four; see tests/test_repository.py.
