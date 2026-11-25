"""Test harness for the Grazioso Salvare dashboard.

Course : CS-340 Client/Server Development
Author : Michael Soto
Module : Project Two
Date   : August 16, 2026

Running the dashboard normally needs Dash, Dash Leaflet, Plotly and a live
MongoDB server at the same time.  Three of those four are ordinary
libraries that a test can import.  The fourth is a running server, and
that is the one thing a test cannot honestly conjure, so it is the only
thing this file replaces.

The boundary is drawn there on purpose.  Substituting Dash would mean
the layout assertions only proved that a fake recorded the arguments it
was handed, and substituting Plotly would mean the pie chart totals were
checked against the harness's own bookkeeping rather than against a
chart.  Using the real libraries means px.pie() returns a real Figure
whose values can be summed, and DataTable validates every property the
notebook sets at the moment it is constructed.

What is replaced is pymongo's MongoClient, swapped for one backed by
aac_shelter_outcomes.csv.  AnimalShelter itself is the real class from
CRUD_Python_Module.py, so its argument validation, its optional
projection handling and its cursor-to-list conversion all run for real.

The code under test is extracted from ProjectTwoDashboard.ipynb itself
rather than copied here, so this file tests the notebook that is being
submitted rather than a transcription of it that could drift from it.

Usage:
    python test_dashboard.py

Exits 0 when every assertion passes and 1 on the first failure, so it
can be used as a build step as well as read as a report.
"""

import json
import math
import os
import re
import sys
import warnings

warnings.filterwarnings('ignore')

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
NOTEBOOK = os.path.join(HERE, 'ProjectTwoDashboard.ipynb')
CSV = os.path.join(HERE, 'aac_shelter_outcomes.csv')

# The Codio collection stores the source CSV's unnamed first column under
# this name, which is why the deployed data table shows a "Rec Num"
# heading.  Renaming it here is what makes the column list this harness
# produces identical to the one the dashboard produced in Codio.
CSV_INDEX_COLUMN = 'Unnamed: 0'
RECORD_NUMBER_FIELD = 'rec_num'

EXPECTED_COLUMNS = [
    'rec_num', 'age_upon_outcome', 'animal_id', 'animal_type', 'breed',
    'color', 'date_of_birth', 'datetime', 'monthyear', 'name',
    'outcome_subtype', 'outcome_type', 'sex_upon_outcome', 'location_lat',
    'location_long', 'age_upon_outcome_in_weeks',
]

# The counts the README and every screenshot report.  Written here as the
# expectation rather than read back from the code, so a change to a breed
# list fails this suite instead of quietly redefining what "correct" is.
EXPECTED_TOTAL = 10000
EXPECTED_DISTINCT_BREEDS = 817
EXPECTED_PROFILE_COUNTS = {'water': 25, 'mountain': 19, 'disaster': 32}
EXPECTED_PROFILE_BREEDS = {'water': 9, 'mountain': 10, 'disaster': 15}


# ---------------------------------------------------------------- report

class Results(object):
    """Counts assertions and stops the run on the first failure.

    A test suite that reports a total is only worth reading if the total
    is earned, so this counts individual checks rather than test
    functions, and refuses to continue past a failure rather than
    tallying a pass rate.
    """

    def __init__(self):
        self.passed = 0
        self.section = None

    def heading(self, title):
        self.section = title
        print("\n%s" % title)
        print("-" * len(title))

    def check(self, condition, description):
        """Record one assertion."""
        if not condition:
            print("  FAIL  %s" % description)
            print("\nFAILED in section: %s" % self.section)
            print("%d assertion(s) had passed before this one." % self.passed)
            sys.exit(1)
        self.passed += 1
        print("  ok    %s" % description)

    def equal(self, actual, expected, description):
        """Record one assertion, reporting both values when it fails."""
        if actual != expected:
            print("  FAIL  %s" % description)
            print("        expected: %r" % (expected,))
            print("        actual:   %r" % (actual,))
            print("\nFAILED in section: %s" % self.section)
            print("%d assertion(s) had passed before this one." % self.passed)
            sys.exit(1)
        self.passed += 1
        print("  ok    %s" % description)


