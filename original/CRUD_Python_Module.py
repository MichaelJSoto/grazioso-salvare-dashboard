"""MongoDB CRUD middleware for the Austin Animal Center data set.

Course : CS-340 Client/Server Development
Author : Michael Soto
Module : Project One, revised for Project Two
Date   : August 11, 2026

This module is the "middle-ware" layer that sits between a MongoDB
database (the base level) and any client-facing Python application (the
presentation level).  It contains no application-specific logic, so more
than one program -- the Project Two dashboard, a reporting script, a
batch importer -- can import it and reuse the same tested database
access code.

Usage:
    from CRUD_Python_Module import AnimalShelter

    shelter = AnimalShelter('aacuser', 'your_password')
    shelter.create({'animal_id': 'A123', 'animal_type': 'Dog'})
    dogs = shelter.read({'animal_type': 'Dog'})
    named = shelter.read({'animal_type': 'Dog'}, {'_id': 0, 'name': 1})
    changed = shelter.update({'animal_id': 'A123'}, {'name': 'Rex'})
    removed = shelter.delete({'animal_id': 'A123'})

All four CRUD operations are implemented here.  Each one validates its
arguments, calls the driver, and returns a value the caller can use
without checking its type first: create() returns a bool, read() always
returns a list, and update() and delete() always return a count.  A
failure is reported through that same return value rather than by
raising, so a client never has to wrap a call in its own try block.

Project Two revision: read() gained an optional projection argument so
a caller can ask the server for a subset of each document's fields.
Nothing else changed.  The Grazioso Salvare rescue profiles that drive
the Project Two dashboard are deliberately not defined here, because
breed lists and training-age windows belong to one client and this
module belongs to every program that imports it.  Keeping them out is
what let the dashboard be built on top of this file rather than
alongside a second copy of it.
"""

from typing import Optional

from pymongo import MongoClient
from pymongo.errors import PyMongoError
from bson.objectid import ObjectId  # noqa: F401 -- for callers using _id


