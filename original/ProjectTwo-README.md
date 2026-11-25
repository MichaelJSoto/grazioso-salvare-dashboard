# Grazioso Salvare Dashboard: Identifying Search and Rescue Candidates in the Austin Animal Center Data Set

**Michael Soto**  |  SNHU Codio Username: MSOTO747691373  
CS-340: Client/Server Development  |  August 16, 2026

## About the Project

The Grazioso Salvare Dashboard is a Dash web application that identifies candidate search and rescue dogs among the roughly 10,000 Austin Animal Center outcome records held in MongoDB. Four radio buttons apply the client's three rescue training profiles or return the unfiltered view, and every widget on the page answers the same selection: the data table, a breed distribution pie chart, and a geolocation map. The whole application is one Jupyter notebook, ProjectTwoDashboard.ipynb, holding a single code cell.

It is the top tier of a three-layer application. MongoDB holds the records at the base. CRUD_Python_Module.py, the AnimalShelter class written for Project One, sits in the middle and owns every database call. The notebook sits above both and never imports PyMongo itself, which is what keeps the presentation layer separated from the database layer.

That separation was tested rather than assumed. Building this dashboard on top of the Project One module required exactly one change to it: read() gained an optional projection argument. No Grazioso Salvare business rule was added to the module, because a file that describes itself as holding no application-specific logic stops being reusable the moment one client's breed lists are written into it.

## Motivation

Grazioso Salvare is an international rescue-animal training company. Finding candidates by hand means reading through ten thousand outcome records and checking three separate attributes, breed, sex, and age in weeks, against three different training profiles that disagree with each other on all three. Doing that once is tedious. Doing it every time the shelter data is refreshed is the actual problem.

The dashboard reduces that work to a single click, and it does so without requiring the person clicking to know any MongoDB query syntax. The three profiles are encoded once, in one dictionary, and the interface reads its own button labels out of that same definition. Adding a fourth rescue type later is a new entry in that dictionary rather than a new callback, a new button, and a new query written by hand.

## Required Functionality

The specification asks for four things: interactive filter options, an interactive data table, a geolocation chart, and one additional chart, with the client's logo and a unique identifier present throughout. All four are implemented and all four respond to the same filter selection.

### The Four Interactive Filter Options

A dcc.RadioItems component offers Water Rescue, Mountain or Wilderness Rescue, Disaster or Individual Tracking, and Reset. The options are generated from the RESCUE_PROFILES dictionary rather than typed out, so a button can never be labelled as one rescue type while carrying the value of another.

Each profile encodes the row of the Rescue Type and Preferred Dog Breeds table that belongs to it. Reset carries a value that is deliberately not a key in that dictionary, which is what makes the query builder fall through and return the empty query document. Reset therefore travels the identical code path as the other three options instead of being handled as a special case, and the unfiltered view is reached the same way at start-up as it is by clicking the button.

### The Interactive Data Table

A Dash DataTable renders whatever the selected filter returned. It pages ten rows at a time, because ten thousand rows cannot be scrolled usefully; it sorts across multiple columns; and it carries a per-column filter row so the client can narrow a rescue profile further without losing the profile already applied. One row can be selected at a time, which is what the geolocation chart needs, and columns can be selected to highlight them.

The table is read-only. This dashboard reports on shelter outcomes and letting a viewer edit or delete rows would imply the database changes along with the table, which it does not. Column headings are rewritten for a reader, so the stored field sex_upon_outcome displays as Sex at Outcome, while each column's underlying id stays exactly as stored so that sorting and filtering still address the real field.

### The Charts

The geolocation chart is a Dash Leaflet map that plots the selected animal, with the breed in a tooltip and the name in a popup. It centers on that animal rather than on the fixed Austin coordinate, because at zoom level ten the viewport covers only part of Travis County, and a record from the south side of the city would otherwise fall outside the view and its marker would never appear on screen.

The second chart is a Plotly Express pie chart of breed distribution. It reports how many animals and how many distinct breeds are in the current view, and it labels each slice with both a count and a percentage, because a percentage alone is ambiguous on a small result set where one dog can be four percent of the total.