results = Results()


# ------------------------------------------------- the stand-in database

def load_documents():
    """Return the CSV as a list of documents shaped like the collection.

    mongoimport --headerline turns each CSV row into one document and
    gives every document an _id.  Both are reproduced here: the _id
    because the dashboard's {'_id': 0} projection has nothing to remove
    without one, and so a test that the projection works would pass even
    if the projection were ignored.
    """
    from bson.objectid import ObjectId

    if not os.path.exists(CSV):
        raise SystemExit(
            "Cannot run: '%s' was not found beside this file.\n"
            "This harness builds its stand-in collection from that CSV "
            "rather than from a live server, so the file has to be "
            "present.  In Codio it is preloaded; otherwise copy it out "
            "of the course's Supporting Materials."
            % os.path.basename(CSV))

    frame = pd.read_csv(CSV)
    frame = frame.rename(columns={CSV_INDEX_COLUMN: RECORD_NUMBER_FIELD})

    documents = []
    for record in frame.to_dict('records'):
        # An empty CSV cell arrives from Pandas as NaN.  mongoimport
        # writes an empty string instead, which is what the deployed data
        # table shows as a blank cell, so text fields follow that and the
        # numeric fields keep NaN for the missing-coordinate case the map
        # callback guards against.
        document = {'_id': ObjectId()}
        for key, value in record.items():
            if isinstance(value, float) and math.isnan(value):
                if key in ('location_lat', 'location_long',
                           'age_upon_outcome_in_weeks'):
                    document[key] = value
                else:
                    document[key] = ''
            else:
                document[key] = value
        documents.append(document)
    return documents


def matches(document, query):
    """Return True when a document satisfies a query document.

    Implements only the operators the dashboard actually sends: equality,
    $regex with $options, $gte, $lte and $exists.  Anything else raises
    rather than silently matching, because a query this harness cannot
    evaluate would otherwise report a wrong count as a correct one.
    """
    for field, condition in query.items():
        value = document.get(field)

        if not isinstance(condition, dict):
            if value != condition:
                return False
            continue

        for operator, operand in condition.items():
            if operator == '$regex':
                flags = re.IGNORECASE if 'i' in condition.get(
                    '$options', '') else 0
                if not isinstance(value, str):
                    return False
                if re.search(operand, value, flags) is None:
                    return False
            elif operator == '$options':
                continue
            elif operator == '$gte':
                if value is None or (isinstance(value, float)
                                     and math.isnan(value)):
                    return False
                if not value >= operand:
                    return False
            elif operator == '$lte':
                if value is None or (isinstance(value, float)
                                     and math.isnan(value)):
                    return False
                if not value <= operand:
                    return False
            elif operator == '$exists':
                if (field in document) != operand:
                    return False
            else:
                raise NotImplementedError(
                    "This harness does not implement the %r operator, so "
                    "it cannot evaluate the query it appeared in."
                    % operator)
    return True


def project(document, projection):
    """Apply a MongoDB projection to one document."""
    if not projection:
        return dict(document)
    excluding = [key for key, keep in projection.items() if not keep]
    if excluding:
        return {key: value for key, value in document.items()
                if key not in excluding}
    including = set(projection) | {'_id'}
    return {key: value for key, value in document.items()
            if key in including}


class FakeCollection(object):
    """The subset of a pymongo Collection that AnimalShelter calls."""

    def __init__(self, name, documents):
        self.name = name
        self._documents = documents

    def find(self, query, projection=None):
        return [project(document, projection)
                for document in self._documents
                if matches(document, query)]

    def find_one(self, query, sort=None):
        found = [document for document in self._documents
                 if matches(document, query)]
        if sort:
            for field, direction in reversed(sort):
                found.sort(key=lambda item: item.get(field),
                           reverse=direction < 0)
        return found[0] if found else None