class AnimalShelter(object):  # implicit in Python 3; kept to match starter
    """CRUD operations for the 'animals' collection in MongoDB."""

    # Default connection settings for the Codio environment.  Declaring
    # them as class-level constants instead of burying literals inside
    # __init__ lets a caller inspect or override them without editing
    # this file.
    DEFAULT_HOST = 'localhost'
    DEFAULT_PORT = 27017
    DEFAULT_DB = 'aac'
    DEFAULT_COLLECTION = 'animals'

    def __init__(self, username: str, password: str,
                 host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                 db: str = DEFAULT_DB,
                 collection: str = DEFAULT_COLLECTION) -> None:
        """Open an authenticated connection to MongoDB.

        The credentials are parameters rather than hardcoded constants
        for two reasons: it keeps passwords out of shared source code,
        and it lets any application supply its own account, which is
        what makes this module reusable rather than single-purpose.

        Args:
            username: MongoDB user name.  This milestone uses 'aacuser'.
            password: That user's password.
            host: Host name of the machine running mongod.
            port: TCP port mongod is listening on.
            db: Name of the database to use.
            collection: Name of the collection to use.

        Raises:
            ValueError: If the user name or password is missing.
            PyMongoError: If the connection or authentication fails.
        """
        # Fail fast on missing credentials.  A blank user name otherwise
        # produces a confusing driver error much deeper in the stack.
        if not username or not password:
            raise ValueError(
                "A username and password are required to connect.")

        try:
            # NOTE: no database name is appended to the URI path.  The
            # aacuser account was created under 'use admin' in the
            # Module Three milestone, so authSource must stay at its
            # default of 'admin'.  Writing the URI as
            # 'mongodb://user:pass@host:port/aac' would authenticate
            # against the aac database instead, and the login would fail.
            self.client = MongoClient(
                'mongodb://%s:%s@%s:%d' % (username, password, host, port))
            self.database = self.client['%s' % (db)]
            self.collection = self.database['%s' % (collection)]

            # MongoClient connects lazily, so without this ping a bad
            # password or a stopped mongod would not surface until the
            # first create() or read() call, where the error would look
            # unrelated to its cause.  The ping command needs no special
            # privilege, so aacuser's readWrite-on-aac role is enough.
            self.client.admin.command('ping')

        except PyMongoError as connection_error:
            print("ERROR: Could not connect to MongoDB at %s:%d -- %s"
                  % (host, port, connection_error))
            # Re-raise: a half-constructed object that cannot reach the
            # database would only fail later, somewhere more confusing.
            raise

    def __repr__(self) -> str:
        """Return a readable representation of this object.

        Overriding __repr__ controls how the object appears at the
        interpreter prompt and when passed to print().  Reporting the
        database and collection it is bound to -- and deliberately never
        the password -- makes a notebook session self-documenting.
        """
        return "AnimalShelter(database='%s', collection='%s')" % (
            self.database.name, self.collection.name)

    # ---- Private helpers -------------------------------------------
    # Shared by the CRUD methods below.  They are static because they
    # examine their arguments only and never touch the connection, so
    # they can be reasoned about and tested without a live database.

    @staticmethod
    def _require_dict(value, name: str, missing_message: str) -> None:
        """Reject an argument that is not a usable dictionary.

        All four CRUD methods take a dictionary and all four reject the
        same two bad inputs with the same two exceptions.  Checking in
        one place means the rule is stated once instead of four times,
        and a caller sees the same wording whichever method it calls.

        Args:
            value: The argument to check.
            name: The parameter's name, used in the TypeError message.
            missing_message: What to say when the argument is None.
                Each method explains the omission in its own terms.

        Raises:
            ValueError: If value is None.
            TypeError: If value is not a dictionary.
        """
        if value is None:
            raise ValueError(missing_message)
        if not isinstance(value, dict):
            raise TypeError(
                "The %s parameter must be a dictionary, not %s."
                % (name, type(value).__name__))

    @staticmethod
    def _as_update_document(update_data: dict) -> dict:
        """Return update_data in the form the update API expects.

        MongoDB builds a change out of update operators such as $set or
        $inc.  Handing it bare field names raises "update only works
        with $ operators", and wrapping a document that already uses
        operators inside another $set raises as well, so the two cases
        have to be told apart rather than treated alike.  Accepting
        either form keeps the common call short -- {'name': 'Rex'} --
        without closing the door on $inc, $unset, or $push.

        Args:
            update_data: Either bare field/value pairs or a document
                already written with $ operators.

        Returns:
            A change document safe to pass to update_one() or
            update_many().

        Raises:
            ValueError: If the two forms are mixed in one dictionary,
                which MongoDB rejects.
        """
        operators = [key for key in update_data if key.startswith('$')]

        if not operators:
            return {'$set': update_data}
        if len(operators) != len(update_data):
            raise ValueError(
                "The update_data parameter mixes $ operators with plain "
                "field names, which MongoDB rejects.  Use one form or "
                "the other, not both.")
        return update_data

    # ---- CRUD ------------------------------------------------------

    def create(self, data: dict) -> bool:
        """Insert a single document into the collection.

        This is the C in CRUD.

        Args:
            data: Key/value pairs in the form the PyMongo insert API
                accepts, e.g. {'animal_id': 'A123', 'animal_type': 'Dog'}.

        Returns:
            True if MongoDB acknowledged the insert, otherwise False.

        Note:
            If the collection uses a 'rec_num' field and the caller did
            not supply one, this method adds it to the given dictionary.
        """
        try:
            # Validate before touching the database so the caller gets a
            # specific message rather than a generic driver error.
            self._require_dict(
                data, 'data',
                "Nothing to save, because the data parameter is empty.")

            # Fill in a record number only when this collection actually
            # uses one and the caller left it out.  See
            # next_record_number() for why this is safe either way.
            if 'rec_num' not in data:
                next_number = self.next_record_number()
                if next_number is not None:
                    data['rec_num'] = next_number

            result = self.collection.insert_one(data)

            # InsertOneResult.acknowledged is the driver's own success
            # flag.  Returning it reports what the server actually did
            # instead of assuming the write succeeded.
            return result.acknowledged

        except (ValueError, TypeError) as validation_error:
            print("CREATE FAILED (invalid input): %s" % validation_error)
            return False
        except PyMongoError as database_error:
            print("CREATE FAILED (database error): %s" % database_error)
            return False

    def read(self, query: dict, projection: Optional[dict] = None) -> list:
        """Query for documents in the collection.

        This is the R in CRUD.

        Args:
            query: The key/value lookup pair handed to the PyMongo find
                API.  An empty dictionary, {}, matches every document.
            projection: Which fields to return, in the form the find API
                accepts: {'breed': 1} returns that field only, and
                {'_id': 0} returns everything except that field.  The
                default of None returns whole documents, which is what
                every Project One caller already expects.

        Returns:
            The matching documents, or an empty list if nothing matched
            or the lookup failed.

        Note:
            The projection is applied by the server, so an excluded
            field is never sent over the connection at all.  On a
            collection of this size that is the difference between
            transferring 10,000 ObjectIds and transferring none of
            them, and the Project Two dashboard uses it for exactly
            that: a Dash DataTable cannot render an ObjectId, so it
            asks for the documents without the '_id' field rather than
            fetching the field and discarding it afterward.
        """
        try:
            self._require_dict(
                query, 'query',
                "A query dictionary is required; pass {} for all.")

            # Only validate the projection when one was actually given.
            # None is the documented default and means "whole
            # documents", so it has to reach find() untouched rather
            # than being rejected as a missing dictionary.
            if projection is not None:
                self._require_dict(
                    projection, 'projection',
                    "A projection dictionary is required when one is "
                    "given; pass None for whole documents.")

            # find() hands back a lazy cursor, not a list.  Wrapping it
            # in list() walks that cursor once and gives the caller an
            # ordinary Python list, which is what the milestone asks for
            # and what a dashboard can bind to directly.  find_one() is
            # deliberately not used here because it would return at most
            # a single document.
            cursor = self.collection.find(query, projection)
            return list(cursor)

        except (ValueError, TypeError) as validation_error:
            print("READ FAILED (invalid input): %s" % validation_error)
            return []
        except PyMongoError as database_error:
            print("READ FAILED (database error): %s" % database_error)
            return []

    def update(self, query: dict, update_data: dict,
               many: bool = True) -> int:
        """Change documents that are already in the collection.

        This is the U in CRUD.

        Args:
            query: The key/value lookup pair handed to the PyMongo find
                API, saying which documents to change.
            update_data: The changes to apply, in either form the
                driver accepts.  Plain fields such as
                {'outcome_type': 'Adoption'} are wrapped in $set; a
                document already written with operators, such as
                {'$inc': {'rec_num': 1}}, is passed through unchanged.
            many: True changes every match and is the default, because
                a lookup pair can identify more than one document.
                False changes only the first match.

        Returns:
            The number of documents actually modified, or 0 if nothing
            matched or the update failed.
        """
        try:
            self._require_dict(
                query, 'query',
                "A query dictionary is required to say which documents "
                "to change.")
            self._require_dict(
                update_data, 'update_data',
                "A dictionary of changes is required.")

            # An empty change document is not an error to MongoDB; it
            # is a no-op that silently reports nothing was modified.
            # Saying so plainly is more useful than a quiet zero.
            if not update_data:
                raise ValueError(
                    "The update_data parameter is empty, so there is "
                    "nothing to change.")

            changes = self._as_update_document(update_data)

            if many:
                result = self.collection.update_many(query, changes)
            else:
                result = self.collection.update_one(query, changes)

            # modified_count, not matched_count.  A document that
            # matches the query but already holds the new value counts
            # as matched and not modified, and what was asked for is
            # the number of objects modified in the collection.
            return result.modified_count

        except (ValueError, TypeError) as validation_error:
            print("UPDATE FAILED (invalid input): %s" % validation_error)
            return 0
        except PyMongoError as database_error:
            print("UPDATE FAILED (database error): %s" % database_error)
            return 0

    def delete(self, query: dict, many: bool = True) -> int:
        """Remove documents from the collection.

        This is the D in CRUD.

        Args:
            query: The key/value lookup pair handed to the PyMongo find
                API, saying which documents to remove.
            many: True removes every match and is the default, because
                a lookup pair can identify more than one document.
                False removes only the first match.

        Returns:
            The number of documents removed, or 0 if nothing matched or
            the deletion failed.

        Note:
            An empty query is refused.  read() treats {} as "match
            everything", which is harmless there, but the same
            shorthand handed to a delete would empty the collection in
            one call with no confirmation and no undo.  Requiring a
            real lookup pair means a variable that is accidentally {}
            removes nothing instead of all 10,000 records.
        """
        try:
            self._require_dict(
                query, 'query',
                "A query dictionary is required to say which documents "
                "to remove.")
            if not query:
                raise ValueError(
                    "Refusing to delete on an empty query, which would "
                    "remove every document in the collection.  Pass a "
                    "lookup pair identifying the documents to remove.")

            if many:
                result = self.collection.delete_many(query)
            else:
                result = self.collection.delete_one(query)

            return result.deleted_count

        except (ValueError, TypeError) as validation_error:
            print("DELETE FAILED (invalid input): %s" % validation_error)
            return 0
        except PyMongoError as database_error:
            print("DELETE FAILED (database error): %s" % database_error)
            return 0

    def next_record_number(self) -> Optional[int]:
        """Return the next available record number for use by create().

        Looks for the highest existing 'rec_num' value and adds one.
        Whether the collection has this field depends on how the source
        CSV was imported, so if no such field is present this returns
        None and create() leaves the document untouched.

        Returns:
            The next record number, or None if the collection does not
            use a numeric 'rec_num' field.
        """
        try:
            # Sorting and limiting on the server is far cheaper than
            # pulling every document back to find one maximum value.
            highest = self.collection.find_one(
                {'rec_num': {'$exists': True}},
                sort=[('rec_num', -1)])
            if highest is None:
                return None

            current = highest.get('rec_num')
            # Guard against a rec_num that imported as text rather than
            # a number; adding 1 to a string would raise TypeError.
            return current + 1 if isinstance(current, int) else None

        except PyMongoError as database_error:
            print("WARNING: Could not determine the next record number "
                  "-- %s" % database_error)
            return None


if __name__ == '__main__':
    # This file is a library, not a program.  Running it directly should
    # not open a connection or modify data, so print guidance instead.
    print(__doc__)
    print("This module is meant to be imported, not run directly.")
    print("See ProjectOneTestScript.ipynb for a working example.")
