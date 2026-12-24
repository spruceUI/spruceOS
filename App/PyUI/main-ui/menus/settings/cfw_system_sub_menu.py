from menus.settings import settings_menu


class CfwSystemSubMenu(settings_menu.SettingsMenu):
    """The options in a spruce-config.json option's "subMenu", reached from the row
    SettingsMenu.sub_menu_entry adds under that option. Its rows are built like a
    category's, so a nested option can hold a subMenu of its own."""

    def __init__(self, category, path, title):
        self.category = category
        self.path = tuple(path)
        self.title = title
        super().__init__()

    def get_title(self):
        return self.title or super().get_title()

    def build_options_list(self):
        return self.build_options_list_from_config_menu_options(self.category, self.path)