class FakeDatabase(object):
    def __init__(self, name, documents):
        self.name = name
        self._documents = documents

    def __getitem__(self, collection):
        return FakeCollection(collection, self._documents)


class FakeAdmin(object):
    def command(self, name):
        # AnimalShelter pings here to turn a bad password into an error at
        # construction time rather than at the first query.  Answering it
        # means that real code path runs instead of being skipped.
        return {'ok': 1.0}


class FakeMongoClient(object):
    """Stands in for pymongo.MongoClient, and only for that."""

    def __init__(self, uri, *args, **kwargs):
        self.uri = uri
        self.admin = FakeAdmin()
        self._documents = load_documents()

    def __getitem__(self, database):
        return FakeDatabase(database, self._documents)


# ------------------------------------------------------ run the notebook

def read_notebook_source():
    """Return the source of the notebook's code cell."""
    with open(NOTEBOOK, 'r', encoding='utf-8') as handle:
        notebook = json.load(handle)

    for cell in notebook['cells']:
        if cell['cell_type'] == 'code' and cell['source']:
            return ''.join(cell['source'])
    raise RuntimeError("No code cell found in %s" % NOTEBOOK)


def execute_notebook():
    """Execute the notebook's code cell and return its namespace."""
    sys.path.insert(0, HERE)

    import CRUD_Python_Module
    # The one substitution.  Patching the name inside the CRUD module
    # rather than the class itself leaves every line of AnimalShelter
    # running for real, including __init__ and its ping.
    CRUD_Python_Module.MongoClient = FakeMongoClient

    from jupyter_dash import JupyterDash
    # Neither of these can run outside JupyterLab, and the notebook is
    # correct to call them: run_server is how a Dash app starts in the
    # Codio environment this was built for.  They are silenced here, not
    # removed from the notebook.
    JupyterDash.infer_jupyter_proxy_config = staticmethod(lambda: None)
    JupyterDash.run_server = lambda self, *args, **kwargs: None

    namespace = {'__name__': '__notebook__'}
    exec(compile(read_notebook_source(), NOTEBOOK, 'exec'), namespace)
    return namespace


# ------------------------------------------------------------- the tests

def report_environment():
    """Print what actually got imported.

    The point of this harness is that the libraries are real, so the
    versions are printed rather than asserted quietly.  If any of these
    were ever swapped for a stand-in, this block is where it would show.
    """
    import dash
    import dash_leaflet
    import plotly
    import pymongo

    print("Libraries under test (real packages, not stand-ins)")
    print("-" * 50)
    print("  dash          %s" % dash.__version__)
    print("  dash-leaflet  %s" % dash_leaflet.__version__)
    print("  plotly        %s" % plotly.__version__)
    print("  pymongo       %s" % pymongo.version)
    print("  pandas        %s" % pd.__version__)
    print("  substituted:  MongoClient only, backed by %s"
          % os.path.basename(CSV))


def test_unfiltered_load(ns):
    results.heading("Unfiltered load")

    frame = ns['df']
    results.equal(len(frame), EXPECTED_TOTAL,
                  "retrieve-all returns %d records" % EXPECTED_TOTAL)
    results.equal(list(frame.columns), EXPECTED_COLUMNS,
                  "all 16 fields arrive in the collection's order")
    results.equal(frame['breed'].nunique(), EXPECTED_DISTINCT_BREEDS,
                  "unfiltered view spans %d distinct breeds"
                  % EXPECTED_DISTINCT_BREEDS)
    results.check('_id' not in frame.columns,
                  "the {'_id': 0} projection kept ObjectId off the wire")
    results.equal(ns['TABLE_COLUMN_IDS'], EXPECTED_COLUMNS,
                  "column order is pinned from the unfiltered load")


