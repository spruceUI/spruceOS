
from controller.controller_inputs import ControllerInput
from views.grid_or_list_entry import GridOrListEntry
from views.selection import Selection
from views.view_creator import ViewCreator
from views.view_type import ViewType


class ListOfOptionsSelectionMenu:
    def __init__(self):
        pass

    @staticmethod
    def pick_or_cycle(input, options, current_index, title, label_func=None, image_func=None):
        """Index of options chosen with A (from a list) or Left/Right (wrapping), else None.

        current_index is None when the current value isn't in options: Right then goes to the
        first option and Left to the last. image_func(option), if given, is the path of an image
        shown for the highlighted option in the list.
        """
        if ControllerInput.A == input:
            return ListOfOptionsSelectionMenu().get_selected_option_index(
                options, title, current_index or 0, label_func, image_func)
        step = {ControllerInput.DPAD_LEFT: -1, ControllerInput.DPAD_RIGHT: 1}.get(input)
        if step is None:
            return None
        if current_index is None:
            return 0 if step > 0 else len(options) - 1
        return (current_index + step) % len(options)

    def get_selected_option_index(self, options, title, default_index=0, label_func=None, image_func=None):
        selected = Selection(None, None, default_index)
        option_list = []
        for index, opt in enumerate(options):
            option_list.append(
                GridOrListEntry(
                    primary_text=label_func(opt) if label_func else opt,
                    value=index,
                    image_path_searcher=(lambda i: image_func(options[i])) if image_func else None
                )
            )

        view = ViewCreator.create_view(
            view_type=ViewType.TEXT_AND_IMAGE if image_func else ViewType.TEXT_ONLY,
            top_bar_text=title,
            options=option_list,
            selected_index=selected.get_index())

        accepted_inputs = [ControllerInput.A, ControllerInput.B]

        while (True):
            selected = view.get_selection(accepted_inputs)
            if (ControllerInput.A == selected.get_input()):
                return selected.get_selection().get_value()
            elif (ControllerInput.B == selected.get_input()):
                return None