The unfiltered view spans 817 distinct breeds, and a pie chart with 817 slices is a solid ring with an unreadable legend. The nine largest breeds are therefore charted individually and the remainder gathered into one slice, with a line beneath the chart stating how many breeds were grouped so that nothing is hidden from the reader. Each rescue profile returns between nine and fifteen distinct breeds, so the grouping does nothing at all in the three views where the client needs the detail.

### How the Widgets Are Connected

Only one of the four callbacks queries MongoDB. It listens to the radio buttons and writes the table's data. The other three listen to the table's derived_virtual_data property, which is the set of rows the table is currently displaying.

Wiring it this way means one database round trip feeds every widget on the page. It also means both charts respond to the table's own sorting and filter row as well as to the radio buttons, so typing into the table's Breed filter redraws the pie chart and moves the map, which is a stronger reading of the requirement that charts respond to inputs from other controls than wiring them straight to the radio buttons would have been.

## Tools Used and Why

### MongoDB as the Model

MongoDB is a document database. It stores BSON documents, which are ordered key and value collections, and PyMongo hands each one back to Python as an ordinary dictionary. That single property is the reason it suits this application: no object relational mapper, no schema definition, and no type translation layer sits between the query and the data. A record leaves the database as a dict, and Pandas builds a dataframe from a list of them directly.

Five further capabilities were used specifically here:

- **Queries are themselves documents.** A MongoDB query is a dictionary, so {'animal_type': 'Dog'} is simultaneously valid Python and a valid query. build_rescue_query() returns a plain dict and hands it to read() without serializing anything or building a query string, which means the queries can be unit tested as data structures without a database present.
- **A flexible schema.** The Austin Animal Center CSV was imported with mongoimport using --headerline, with no schema defined beforehand and no table created. Documents in the collection are also free to differ from one another, which is why the dashboard pins its column list to the unfiltered load rather than trusting each result to carry the same fields.
- **Indexes and the query planner.** The index on breed created in the Module Three milestone is what the three rescue filters run against. Verified with .explain("executionStats"), the winning plan reports IXSCAN rather than COLLSCAN, so MongoDB jumps to the matching entries instead of reading all ten thousand documents.
- **Server-side projection.** MongoDB applies a projection before sending anything back, so an excluded field never crosses the connection. The dashboard uses {'\_id': 0} to ask for documents without their ObjectId, which a Dash DataTable cannot render, rather than fetching ten thousand ObjectIds and discarding them in Pandas afterward.
- **Role-based authentication.** The aacuser account holds readWrite on the aac database and nothing else, which follows the principle of least privilege: the dashboard can do everything it needs and nothing more.

### Dash as the View and the Controller

Dash is a Python framework for building web applications, layered on Flask for the web server, React for the browser rendering, and Plotly for the charts. It supplies both the view and the controller halves of the MVC pattern, and it does so without requiring a line of JavaScript, HTML, or CSS to be written, which is what makes a full-stack application achievable in a single Python file.

The view is app.layout, a tree of Python objects that Dash renders as HTML in the browser. html.Div is a div, dcc.RadioItems is a set of radio buttons, and each component carries an id that names it.

The controller is the set of functions decorated with @app.callback. A callback declares which component property it reads and which it writes, and Dash builds a dependency graph from those declarations. Nothing polls and nothing is refreshed by hand: changing the table's data automatically re-runs every callback that reads from the table, which is precisely the mechanism that lets one database query redraw three widgets.

One consequence of that graph is worth stating, because it shaped the code. Because Dash runs every callback once when the page first loads, before any component has reported its state, each callback receives None on that first pass and has to answer it. An uncaught exception inside a callback replaces the entire dashboard with a red error box rather than breaking only the widget that raised, so every callback here guards its empty cases and returns a sentence instead.

### Supporting Libraries