def test_crud_module_contract(ns):
    results.heading("CRUD module contract")

    shelter = ns['shelter']

    results.check(isinstance(shelter.read({}), list),
                  "read() returns a list rather than a cursor")
    results.check('_id' in shelter.read({'animal_id': 'A746874'})[0],
                  "read() without a projection returns whole documents")
    results.check('_id' not in shelter.read(
        {'animal_id': 'A746874'}, {'_id': 0})[0],
        "read() applies the projection it is given")
    results.equal(shelter.read(None), [],
                  "read(None) is rejected and returns an empty list")
    results.equal(shelter.read('not a dict'), [],
                  "read() rejects a non-dictionary query")
    results.equal(shelter.read({}, 'not a dict'), [],
                  "read() rejects a non-dictionary projection")
    results.equal(shelter.delete({}), 0,
                  "delete() refuses an empty query instead of emptying "
                  "the collection")
    results.equal(shelter.update({'animal_id': 'A746874'},
                                 {'$set': {'name': 'x'}, 'name': 'y'}), 0,
                  "update() rejects mixed $ operators and bare fields")


def test_query_builder(ns):
    results.heading("Query builder")

    build = ns['build_rescue_query']
    profiles = ns['RESCUE_PROFILES']

    results.equal(build(ns['RESET_VALUE']), {},
                  "Reset builds the match-everything query")
    results.equal(build('no such profile'), {},
                  "an unrecognised value degrades to match-everything")

    # The Rescue Type and Preferred Dog Breeds table, restated here from
    # the specification rather than read out of the notebook, so that a
    # profile edited by mistake fails rather than redefining the target.
    specification = {
        'water': ('Intact Female', 26.0, 156.0),
        'mountain': ('Intact Male', 26.0, 156.0),
        'disaster': ('Intact Male', 20.0, 300.0),
    }

    for key, (sex, low, high) in specification.items():
        query = build(key)
        results.equal(query['animal_type'], 'Dog',
                      "%s filters to dogs only" % key)
        results.equal(query['sex_upon_outcome'], sex,
                      "%s requires %s" % (key, sex))
        results.equal(query['age_upon_outcome_in_weeks'],
                      {'$gte': low, '$lte': high},
                      "%s uses the %g to %g week window" % (key, low, high))
        results.check('$regex' in query['breed'],
                      "%s matches breed as a pattern, not an exact string"
                      % key)
        results.equal(query['breed']['$options'], 'i',
                      "%s matches breed case-insensitively" % key)

        pattern = query['breed']['$regex']
        for breed in profiles[key]['breeds']:
            results.check(re.escape(breed) in pattern,
                          "%s escapes %r before using it in the pattern"
                          % (key, breed))


def test_profile_results(ns):
    results.heading("Rescue profile results")

    query_candidates = ns['query_rescue_candidates']
    profiles = ns['RESCUE_PROFILES']

    for key, expected in EXPECTED_PROFILE_COUNTS.items():
        frame = query_candidates(key)
        profile = profiles[key]

        results.equal(len(frame), expected,
                      "%s returns %d candidate dogs" % (key, expected))
        results.equal(frame['breed'].nunique(), EXPECTED_PROFILE_BREEDS[key],
                      "%s spans %d distinct breeds"
                      % (key, EXPECTED_PROFILE_BREEDS[key]))
        results.equal(sorted(set(frame['animal_type'])), ['Dog'],
                      "%s returns no cats or other animal types" % key)
        results.equal(sorted(set(frame['sex_upon_outcome'])),
                      [profile['sex']],
                      "%s returns only %s" % (key, profile['sex']))
        results.check(frame['age_upon_outcome_in_weeks'].min()
                      >= profile['min_weeks'],
                      "%s returns nothing below %g weeks"
                      % (key, profile['min_weeks']))
        results.check(frame['age_upon_outcome_in_weeks'].max()
                      <= profile['max_weeks'],
                      "%s returns nothing above %g weeks"
                      % (key, profile['max_weeks']))

        pattern = '|'.join(re.escape(breed) for breed in profile['breeds'])
        off_profile = [breed for breed in frame['breed']
                       if re.search(pattern, breed, re.IGNORECASE) is None]
        results.equal(off_profile, [],
                      "%s returns no breed outside its profile" % key)

        missing = frame[['location_lat', 'location_long']].isna().any(axis=1)
        results.equal(int(missing.sum()), 0,
                      "%s returns coordinates for every dog, so the map "
                      "always has something to plot" % key)

        results.equal(frame.columns.tolist(), EXPECTED_COLUMNS,
                      "%s keeps the pinned column order" % key)


