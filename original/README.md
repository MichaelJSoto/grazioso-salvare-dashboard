# CS 340 Portfolio: Client/Server Development

This repository is my portfolio submission for CS 340: Client/Server Development. It holds the Grazioso Salvare Dashboard, a Dash web application that identifies candidate search and rescue dogs among the roughly 10,000 Austin Animal Center outcome records stored in MongoDB. Four radio buttons apply the client's three rescue training profiles or return the unfiltered view, and every widget on the page answers the same selection: an interactive data table, a breed distribution pie chart, and a geolocation map.

The application is the top tier of three. MongoDB holds the records at the base. `CRUD_Python_Module.py`, the `AnimalShelter` class I wrote for Project One, sits in the middle and owns every database call. The dashboard sits above both and never imports PyMongo itself, which is what keeps the presentation layer separated from the database layer.

## Repository Contents

| File | Description |
|---|---|
| `ProjectTwoDashboard.ipynb` | Project Two: the dashboard itself, one Jupyter notebook holding a single code cell. The model is MongoDB, the view is `app.layout`, and the controller is the set of four callbacks that connect them. |
| `CRUD_Python_Module.py` | The middleware layer written for Project One and revised once for Project Two. All four CRUD operations against the `animals` collection, with argument validation and a uniform return contract. |
| `test_dashboard.py` | The offline test suite. 157 assertions covering the queries, the callbacks, the charts, and the CRUD module, with no database required. |
| `ProjectTwo-README.md` | The Project Two README, readable in the browser, with all five deployment screenshots. |
| `CS-340 Project Two README.docx` | The original Word version of the same document, kept for fidelity. |
| `Grazioso Salvare Logo.png` | The client logo the dashboard embeds in its header. |
| `screenshots/` | The five captures of the deployed dashboard, one per filter state. |

## Running the Dashboard

Full instructions are in [ProjectTwo-README.md](ProjectTwo-README.md), under "Running It Yourself". In short: place the notebook, `CRUD_Python_Module.py`, the logo, and `test_dashboard.py` in one directory alongside `aac_shelter_outcomes.csv`, confirm MongoDB holds 10,000 documents in `aac.animals`, run `python test_dashboard.py` to check the code before involving the database, then open the notebook and choose Kernel, Restart Kernel and Run All Cells. The notebook prints a verification block before the dashboard appears, reporting the record count and the number of candidates each rescue profile returns: 25 for Water Rescue, 19 for Mountain or Wilderness Rescue, and 32 for Disaster or Individual Tracking.

Everything the project needs is preinstalled in the Codio virtual lab used for this course, so no `pip install` step is required there.

## Reflection

### How do you write programs that are maintainable, readable, and adaptable?

I write them by deciding, before I write anything, what each file is allowed to know. The CRUD module I wrote for Project One opens with a docstring saying it contains no application-specific logic, and nearly everything else about that file follows from holding myself to that one sentence. It knows how to reach MongoDB and how to validate a query. It does not know that Grazioso Salvare exists.

Project Two was the test of whether that claim was real, and building an entire dashboard on top of the module required exactly one change to it: `read()` gained an optional `projection` argument, defaulting to `None`, so the server could be asked not to send the `_id` field that a Dash DataTable cannot render. That argument is generic rather than client-specific, it is backward compatible, and every Project One call site still works untouched. The tempting change was the one I did not make. The obvious home for the three rescue queries is the CRUD module, right beside the database code they use, but putting them there would have contradicted the module's own stated rule and turned a reusable file into a single-purpose one. The rescue profiles live in the notebook instead, encoded as a `RESCUE_PROFILES` dictionary, and that decision is the reason the module came through Project Two intact.

Readability I treat as a separate discipline from correctness. Every CRUD method returns something the caller can use without checking its type first: `create()` returns a bool, `read()` always returns a list, `update()` and `delete()` always return a count, and a failure is reported through that same return value rather than by raising, so a client never has to wrap a call in its own try block. The four methods share one validation helper, so the rule is stated once instead of four times and a caller sees identical wording whichever method it called. I also comment for the reader who arrives without any context: the docstrings record that `authSource` has to stay at `admin` or authentication fails no matter how correct the password is, that `update()` reports `modified_count` rather than `matched_count` because the number modified is what was actually asked for, and that `delete()` refuses an empty query, because the shorthand that harmlessly means "everything" to `read()` would empty ten thousand records in one call with no confirmation and no undo.

Adaptability then showed up in a place I had not planned for. Because `RESCUE_PROFILES` drives the radio button labels, the queries, and the chart titles from one definition, adding a fourth rescue type is a new dictionary entry rather than a new button, a new callback, and a new query written by hand, and no button can ever end up labelled as one rescue type while carrying the value of another.