- **Pandas.** The translation layer between the database types and the Dash component types. It receives a list of dictionaries from the CRUD module and produces both the records a DataTable consumes and the value counts the pie chart is built from.
- **Plotly Express.** Draws the breed distribution pie chart in one call, px.pie(), while still allowing the trace and layout to be adjusted afterward.
- **Dash Leaflet.** Supplies the geolocation chart. It wraps the Leaflet mapping library as Dash components, so a map with a tile layer, a marker, a tooltip, and a popup is built from the same nested Python objects as the rest of the layout.
- **JupyterDash.** Runs the Dash application from inside JupyterLab, which is what the Codio virtual lab provides. JupyterDash.infer_jupyter_proxy_config() is what lets the dashboard be reached through the Codio proxy.
- **base64 and os.** Encode the client logo directly into the image tag. A Dash application serves files only from an assets directory, and the Codio workspace has none, so the PNG is read from disk and embedded inline.
- **re.** Escapes each breed name before it is built into the regular expression the breed queries use, so a name containing a regular expression character could never change what a query means.

### Resources Accessed

- [Dash Core Components, for the RadioItems component](https://dash.plotly.com/dash-core-components)
- [Dash DataTable: Sorting, Filtering, Selecting, and Paging Natively](https://dash.plotly.com/datatable/interactivity)
- [Dash Leaflet documentation](https://www.dash-leaflet.com/)
- [Plotly Express pie charts](https://plotly.com/python/pie-charts/)
- [PyMongo documentation](https://pymongo.readthedocs.io/en/stable/)
- [MongoDB Manual: query documents](https://www.mongodb.com/docs/manual/tutorial/query-documents/)
- [MongoDB Manual: database profiler](https://www.mongodb.com/docs/manual/tutorial/manage-the-database-profiler/)
- [PEP 8, the style guide for Python code](https://peps.python.org/pep-0008/)
- [Make a README](https://www.makeareadme.com/)

Course materials used: the CS 340 Dashboard Specifications Document, which supplies the Rescue Type and Preferred Dog Breeds table and the prototype layout; the CS 340 Module Six Dashboard Sample Walkthrough; Mastering MongoDB 6.x, Chapter 5, for query construction; and the Austin Animal Center Outcomes data set, City of Austin Texas Open Data Portal, https://doi.org/10.26000/025.000001.

## Getting Started

### Steps Taken to Complete the Project

- **1. Transcribed the client's rules.** The Rescue Type and Preferred Dog Breeds table was written into the notebook as a RESCUE_PROFILES dictionary, one entry per rescue type, each holding its breed list, required sex, and age window in weeks. Encoding the table as data rather than as three near-identical query functions is what lets the filter options, the queries, and the chart titles all read from one definition.
- **2. Verified those breed names against the data before writing any queries.** This step found the defect described under Challenges below, and finding it first is the reason the filters return useful result sets rather than nearly empty ones.
- **3. Extended the Project One CRUD module by exactly one argument.** read() gained an optional projection parameter, defaulting to None. The starter code comment asks for it, it is generic rather than client-specific, and it is backward compatible, so every Project One call site still works unchanged.
- **4. Wrote the query builder.** build_rescue_query() turns a profile key into a MongoDB query document, and query_rescue_candidates() passes that document to the CRUD module and frames the result. Those two functions are the only path to the database after start-up, so every redraw on the page can be traced back to one call.
- **5. Built the layout.** The logo wrapped in an anchor tag to the client home page, the unique identifier in both the header and the footer, the radio buttons, a summary line, the data table, and the two charts side by side.
- **6. Wired the four callbacks.** One queries the database from the radio buttons; the other three read the table's rendered rows to draw the pie chart, draw the map, and highlight selected columns.
- **7. Tested the whole notebook offline before running it.** See the Tests section below.
- **8. Deployed in Codio and captured the five screenshots.** Reviewing the rendered result found one further defect, described last under Challenges, which offline testing could not have caught.

### Challenges and How They Were Overcome

- **The specification names breeds that do not exist in the data set.** The Dashboard Specifications Document asks for the Chesapeake Bay Retriever and the Doberman Pinscher. The Austin Animal Center records those breeds as "Chesa Bay Retr" and "Doberman Pinsch". A query written from the specification wording matches zero of either. Both spellings are now listed in the profiles, and the Disaster or Individual Tracking screenshot shows rows reading "Doberman Pinsch", which is the evidence that the abbreviation is what the collection actually holds.
- **An exact breed match silently discards most of the candidates.** The data set records compound breeds such as "German Shepherd Mix" and "Labrador Retriever/Newfoundland". An exact match on "German Shepherd" finds the 26 records spelled precisely that way and misses the 241 filed as "German Shepherd Mix", which are the same kind of dog to the client. Matching each specification breed name as a substring, using a single regular expression built from the escaped names, fixes both this and the spelling problem at once. Across the three profiles it is the difference between 17, 5, and 4 candidate dogs and 25, 19, and 32 of them.
- **A filter change left the table showing nothing.** Dash keeps page_current and selected_rows when a table's data changes. Moving from the unfiltered ten thousand records to the nineteen record Mountain profile left the table parked on page forty, rendering an empty page, and left a remembered row selection pointing past the end of the new, shorter result set. The filter callback now returns both properties reset alongside the data, which is why every filter click lands on page one with the first dog already plotted.
- **The pie chart callback ran twice for one click.** Adding the radio buttons as a second Input made the chart redraw once for the button and again for the resulting data change, briefly drawing the previous filter's data underneath the new filter's title. Reading the radio value as State instead removes the second trigger while still giving the callback the value it needs for the title.
- **A pie chart of 817 breeds is unreadable.** The unfiltered view produced a solid ring and a legend hundreds of entries long. Charting the nine largest breeds individually and grouping the rest solved it, with a caption stating how many were grouped so the collapsing is disclosed rather than silent.
- **That grouping then misfired on a result with exactly ten breeds.** The Mountain or Wilderness Rescue profile returns ten distinct breeds, one past the nine slice limit, so the chart replaced a named breed with a slice labelled "All other breeds" that contained a single breed. It drew the same ten wedges either way and told the reader less, and the caption read "1 rarer breeds". The test now compares against the limit plus one, so collapsing happens only when it genuinely removes slices. This one was found by looking at the rendered chart rather than by an assertion, because the output was correct and merely worse than it needed to be. The test suite now covers this case as well.
- **The ObjectId column crashes the data table.** MongoDB returns an \_id field that a Dash DataTable cannot render. The starter code fetches it and drops the column in Pandas afterward. Adding a projection to read() lets the server be asked not to send the field at all, which is the same result for less work on every one of ten thousand documents.
- **Keeping the client's rules out of shared middleware.** The obvious place to put three rescue queries is the CRUD module, beside the database code they use. Doing so would have contradicted that module's own stated design rule and made it single purpose. The profiles live in the notebook instead, and the module needed only one generic change for Project Two as a result.

### Running It Yourself

- Confirm the database and the account before involving Python. Connect with mongosh --username aacuser --password REDACTED --authenticationDatabase admin, then run use aac and db.animals.countDocuments(). A count of 10,000 means the data and the account are both ready. The account must live in admin, not in aac, or authentication fails no matter how correct the password is.
- Place ProjectTwoDashboard.ipynb, CRUD_Python_Module.py, Grazioso Salvare Logo.png, and test_dashboard.py in the same directory. The notebook resolves both the import and the logo from its own folder.
- Run python test_dashboard.py before opening the notebook. It needs no database, because it builds its own stand-in collection from aac_shelter_outcomes.csv, the data set Codio preloads into that same directory. It reports PASSED: 157 assertions in a few seconds, and a failure names the broken behavior directly, which is faster to read than a dashboard that renders but is quietly wrong.
- Confirm the CRUD module is the Project Two revision. Its read() method must accept a projection argument. The Project One copy raises TypeError: read() takes 2 positional arguments but 3 were given on the first query.
- Open the notebook and choose Kernel \> Restart Kernel and Run All Cells. The restart matters: Python caches imported modules, so without it an updated CRUD module stays invisible to the notebook.
- Read the verification block the cell prints before the dashboard appears. It reports the record count, the position of every column the callbacks depend on, and the number of candidates each of the three rescue profiles returns. Water Rescue should report 25, Mountain or Wilderness Rescue 19, and Disaster or Individual Tracking 32.
- The dashboard opens in a JupyterLab tab labelled Dash (port: 8054). If that port is held by an earlier run, change the port argument on the final line.

## Installation

Every tool below is preinstalled in the Codio virtual lab used for this course. The versions listed are the ones this dashboard was developed and tested against. No pip install step is required in Codio.

- Python 3.11.2
- MongoDB 4.4 with the mongo shell and mongoimport
- PyMongo, the official MongoDB driver for Python
- Dash, with dash-core-components, dash-html-components, and dash-table
- jupyter-dash, for running Dash inside JupyterLab
- dash-leaflet, for the geolocation chart
- Plotly, for the pie chart
- Pandas, for the dataframe layer

## Usage

### Code Example

The path from a radio button to a rendered table is three steps. Each commented value below is an actual result from the deployed dashboard:

```python
from CRUD_Python_Module import AnimalShelter

shelter = AnimalShelter('aacuser', 'REDACTED')

# A profile key becomes a MongoDB query document.
build_rescue_query('water')
# {'animal_type': 'Dog',
#  'breed': {'$regex': 'Labrador\\ Retriever|Chesa\\ Bay\\ Retr|...',
#            '$options': 'i'},
#  'sex_upon_outcome': 'Intact Female',
#  'age_upon_outcome_in_weeks': {'$gte': 26.0, '$lte': 156.0}}

# Reset is not a profile key, so it falls through to match-everything.
build_rescue_query('reset')
# {}

# The query goes to the Project One module, which is unchanged apart
# from the projection argument.  {'_id': 0} drops the ObjectId that
# a DataTable cannot render, on the server rather than in Pandas.
len(shelter.read(build_rescue_query('water'), {'_id': 0}))
# 25
len(shelter.read(build_rescue_query('mountain'), {'_id': 0}))
# 19
len(shelter.read(build_rescue_query('disaster'), {'_id': 0}))
# 32
len(shelter.read({}, {'_id': 0}))
# 10000
```

### Tests

Running the dashboard needs Dash, Dash Leaflet, Plotly, and a live MongoDB server at the same time. Three of those four are ordinary libraries a test can import. The fourth is a running server, and that is the only one this suite replaces.

The boundary is drawn there deliberately. Standing in for Dash would mean the layout assertions proved only that a stand-in had recorded the arguments handed to it, and standing in for Plotly would mean the pie chart totals were checked against the test's own bookkeeping rather than against a chart. Running the real libraries instead means px.pie() returns a genuine figure whose slice values can be summed, and the DataTable validates every property the notebook sets at the moment it is constructed. What is replaced is PyMongo's MongoClient, swapped for one backed by the source CSV, so AnimalShelter itself is the real class and its validation, its projection handling, and its cursor conversion all run as written.

The code under test is extracted from ProjectTwoDashboard.ipynb rather than transcribed, so the file being tested is the file being submitted rather than a copy that could drift from it. The suite is test_dashboard.py, included in the submitted folder, and it is run with a single command:

```python
python test_dashboard.py
# ...
# PASSED: 157 assertions
```

One hundred fifty-seven assertions pass. They cover, among other things:

- Each rescue profile returns 25, 19, and 32 dogs across 9, 10, and 15 distinct breeds, and the unfiltered query returns 10,000 records across 817 breeds.
- No cats or other animal types appear in any rescue result.
- Every returned dog is the sex the profile requires, falls inside its age window in weeks, and carries a breed the profile actually asks for.
- Every returned dog has map coordinates, so the geolocation chart never fails to draw for any reachable selection.
- The pie chart slices always total the number of rows in the table, whether or not the rare breeds were grouped, and the caption discloses the number grouped.
- The filter callback always resets the page and the selected row, and its summary line always states the count and names the filter.
- Every callback survives the None and empty inputs it receives on first paint, and the map survives a cleared selection and a stale row index left over from a previous filter.
- An unrecognized filter value degrades to the unfiltered view rather than raising inside a callback.
- The CRUD module rejects a non-dictionary query, applies the projection it is given, refuses to delete on an empty query, and refuses an update that mixes operators with bare field names.
- The logo carries exactly one anchor to the client home page, the unique identifier appears twice, and the data table is read-only with paging, multi-column sorting, a filter row, and single row selection.

The suite was also checked by breaking the code on purpose, to confirm that it fails when it should rather than passing no matter what. The ten breed grouping case described under Challenges is one of the behaviors it covers.

What this approach still cannot test is the live database connection and the browser rendering, both of which are confirmed by the screenshots below.

### Screenshots

The five captures below are the deployed dashboard in Codio. Each contains the Grazioso Salvare logo and the unique identifier, which appears in both the header and the footer because the page is taller than one screen. The italic line directly above the data table names the active filter and the number of records the query returned, so each figure states its own state.

![Figure 1](screenshots/01-initial-load.png)

*Figure 1. The starting state of the dashboard, before any filter has been applied. The four interactive filter options sit beneath the logo with Reset selected, the data table holds all 10,000 records across 1,000 pages, the pie chart reports 817 distinct breeds with the nine largest charted individually, and the geolocation chart plots the first record in the table.*

![Figure 2](screenshots/02-water-rescue.png)

*Figure 2. Water Rescue applied. The query returns 25 candidate dogs across 3 pages, every row a Dog and every one an Intact Female between 26 and 156 weeks old. The Breed column shows the substring match working: alongside Labrador Retriever and Labrador Retriever Mix are crosses such as Chinese Sharpei/Labrador Retriever and German Shepherd/Labrador Retriever, none of which an exact match on the specification wording would have found. All 9 breeds are charted individually.*

![Figure 3](screenshots/03-mountain-or-wilderness-rescue.png)

*Figure 3. Mountain or Wilderness Rescue applied. The query returns 19 candidate dogs across 2 pages, all Intact Males between 26 and 156 weeks. German Shepherd Mix is the largest group at 6 of the 19, which is the clearest evidence for the substring match: an exact query on "German Shepherd" would have excluded every one of them and reduced this profile to 5 dogs. The 10 distinct breeds are each named in the legend.*

![Figure 4](screenshots/04-disaster-or-individual-tracking.png)

*Figure 4. Disaster or Individual Tracking applied. The query returns 32 candidate dogs across 4 pages, Intact Males between 20 and 300 weeks, which is the widest of the three age windows. Three rows read Doberman Pinsch, and one reads Doberman Pinsch Mix, the abbreviation the Austin Animal Center uses in place of the specification's Doberman Pinscher. The 15 distinct breeds exceed the nine slice limit, so the 6 rarest are grouped and the caption beneath the chart says so.*

![Figure 5](screenshots/05-reset.png)

*Figure 5. Reset applied. Every widget has returned to its original unfiltered state: 10,000 records across 1,000 pages, the same 817 breed distribution, and the map back on the first record. Comparing this figure with Figure 1 shows the two are identical, which is the behavior the specification asks Reset to demonstrate.*

## Roadmap/Features

Project Two completes the application the course set out to build. MongoDB holds the data, the Project One CRUD module reaches it, and this dashboard presents it. Three extensions follow naturally from how it is written:

- **A fourth rescue type is a dictionary entry.** Because the radio options, the queries, and the chart titles are all read from RESCUE_PROFILES, adding a profile requires no new callback, no new button, and no new query.
- **The credentials should move out of the source.** The username and password are hardcoded because the project asks for it, which is acceptable for a classroom prototype and not otherwise: anything written there is readable by everyone who can open the notebook. AnimalShelter already takes them as constructor arguments, so reading them from the environment is a change to the caller, not to the module.
- **The breed matching could be made explicit rather than inferred.** Matching on substrings is the right answer given a data set whose breed field is free text. A collection that stored a normalized breed identifier alongside the recorded string would let the same filters run as exact matches on an indexed field, which would be both faster and unambiguous.

## Contact

Michael Soto  
SNHU Codio Username: MSOTO747691373  
CS-340: Client/Server Development  
Southern New Hampshire University