def test_filter_callback(ns):
    results.heading("Filter callback")

    update_dashboard = ns['update_dashboard']

    for key, expected in list(EXPECTED_PROFILE_COUNTS.items()) + [
            (ns['RESET_VALUE'], EXPECTED_TOTAL)]:
        data, columns, selected_rows, page_current, summary = \
            update_dashboard(key)

        results.equal(len(data), expected,
                      "%s hands the table %d rows" % (key, expected))
        results.equal(page_current, 0,
                      "%s resets the table to page one" % key)
        results.equal(selected_rows, [0],
                      "%s selects the first row so the map has a subject"
                      % key)
        results.equal(columns, ns['TABLE_COLUMNS'],
                      "%s keeps the readable column headings" % key)
        results.check(format(expected, ',') in summary,
                      "%s summary states the record count" % key)
        results.check(ns['profile_label'](key) in summary,
                      "%s summary names the active filter" % key)
        results.check('CRUD Python module' in summary,
                      "%s summary credits the CRUD module" % key)


def figure_of(rendered):
    """Return the plotly Figure out of what update_graphs returned."""
    return rendered[0].figure


def caption_of(rendered):
    """Return the caption text out of what update_graphs returned."""
    return rendered[1].children.children


def test_pie_chart_callback(ns):
    results.heading("Pie chart callback")

    update_graphs = ns['update_graphs']
    query_candidates = ns['query_rescue_candidates']
    limit = ns['PIE_SLICE_LIMIT']

    import plotly.graph_objects as go

    for key in list(EXPECTED_PROFILE_COUNTS) + [ns['RESET_VALUE']]:
        rows = query_candidates(key).to_dict('records')
        rendered = update_graphs(rows, key)
        figure = figure_of(rendered)

        results.check(isinstance(figure, go.Figure),
                      "%s produces a real plotly Figure" % key)
        results.equal(int(sum(figure.data[0].values)), len(rows),
                      "%s pie slices total the %d rows in the table"
                      % (key, len(rows)))
        results.check(ns['profile_label'](key) in figure.layout.title.text,
                      "%s chart title names the active filter" % key)

    # The collapsing rule, checked at the boundary where it matters.  The
    # test is > limit + 1, not > limit, so a result holding exactly one
    # breed past the limit is charted in full rather than having one
    # named breed replaced by a group of one.
    water = update_graphs(query_candidates('water').to_dict('records'),
                          'water')
    results.equal(len(figure_of(water).data[0].labels),
                  EXPECTED_PROFILE_BREEDS['water'],
                  "9 breeds are all charted individually")
    results.check(ns['OTHER_SLICE_LABEL'] not in figure_of(water).data[0].labels,
                  "9 breeds produce no grouped slice")
    results.check('Every breed' in caption_of(water),
                  "9 breeds get the everything-charted caption")

    mountain = update_graphs(query_candidates('mountain').to_dict('records'),
                             'mountain')
    results.equal(len(figure_of(mountain).data[0].labels),
                  EXPECTED_PROFILE_BREEDS['mountain'],
                  "10 breeds, one past the limit, are still all charted")
    results.check(
        ns['OTHER_SLICE_LABEL'] not in figure_of(mountain).data[0].labels,
        "10 breeds produce no group of one, which is the limit+1 rule")

    disaster = update_graphs(query_candidates('disaster').to_dict('records'),
                             'disaster')
    labels = list(figure_of(disaster).data[0].labels)
    results.equal(len(labels), limit + 1,
                  "15 breeds collapse to %d slices" % (limit + 1))
    results.check(ns['OTHER_SLICE_LABEL'] in labels,
                  "15 breeds produce a grouped slice")
    results.check('%d rarer' % (EXPECTED_PROFILE_BREEDS['disaster'] - limit)
                  in caption_of(disaster),
                  "the caption discloses how many breeds were grouped")

    unfiltered = update_graphs(
        query_candidates(ns['RESET_VALUE']).to_dict('records'),
        ns['RESET_VALUE'])
    results.check('%d rarer' % (EXPECTED_DISTINCT_BREEDS - limit)
                  in caption_of(unfiltered),
                  "the unfiltered caption discloses all %d grouped breeds"
                  % (EXPECTED_DISTINCT_BREEDS - limit))

    # Dash runs every callback once before any component has reported its
    # state.  An exception here would replace the whole dashboard with an
    # error box rather than breaking only this chart.
    results.check('Loading' in update_graphs(None, 'water')[0].children,
                  "None on first paint answers in words, not an exception")
    results.check('No records' in update_graphs([], 'water')[0].children,
                  "an empty result answers in words, not an exception")


