import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db import models


class JSONField(models.TextField):

    def to_python(self, value):
        if value == "":
            return None

        try:
            if isinstance(value, str):
                return json.loads(value)
        except ValueError:
            pass
        return value

    def from_db_value(self, value, *args):
        return self.to_python(value)

    def value_to_string(self, obj):
        """JSON text - not a Python repr, and not the dictionary itself.

        The default ``Field.value_to_string`` calls ``str()``, which turns a
        dictionary into a Python repr: single quotes, ``None``, ``True``. No JSON
        parser reads that back, so ``dumpdata`` produced a fixture ``loaddata``
        could not restore.

        Returning the dictionary instead fixes ``--format=json``, whose
        serializer encodes whatever it is handed, and breaks ``--format=xml``,
        whose writer takes characters. Django's XML serializer does encode a
        dict, but only for a field whose ``get_internal_type()`` is
        ``"JSONField"``; this one reports ``"TextField"``, because that is the
        column it has to stay.

        So this returns the JSON *text*, which both serializers accept and
        ``to_python`` parses on the way back in - the round trip the fixture is
        for.
        """
        value = self.value_from_object(obj)
        if value is None:
            return value
        return json.dumps(value, cls=DjangoJSONEncoder)

    def get_db_prep_save(self, value, *args, **kwargs):
        if value == "":
            return None
        # Text is stored as given. Anything else, such as the list a
        # return-to-service log holds once loaddata has read it, is stored as JSON.
        # So a value that is itself a JSON string isn't stable: '"123"' reads
        # back as '123', which then saves and reads back as the number 123.
        if value is not None and not isinstance(value, str):
            value = json.dumps(value, cls=DjangoJSONEncoder)
        return value
