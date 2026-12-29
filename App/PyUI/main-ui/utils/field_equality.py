class FieldEquality:
    """Equality and repr by the fields a class names in _FIELDS, as @dataclass gives them.
    Not @dataclass itself: the dataclasses module brings in inspect, ast and dis, which is
    a noticeable part of PyUI's startup on the handhelds."""
    __slots__ = ()
    _FIELDS = ()

    def _field_values(self):
        return tuple(getattr(self, name) for name in self._FIELDS)

    def __eq__(self, other):
        if other.__class__ is not self.__class__:
            return NotImplemented
        return self._field_values() == other._field_values()

    __hash__ = None  # the fields can change

    def __repr__(self):
        fields = ", ".join("%s=%r" % (name, getattr(self, name)) for name in self._FIELDS)
        return "%s(%s)" % (self.__class__.__qualname__, fields)