def test_map_callback(ns):
    results.heading("Geolocation callback")

    update_map = ns['update_map']
    query_candidates = ns['query_rescue_candidates']
    rows = query_candidates('water').to_dict('records')

    rendered = update_map(rows, [0])
    leaflet_map = rendered[0]
    marker = leaflet_map.children[1]

    results.equal(list(leaflet_map.center),
                  [rows[0]['location_lat'], rows[0]['location_long']],
                  "the map centers on the selected animal")
    results.equal(list(marker.position),
                  [rows[0]['location_lat'], rows[0]['location_long']],
                  "the marker sits on the selected animal")
    results.equal(marker.children[0].children, rows[0]['breed'],
                  "the tooltip shows the breed")
    results.check(isinstance(leaflet_map.center[0], float),
                  "coordinates are plain floats, so they survive JSON")

    # Plenty of shelter animals arrive without a name, so the popup is
    # checked against a record that has one rather than against whichever
    # record happens to sort first.
    named = next(index for index, row in enumerate(rows) if row['name'])
    results.equal(update_map(rows, [named])[0].children[1]
                  .children[1].children[1].children,
                  rows[named]['name'],
                  "the popup shows the name when the animal has one")

    results.equal(list(update_map(rows, [4])[0].center),
                  [rows[4]['location_lat'], rows[4]['location_long']],
                  "selecting a different row moves the map")

    # Every one of these arrives in normal use.  None on first paint, []
    # when the checkbox is cleared, and an out-of-range index whenever a
    # sort or a filter rebuilds the rows beneath an existing selection.
    results.check('Loading' in update_map(None, [0])[0].children,
                  "None on first paint answers in words")
    results.check('No records' in update_map([], [0])[0].children,
                  "an empty result answers in words")
    results.equal(list(update_map(rows, [])[0].center),
                  [rows[0]['location_lat'], rows[0]['location_long']],
                  "a cleared selection falls back to the first row")
    results.equal(list(update_map(rows, None)[0].center),
                  [rows[0]['location_lat'], rows[0]['location_long']],
                  "a None selection falls back to the first row")
    results.equal(list(update_map(rows, [len(rows) + 50])[0].center),
                  [rows[0]['location_lat'], rows[0]['location_long']],
                  "a stale index past the end falls back to the first row")

    unnamed = dict(rows[0])
    unnamed['name'] = ''
    results.equal(update_map([unnamed], [0])[0].children[1]
                  .children[1].children[1].children,
                  "(no name on file)",
                  "an unnamed animal gets readable popup text")

    placeless = dict(rows[0])
    placeless['location_lat'] = float('nan')
    results.check('no location on file'
                  in update_map([placeless], [0])[0].children,
                  "a record without coordinates answers in words")


