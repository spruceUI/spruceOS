from enum import Enum, auto

class ViewType(Enum):
    ICON_AND_DESC = auto()
    FULLSCREEN_GRID = auto()
    GRID = auto()
    TEXT_AND_IMAGE = auto()
    TEXT_ONLY = auto()
    POPUP = auto()
    CAROUSEL = auto()

    def get_next(self, direction: int, exclude: "list[ViewType] | None" = None) -> "ViewType":
        """The view type direction steps from this one; exclude defaults to [POPUP]."""
        if exclude is None:
            exclude = [ViewType.POPUP]

        # Build the filtered list of allowed view types
        view_types = [vt for vt in ViewType if vt not in exclude]

        if self not in view_types:
            raise ValueError(f"Current view type {self} is excluded or invalid.")

        current_index = view_types.index(self)
        next_index = (current_index + direction) % len(view_types)
        return view_types[next_index]