The advantage of working this way was that the two projects compounded instead of competing. I started Project Two with a database layer that was already written, already validated, and already tested, so the only new work was the work that was genuinely new. As for what else the module could do, it takes its username, password, host, database, and collection as constructor arguments, so nothing about it is bound to this dashboard or to this data set. A nightly reporting script that mails outcome counts, a batch importer that loads a new month of shelter records, an admin tool that corrects a misspelled breed across the collection: all three import the same file and inherit the same validation, and pointing it at a different collection is an argument rather than an edit. The one change I would make before reusing it anywhere real is reading the credentials from the environment instead of passing them in from source, and even that is a change to the caller, not to the module.

### How do you approach a problem as a computer scientist?

I approach it by treating the specification as a claim to be checked rather than as a set of instructions to be followed.

The Grazioso Salvare requirements arrived as a table of three rescue types, each with a list of preferred breeds, a required sex, and an age window in weeks. Before I wrote a single query I went and looked at what the database actually held, and that step is the reason this project works. The specification asks for the Chesapeake Bay Retriever and the Doberman Pinscher. The Austin Animal Center records those breeds as "Chesa Bay Retr" and "Doberman Pinsch". A query written faithfully from the specification wording matches zero of either, and it fails silently, because an empty result set looks exactly like a rescue profile that happens to have no candidates today.

The second finding was larger. The shelter records compound breeds such as "German Shepherd Mix" and "Labrador Retriever/Newfoundland", so an exact match on "German Shepherd" finds the 26 records spelled precisely that way and misses the 241 filed as "German Shepherd Mix", which are the same kind of dog to the client. Matching each specification breed name as a substring fixed the spelling problem and the compound problem at once, and across the three profiles it is the difference between 17, 5, and 4 candidate dogs and 25, 19, and 32 of them. From there I encoded the client's table as data rather than as three near-identical query functions, indexed the field the filters run against, and confirmed with `.explain("executionStats")` that the winning plan reports `IXSCAN` instead of `COLLSCAN`, so MongoDB jumps to the matching entries rather than reading all ten thousand documents.

What differed from previous courses is that this was the first assignment where the deliverable was a system rather than a program. Earlier courses handed me a problem statement and asked for one artifact that solved it. This one handed me a client requirements document and expected three layers, a database, a middleware module, and a presentation layer, each with a contract the others depend on, and a real data set that disagreed with the requirements document in two places. Testing had to change to match. I wrote 157 assertions that run with no database at all, by replacing PyMongo's `MongoClient` with one backed by the source CSV and drawing the mock boundary there and nowhere else, so the real `AnimalShelter` class still runs its own validation and projection handling and the real Plotly still returns a genuine figure whose slice values can be summed. I also broke the code on purpose to confirm the suite fails when it should rather than passing regardless. Even then, one defect was only visible once rendered: a result holding exactly ten breeds collapsed one of them into a slice labelled "All other breeds" that contained a single breed, which was correct and simply worse than it needed to be, and I found it by looking at the chart rather than by an assertion.

For future client requests I would keep that same order. Profile the data before writing any query, because the client's vocabulary and the database's vocabulary are rarely the same one. Encode the client's rules as data in a single place, so the interface, the queries, and the labels cannot drift apart from each other. Index the fields the client filters on, then verify the index is actually being used instead of assuming it. Keep client-specific rules out of shared middleware, so the next project can build on that middleware rather than fork it. And deploy the result and look at it, because some defects will never trip an assertion.

### What do computer scientists do, and why does it matter?

Computer scientists take work that a person can do but should not have to repeat, and turn it into something that can be run again correctly. The interesting word there is "again". Doing a job once by hand is merely tedious. Doing it every single time the underlying data changes is the actual problem, and that is the one that gets solved by writing software.

For Grazioso Salvare, the manual version of this job is reading roughly ten thousand outcome records and checking three separate attributes, breed, sex, and age in weeks, against three training profiles that disagree with each other on all three. That is a full day of careful work that produces a list, and the list is stale as soon as the shelter publishes new outcomes. The dashboard reduces it to a single click, it does so without requiring the person clicking to know any MongoDB query syntax, and it costs the same on the tenth refresh as it did on the first.

The part I would actually point to, though, is the part the client could not have done for themselves. They gave me a specification, and I found that two of the breeds it names appear nowhere in the data under those names, and that matching breeds exactly discards most of the candidates because the shelter records crosses and mixes far more often than pure breeds. Correcting that moved the three profiles from 26 candidate dogs to 76. Those fifty dogs were always in the database. They were simply unreachable by any query written the way the specification described, and for a company whose entire business is training rescue animals, fifty is not a rounding error. It is fifty animals that can be assessed and placed rather than overlooked, and finding them required someone to check the requirements against reality instead of implementing them faithfully.

The last thing that matters is what happens after I hand the work over. Because the rescue profiles are encoded as data in one dictionary that the buttons, the queries, and the chart titles all read from, a fourth training program is a new entry in that dictionary. Grazioso Salvare's needs will change, and the tool can change with them instead of being replaced. Building something the next person can extend is a large part of what the work is for.

## Contact

Michael Soto  
SNHU Codio Username: MSOTO747691373  
CS-340: Client/Server Development  
Southern New Hampshire University