def test_style_callback(ns):
    results.heading("Column highlight callback")

    update_styles = ns['update_styles']
    base = len(ns['BASE_ROW_STYLES'])

    results.equal(len(update_styles(None)), base,
                  "None on first paint returns the row striping")
    results.equal(len(update_styles([])), base,
                  "no selection returns the row striping")
    results.equal(len(update_styles(['breed'])), base + 1,
                  "one selected column adds one highlight rule")
    results.equal(len(update_styles(['breed', 'color'])), base + 2,
                  "two selected columns add two highlight rules")
    results.check(any(rule.get('if', {}).get('row_index') == 'odd'
                      for rule in update_styles(['breed'])),
                  "row striping survives a column selection")


def walk(component):
    """Yield a component and everything nested inside it."""
    yield component
    children = getattr(component, 'children', None)
    if children is None:
        return
    if not isinstance(children, (list, tuple)):
        children = [children]
    for child in children:
        if hasattr(child, 'children') or hasattr(child, '_type'):
            for nested in walk(child):
                yield nested


def test_layout_and_branding(ns):
    results.heading("Layout and branding")

    from dash import html

    layout = ns['app'].layout
    components = list(walk(layout))

    anchors = [c for c in components if isinstance(c, html.A)]
    results.equal(len(anchors), 1,
                  "the logo is wrapped in exactly one anchor tag")
    results.equal(anchors[0].href, 'https://www.snhu.edu',
                  "the anchor points at the client's home page")
    results.check(isinstance(anchors[0].children, html.Img),
                  "the anchor wraps the logo image")
    results.check(anchors[0].children.src.startswith('data:image/png;base64,'),
                  "the logo is embedded inline, needing no assets folder")

    identifier = ns['UNIQUE_IDENTIFIER']
    results.check('Michael Soto' in identifier,
                  "the unique identifier names the creator")
    appearances = sum(1 for c in components
                      if getattr(c, 'children', None) is identifier
                      or (isinstance(getattr(c, 'children', None), str)
                          and c.children == identifier))
    results.check(appearances >= 2,
                  "the identifier appears twice, so either framing of a "
                  "screenshot captures it")

    options = ns['FILTER_OPTIONS']
    results.equal([option['label'] for option in options],
                  ['Water Rescue', 'Mountain or Wilderness Rescue',
                   'Disaster or Individual Tracking', 'Reset'],
                  "the four filter options are labelled as specified")
    results.equal([option['value'] for option in options],
                  ['water', 'mountain', 'disaster', ns['RESET_VALUE']],
                  "each label carries its own profile's value")

    table = [c for c in components
             if type(c).__name__ == 'DataTable']
    results.equal(len(table), 1, "the layout holds one data table")
    results.equal(table[0].page_size, 10, "the table pages ten rows at a time")
    results.equal(table[0].sort_action, 'native', "the table sorts")
    results.equal(table[0].sort_mode, 'multi', "the table sorts on multiple columns")
    results.equal(table[0].filter_action, 'native', "the table has a filter row")
    results.equal(table[0].row_selectable, 'single',
                  "one row at a time, which is what the map needs")
    results.equal(table[0].column_selectable, 'multi',
                  "columns can be selected for highlighting")
    results.equal(table[0].editable, False,
                  "the table is read-only, matching a reporting dashboard")


# ------------------------------------------------------------------ main

def main():
    print("=" * 62)
    print("Grazioso Salvare dashboard: test harness")
    print("=" * 62)
    print()
    report_environment()

    namespace = execute_notebook()

    test_unfiltered_load(namespace)
    test_crud_module_contract(namespace)
    test_query_builder(namespace)
    test_profile_results(namespace)
    test_filter_callback(namespace)
    test_pie_chart_callback(namespace)
    test_map_callback(namespace)
    test_style_callback(namespace)
    test_layout_and_branding(namespace)

    print()
    print("=" * 62)
    print("PASSED: %d assertions" % results.passed)
    print("=" * 62)
    return 0


if __name__ == '__main__':
    sys.exit(main())
