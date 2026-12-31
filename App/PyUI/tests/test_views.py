"""The views, drawn headless and driven with buttons and touch."""
import os
import shutil
import unittest
from unittest import mock

from tests.ui_support import HeadlessUi

from controller.controller import Controller
from controller.controller_inputs import ControllerInput
from display.display import Display
from display.font_purpose import FontPurpose
from display.render_mode import RenderMode
from display.resize_type import ResizeType
from display.x_render_option import XRenderOption
from display.y_render_option import YRenderOption
from menus.games.utils.rom_info import RomInfo
from themes.theme import Theme
from views.carousel_view import CarouselView
from views.descriptive_list_view import DescriptiveListView
from views.empty_view import EmptyView
from views.full_screen_grid_view import FullScreenGridView
from views.grid_or_list_entry import GridOrListEntry
from views.grid_view import GridView
from views.image_list_view import ImageListView
from views.popup_text_list_view import PopupTextListView
from views.rom_grid_or_list_entry import RomGridOrListEntry
from views.selection import Selection
from views.text_list_view import TextListView
from views.text_to_image_relationship import TextToImageRelationship
from views.util.icon_searcher import IconSearcher
from views.util.image_searcher import ImageSearcher
from views.view_creator import ViewCreator
from views.view_type import ViewType

A, B = ControllerInput.A, ControllerInput.B
UP, DOWN, LEFT, RIGHT = (ControllerInput.DPAD_UP, ControllerInput.DPAD_DOWN,
                         ControllerInput.DPAD_LEFT, ControllerInput.DPAD_RIGHT)


class ViewTestCase(unittest.TestCase):
    NAMES = ["Ant", "Bat", "Cat", "Cow", "Dog", "Eel", "Fox", "Gnu"]

    def start(self, **kwargs):
        self.ui = HeadlessUi(self, **kwargs)
        return self.ui

    def art(self):
        return str(self.ui.theme_dir / "skin" / "icon-folder.png")

    def entries(self, names=None, **fields):
        return [GridOrListEntry(primary_text=name, **fields) for name in (names or self.NAMES)]

    def choose(self, view, *buttons, accept=(A,)):
        """What the view returns once buttons have been played."""
        self.ui.press(*buttons)
        while True:
            selection = view.get_selection(list(accept))
            if selection.get_input() is not None:
                return selection

    def label_after(self, view, *buttons):
        return self.choose(view, *buttons, "a").get_selection().get_primary_text()

    def touch(self, view, control, point):
        def touched():
            Controller.set_touch_point(*point)
        self.ui.press(touched, control)
        view.get_selection([A])
        return view.get_selection([A])


class SelectionTest(unittest.TestCase):
    def test_keeps_what_it_was_given(self):
        selection = Selection("entry", A, 3)
        self.assertEqual((selection.get_selection(), selection.get_input(), selection.get_index()), ("entry", A, 3))


class ViewTypeTest(unittest.TestCase):
    def test_every_type_is_reached_except_the_popup(self):
        seen, current = [], ViewType.ICON_AND_DESC
        for _ in range(len(ViewType) - 1):
            seen.append(current)
            self.assertIs(current.get_next(1).get_next(-1), current)
            current = current.get_next(1)
        self.assertIs(current, ViewType.ICON_AND_DESC)
        self.assertEqual(set(seen), set(ViewType) - {ViewType.POPUP})

    def test_an_excluded_type_has_no_next(self):
        with self.assertRaises(ValueError):
            ViewType.POPUP.get_next(1)
        self.assertIs(ViewType.POPUP.get_next(1, exclude=[]), ViewType.CAROUSEL)

    def test_resize_types_go_round(self):
        self.assertIs(ResizeType.FIT.get_next(1), ResizeType.ZOOM)
        self.assertIs(ResizeType.FIT.get_next(-1), ResizeType.NONE)
        self.assertIs(ResizeType.FIT.get_next(1, exclude=[ResizeType.ZOOM]), ResizeType.NONE)
        with self.assertRaises(ValueError):
            ResizeType.ZOOM.get_next(1, exclude=[ResizeType.ZOOM])

    def test_render_modes(self):
        self.assertEqual((RenderMode.BOTTOM_RIGHT_ALIGNED.x_mode, RenderMode.BOTTOM_RIGHT_ALIGNED.y_mode),
                         (XRenderOption.RIGHT, YRenderOption.BOTTOM))
        for name in ("TOP", "MIDDLE", "BOTTOM"):
            for side in ("LEFT", "RIGHT", "CENTER"):
                self.assertEqual(getattr(RenderMode, f"{name}_{side}_ALIGNED").x_mode.name, side)


class SearcherTest(unittest.TestCase):
    def test_they_call_their_function_with_what_they_hold(self):
        self.assertEqual(IconSearcher("rom", lambda rom: rom + ".icon")("ignored"), "rom.icon")
        self.assertEqual(ImageSearcher("rom", "entry", True, lambda *args: args)("ignored"), ("rom", "entry", True))


class GridOrListEntryTest(unittest.TestCase):
    def test_text(self):
        entry = GridOrListEntry("Name", primary_text_long="Long name")
        self.assertEqual((str(entry), repr(entry)), ("Name", "<GridOrListEntry 'Name'>"))
        self.assertEqual(entry.get_primary_text_long(), "Long name")
        self.assertEqual(GridOrListEntry("Name").get_primary_text_long(), "Name")

    def test_equal_when_the_values_are(self):
        self.assertEqual(GridOrListEntry("A", value=1), GridOrListEntry("B", value=1))
        self.assertNotEqual(GridOrListEntry("A", value=1), GridOrListEntry("A", value=2))
        self.assertNotEqual(GridOrListEntry("A"), "A")

    def test_potential_icon(self):
        self.assertFalse(GridOrListEntry("A").contains_potential_icon())
        self.assertTrue(GridOrListEntry("A", icon="i.png").contains_potential_icon())
        self.assertTrue(GridOrListEntry("A", icon_searcher=lambda value: None).contains_potential_icon())


class RomEntryTest(ViewTestCase):
    def entry(self, name="Alpha", path="/roms/GBA/Alpha.gba", image=None, icon=None):
        return RomGridOrListEntry(name, "GBA", path, "folder", "game entry", True, image, icon)

    def test_text(self):
        entry = self.entry()
        self.assertEqual((str(entry), repr(entry)), ("Alpha", "<RomGridOrListEntry 'Alpha'>"))
        self.assertEqual((entry.get_primary_text_long(), entry.get_description()), ("Alpha", "folder"))
        self.assertIsNone(entry.get_value_text())

    def test_value_and_equality(self):
        self.assertEqual(self.entry().get_value(), RomInfo("GBA", "/roms/GBA/Alpha.gba", "Alpha"))
        self.assertEqual(self.entry(), self.entry())
        self.assertNotEqual(self.entry(), self.entry(path="/roms/GBA/Beta.gba"))
        self.assertNotEqual(self.entry(), "Alpha")

    def test_the_icon_and_image_are_looked_up_once(self):
        icon, image = mock.Mock(return_value="fav.png"), mock.Mock(return_value="art.png")
        entry = self.entry(icon=icon, image=image)
        self.assertEqual([entry.get_icon(), entry.get_icon()], ["fav.png"] * 2)
        self.assertEqual([entry.get_image_path_selected(), entry.get_image_path()], ["art.png"] * 2)
        icon.assert_called_once_with(entry.get_value())
        image.assert_called_once_with(entry.get_value(), "game entry", True)
        self.assertIsNone(self.entry().get_icon())

    def test_the_selected_image_is_sized_too(self):
        self.start()
        art = self.ui.roms / "GBA" / "Imgs" / "Alpha.png"
        for folder in ("Imgs", "Imgs_small"):
            (self.ui.roms / "GBA" / folder).mkdir()
            shutil.copy(self.art(), self.ui.roms / "GBA" / folder / "Alpha.png")
        entry = self.entry(image=lambda *_: str(art))
        self.assertIn("Imgs_small", entry.get_image_path_selected_ideal(100, 100))
        self.assertEqual(entry.get_image_path_selected_ideal(2000, 2000), str(art))


class EmptyViewTest(ViewTestCase):
    def test_says_there_is_nothing_and_passes_buttons_on(self):
        self.start()
        view = ViewCreator.create_view(ViewType.GRID, [], "Title")
        self.assertIsInstance(view, EmptyView)
        view.set_options([1])
        self.ui.press("b")
        selection = view.get_selection()
        self.assertEqual((selection.get_selection(), selection.get_input(), selection.get_index()), (None, B, None))
        self.assertIn("No Entries Found", self.ui.texts())

    def test_no_press(self):
        self.start()
        self.assertIsNone(EmptyView().get_selection().get_input())


class ViewCreatorTest(ViewTestCase):
    def test_each_type_builds_its_view(self):
        self.start()
        for view_type, expected in ((ViewType.ICON_AND_DESC, DescriptiveListView), (ViewType.TEXT_ONLY, TextListView),
                                    (ViewType.TEXT_AND_IMAGE, ImageListView), (ViewType.POPUP, PopupTextListView),
                                    (ViewType.GRID, GridView), (ViewType.FULLSCREEN_GRID, FullScreenGridView),
                                    (ViewType.CAROUSEL, CarouselView)):
            with self.subTest(view_type=view_type):
                view = ViewCreator.create_view(view_type, self.entries(), "Title", selected_index=0, cols=2, rows=2,
                                               carousel_cols=3)
                self.assertIs(type(view), expected)
                self.assertEqual(self.choose(view, "a").get_selection().get_primary_text(), "Ant")
                view.view_finished()

    def test_a_popup_is_a_plain_list_where_popups_do_not_work(self):
        self.start()
        with mock.patch.object(self.ui.device, "supports_popup_menu", return_value=False):
            self.assertIs(type(ViewCreator.create_view(ViewType.POPUP, self.entries(), "Title", 0)), TextListView)

    def test_an_unknown_type_is_logged(self):
        self.start()
        with self.assertLogs("pyui-tests", "ERROR"):
            self.assertIsNone(ViewCreator.create_view("other", self.entries(), "Title"))

    def test_descriptions_get_the_tall_highlight(self):
        self.start()
        tall = ViewCreator.create_view(ViewType.ICON_AND_DESC, self.entries(description="d"), "Title", 0)
        short = ViewCreator.create_view(ViewType.ICON_AND_DESC, self.entries(), "Title", 0)
        self.assertEqual((os.path.basename(tall.selected_bg), os.path.basename(short.selected_bg)),
                         ("bg-list-l.png", "bg-list-s.png"))

    def test_the_grid_background_can_be_hidden_or_given(self):
        self.start()
        for options, expected in (({"hide_grid_bg": True}, None), ({"grid_selected_bg": "x.png"}, "x.png"),
                                  ({}, Theme.get_grid_bg(2, 2))):
            for view_type in (ViewType.GRID, ViewType.FULLSCREEN_GRID):
                view = ViewCreator.create_view(view_type, self.entries(), "T", 0, cols=2, rows=2, **options)
                self.assertEqual(view.selected_bg, expected)

    def test_text_height_beside_an_image(self):
        self.start()
        self.assertEqual(ViewCreator.get_usable_height_for_text_above_or_below_image(100, 20, 2),
                         Display.get_usable_screen_height() - 140)


class TextListTest(ViewTestCase):
    def view(self, names=None, selected=0, **kwargs):
        return ViewCreator.create_view(ViewType.TEXT_ONLY, self.entries(names), "Title", selected, **kwargs)

    def test_every_row_and_the_place_in_the_list(self):
        self.start()
        self.choose(self.view(), "down", "a")
        self.assertLessEqual(set(self.NAMES), set(self.ui.texts()))
        self.assertLessEqual({"Title", "2/", "8", "B"}, set(self.ui.texts()))

    def test_unsorted_rows_have_no_letter(self):
        self.start()
        self.choose(self.view(["Zoo", "Ant"]), "a")
        self.assertNotIn("Z", self.ui.texts())

    def test_buttons(self):
        self.start()
        names = [f"{letter}{n}" for letter in "ABC" for n in range(10)]
        for buttons, expected in ((("up",), "C9"), (("down", "down"), "A2"), (("r2",), "B0"), (("r2", "l2"), "A9"),
                                  (("l2",), "C9")):
            with self.subTest(buttons=buttons):
                self.assertEqual(self.label_after(self.view(names), *buttons), expected)
        view = self.view(names)
        self.assertEqual(self.label_after(view, "r1"), names[view.max_rows - 1])
        self.assertEqual(self.label_after(view, "l1"), "A0")

    def test_b_is_returned_and_requested_buttons_win(self):
        self.start()
        self.assertIs(self.choose(self.view(), "b").get_input(), B)
        selection = self.choose(self.view(), "l1", accept=(ControllerInput.L1,))
        self.assertEqual((selection.get_input(), selection.get_index()), (ControllerInput.L1, 0))

    def test_shoulders_leave_the_list_when_the_main_menu_is_skipped(self):
        self.start(theme={"skipMainMenu": True})
        self.assertIs(self.choose(self.view(), "l1").get_input(), ControllerInput.L1)
        self.assertIs(self.choose(self.view(), "r1").get_input(), ControllerInput.R1)
        self.ui.config.set_skip_by_letter(True)
        self.assertEqual(self.label_after(self.view(["A1", "A2", "B1", "B2"]), "r2"), "B1")
        self.assertEqual(self.label_after(self.view(["A1", "A2", "B1", "B2"]), "r2", "l2"), "A2")

    def test_a_selection_past_the_end_becomes_the_last(self):
        self.start()
        self.assertEqual(self.label_after(self.view(selected=20)), "Gnu")

    def test_rows_without_a_name_are_left_out(self):
        self.start()
        view = self.view()
        view.set_options(self.entries(["Ant"]) + [GridOrListEntry(None, value=1)])
        self.assertEqual(len(view.options), 1)

    def test_touch(self):
        self.start()
        view = self.view()
        top, height = view.get_row_geometry()
        third = (100, top + height * 2.5)
        self.assertIsNone(self.touch(view, ControllerInput.TOUCH_TAP, third).get_input())
        self.assertEqual(view.selected, 2)
        self.assertIs(self.touch(view, ControllerInput.TOUCH_TAP, third).get_input(), A)
        self.touch(view, ControllerInput.TOUCH_DRAG, (100, top + height * 4.5))
        self.assertEqual(view.selected, 4)
        self.touch(view, ControllerInput.TOUCH_TAP, (100, 0))
        self.assertEqual(view.selected, 4)

    def test_touch_scrolls_a_long_list(self):
        self.start()
        view = self.view([f"{n:02}" for n in range(40)])
        self.touch(view, ControllerInput.TOUCH_SCROLL_UP, (0, 0))
        self.assertEqual((view.current_top, view.selected), (1, 1))
        self.assertTrue(view.touch_can_scroll(UP))
        self.touch(view, ControllerInput.TOUCH_SCROLL_DOWN, (0, 0))
        self.assertEqual((view.current_top, view.selected), (0, 0))
        self.assertFalse(view.touch_can_scroll(UP))
        self.assertTrue(view.touch_can_scroll(DOWN))

    def test_touch_questions(self):
        self.start()
        view = self.view()
        top, height = view.get_row_geometry()
        self.assertEqual(view.touch_edge_scroll_axis(), "vertical")
        self.assertEqual(view.touch_scroll_step_size(), height)
        self.assertFalse(view.touch_uses_dpad_swipe((1, 1)))
        self.assertFalse(view.touch_starts_scroll((1, top + 1)))
        self.assertTrue(view.touch_starts_scroll((1, top + height + 1)))
        self.assertEqual([view.touch_swipe_direction(*d) for d in ((50, 0), (-50, 0), (0, 50), (0, -50))],
                         [DOWN, UP, UP, DOWN])

    def test_a_long_name_scrolls_after_a_second(self):
        self.start()
        view = self.view(["x" * 90], allow_scrolling_text=True)
        clock = mock.patch("views.text_list_view.time.perf_counter", side_effect=lambda: self.now)
        self.now = 100
        view.selected_same_entry_time = 100
        with clock:
            for self.now in (100.5, 101.1, 101.2, 101.3):
                view.get_selection()
        self.assertEqual(view.scroll_text_amount, 2)
        self.assertGreater(self.ui.draws("scroll_text")[0][-1], 0)

    def test_nothing_is_drawn_over_the_screensaver(self):
        self.start()
        frames = len(self.ui.frames)
        view = self.view()
        with mock.patch.object(Display, "_screensaver_active", True):
            view._render_common()
        self.assertEqual(len(self.ui.frames), frames)

    def test_icons_push_the_text_right(self):
        self.start()
        view = TextListView("T", self.entries(["Ant"], icon=self.art()), 0, True, RenderMode.TOP_LEFT_ALIGNED,
                            Theme.get_list_small_selected_bg())
        view.get_selection()
        x = [draw[1] for draw in self.ui.draws("text") if draw[0] == "Ant"][0]
        self.assertEqual(x, 20 + Display.get_image_dimensions(self.art())[0])


class PopupTest(ViewTestCase):
    def setUp(self):
        self.start()
        self.view = ViewCreator.create_view(ViewType.POPUP, self.entries(["One", "Two"]), "T", 0)

    def test_drawn_over_the_screen_it_opened_on(self):
        self.assertIsNotNone(Display.bg_canvas)
        self.assertEqual(self.label_after(self.view, "down"), "Two")
        self.view.view_finished()
        self.assertIsNone(Display.bg_canvas)

    def test_touches_outside_the_popup(self):
        view = self.view
        inside = (view.view_x + 5, view.view_y + 5)
        beside = (view.view_x + view.popup_width + 5, view.view_y + 5)
        self.assertTrue(view.touch_point_is_inside_popup(inside))
        self.assertFalse(view.touch_point_is_inside_popup(beside))
        self.assertFalse(view.touch_point_is_inside_popup(None))
        self.assertEqual(view.touch_index_at(inside), 0)
        self.assertIsNone(view.touch_index_at(beside))
        self.assertTrue(view.touch_follows_finger_from_anywhere(inside))
        self.assertEqual([view.touch_starts_scroll(p) for p in (None, inside, beside)], [False, True, True])
        self.assertEqual([view.touch_uses_dpad_swipe(p) for p in (None, inside, beside)], [False, False, True])
        self.assertEqual([view.touch_swipe_direction(*d) for d in ((9, 0), (0, 9), (0, -9))], [DOWN, DOWN, UP])


class ImageListTest(ViewTestCase):
    MODES = {"TEXT_LEFT_IMAGE_RIGHT": TextToImageRelationship.LEFT_OF_IMAGE,
             "TEXT_RIGHT_IMAGE_LEFT": TextToImageRelationship.RIGHT_OF_IMAGE,
             "TEXT_BELOW_IMAGE": TextToImageRelationship.BELOW_IMAGE,
             "TEXT_ABOVE_IMAGE": TextToImageRelationship.ABOVE_IMAGE,
             "TEXT_AROUND_LEFT_IMAGE": TextToImageRelationship.TEXT_AROUND_LEFT_IMAGE,
             "TEXT_AROUND_RIGHT_IMAGE": TextToImageRelationship.TEXT_AROUND_RIGHT_IMAGE}

    def view(self, mode="TEXT_LEFT_IMAGE_RIGHT", selected=0, **fields):
        self.start(theme={"textAndImageListViewMode": mode})
        fields.setdefault("image_path", self.art())
        return ViewCreator.create_view(ViewType.TEXT_AND_IMAGE, self.entries(**fields), "T", selected)

    def text_x(self, name):
        draws = self.ui.draws("text") + self.ui.draws("scroll_text")
        return [draw[1] for draw in draws if draw[0] == name][0]

    def test_every_layout_shows_the_names_and_one_image(self):
        for mode, relationship in self.MODES.items():
            with self.subTest(mode=mode):
                view = self.view(mode)
                self.assertIs(view.text_to_image_relationship, relationship)
                self.assertEqual(self.label_after(view, "down"), "Bat")
                self.assertLessEqual({"Ant", "Bat"}, set(self.ui.texts()))
                self.assertEqual(self.ui.images().count("icon-folder.png"), 1)

    def test_an_image_is_only_looked_up_for_the_selected_row(self):
        self.start()
        looked_up = []
        view = self.view(image_path=None, image_path_searcher=lambda name: looked_up.append(name) or self.art())
        self.choose(view, "down", "a")
        self.assertEqual(looked_up, ["Ant", "Bat"])

    def test_text_is_on_the_side_its_layout_says(self):
        for mode, on_right in (("TEXT_LEFT_IMAGE_RIGHT", False), ("TEXT_RIGHT_IMAGE_LEFT", True)):
            view = self.view(mode)
            view.get_selection()
            self.assertEqual(self.text_x("Ant") > view.img_offset_x, on_right)

    def test_icons_in_every_layout(self):
        self.start()
        for mode in self.MODES:
            with self.subTest(mode=mode):
                view = self.view(mode, icon=str(self.art()), image_path="missing.png")
                view.get_selection()
                self.assertEqual(self.ui.images().count("icon-folder.png"), view.current_bottom)

    def test_an_image_that_does_not_load_is_not_tried_again(self):
        view = self.view()
        bad = self.ui.root / "bad.png"
        bad.write_text("not a picture")
        view.set_options(self.entries(image_path=str(bad)))
        view.get_selection()
        self.assertIn(str(bad), Display._problematic_images)

    def test_art_bounds_follow_the_image_and_its_alignment(self):
        view = self.view()
        width, height = Display.get_image_dimensions(self.art())
        scale = min(view.img_width / width, view.img_height / height)
        left, top, right, bottom = view.game_art_bounds()
        self.assertEqual((right - left, bottom - top), (int(width * scale), int(height * scale)))
        self.assertAlmostEqual((left + right) / 2, view.img_offset_x, delta=1)
        for mode, corner in ((RenderMode.TOP_LEFT_ALIGNED, (0, 1)), (RenderMode.BOTTOM_RIGHT_ALIGNED, (2, 3))):
            view.image_render_mode = mode
            bounds = view.game_art_bounds()
            self.assertEqual((bounds[corner[0]], bounds[corner[1]]), (view.img_offset_x, view.img_offset_y))
        view.options = []
        view.image_render_mode = RenderMode.TOP_LEFT_ALIGNED
        self.assertEqual(view.game_art_bounds()[2] - view.game_art_bounds()[0], view.img_width)

    def test_tapping_the_art_opens_the_selected_game(self):
        view = self.view()
        centre = (view.img_offset_x, view.img_offset_y)
        self.assertEqual(view.tap_index_at(centre), 0)
        self.assertTrue(view.point_is_over_game_art(centre))
        self.assertTrue(view.touch_starts_scroll(centre))
        self.assertTrue(view.touch_uses_dpad_swipe(centre))
        self.assertFalse(view.point_is_over_game_art(None))
        self.assertFalse(view.touch_uses_dpad_swipe(None))
        top, height = view.get_row_geometry()
        self.assertEqual(view.tap_index_at((5, top + height * 1.5)), 1)
        self.assertIsNone(view.tap_index_at((5, top + 1)))  # the selected row: a tap does not start it

    def test_no_art_is_not_tappable(self):
        view = self.view(image_path=None)
        self.assertFalse(view.point_is_over_game_art((view.img_offset_x, view.img_offset_y)))

    def test_image_edges(self):
        view = self.view()
        for mode, expected in ((RenderMode.TOP_LEFT_ALIGNED, view.img_offset_x),
                               (RenderMode.TOP_RIGHT_ALIGNED, view.img_offset_x - view.img_width),
                               (RenderMode.TOP_CENTER_ALIGNED, view.img_offset_x - view.img_width // 2)):
            view.image_render_mode = mode
            self.assertEqual(view.get_img_x_starting(), expected)

    def test_touch_scroll_bounds_leave_out_the_image(self):
        self.assertIsNone(self.view().touch_edge_scroll_bounds())
        below = self.view("TEXT_BELOW_IMAGE")
        self.assertEqual(below.touch_edge_scroll_bounds()[0], below.img_offset_y + below.img_height)
        above = self.view("TEXT_ABOVE_IMAGE")
        self.assertEqual(above.touch_edge_scroll_bounds(), (above.base_y_offset, above.img_offset_y - above.img_height))
        self.assertEqual([above.touch_swipe_direction(*d) for d in ((9, 0), (0, 9), (0, -9))], [DOWN, DOWN, UP])

    def test_rows_beside_the_art_know_it_when_the_art_is_taller_than_wide(self):
        view = self.view("TEXT_AROUND_LEFT_IMAGE")
        view.img_width, view.img_height = 100, 300
        self.assertTrue(view.is_y_coord_in_img_box(view.img_offset_y))
        self.assertTrue(view.is_y_coord_in_img_box(view.img_offset_y + 140), "a row 140 px below the middle of "
                        "300 px high art is beside it")
        self.assertFalse(view.is_y_coord_in_img_box(view.img_offset_y + 160))
        for mode, inside, outside in ((RenderMode.TOP_LEFT_ALIGNED, 290, -10), (RenderMode.BOTTOM_RIGHT_ALIGNED, -290, 10)):
            view.image_render_mode = mode
            self.assertEqual([view.is_y_coord_in_img_box(view.img_offset_y + y) for y in (inside, outside)], [True, False])

    def test_a_long_name_scrolls_after_a_second(self):
        view = self.view()
        self.now = 100
        with mock.patch("views.image_list_view.time.perf_counter", side_effect=lambda: self.now):
            for self.now in (100, 100.5, 101.1, 101.2, 101.3):
                view.get_selection()
            self.assertGreater(view.scroll_text_amount, 1)
            self.ui.press("down")
            view.get_selection()
            view.get_selection()
        self.assertEqual(view.scroll_text_amount, 0)


class DescriptiveListTest(ViewTestCase):
    def view(self, selected=0, **fields):
        return ViewCreator.create_view(ViewType.ICON_AND_DESC, self.entries(**fields), "Title", selected)

    def test_rows_show_names_values_and_descriptions(self):
        self.start()
        view = self.view(value_text="<    On    >", description="About it", icon=None)
        self.assertEqual(self.label_after(view, "down", "down"), "Cat")
        self.assertLessEqual({"Title", "Ant", "About it"}, set(self.ui.texts()))
        self.assertTrue(any("On" in text for text in self.ui.texts()))

    def test_opens_with_the_selection_in_view(self):
        self.start()
        view = ViewCreator.create_view(ViewType.ICON_AND_DESC, self.entries([f"{n:02}" for n in range(30)]), "T", 25)
        self.assertLessEqual(view.current_top, 25)
        self.assertGreater(view.current_bottom, 25)
        self.assertEqual(view.get_row_geometry(), (Display.get_top_bar_height() + 5, view.each_entry_height))

    def test_the_row_height_comes_from_the_fonts_not_from_every_row(self):
        self.start(theme={"useTextForLineHeight": True})
        self.assertTrue(Theme.get_use_text_for_line_height())
        rows = [GridOrListEntry(f"Game {n}", description=f"About {n}") for n in range(30)]
        with mock.patch.object(Display, "get_text_dimensions_using_font", side_effect=Display.get_text_dimensions_using_font) as measure:
            view = ViewCreator.create_view(ViewType.ICON_AND_DESC, rows, "T", 0)
        self.assertLess(measure.call_count, 10)
        tallest = sum(max(Display.get_text_dimensions(purpose, text)[1] for text in texts) for purpose, texts in (
            (FontPurpose.DESCRIPTIVE_LIST_TITLE, [row.get_primary_text() for row in rows]),
            (FontPurpose.DESCRIPTIVE_LIST_DESCRIPTION, [row.get_description() for row in rows])))
        self.assertGreaterEqual(view.each_entry_height, tallest + Theme.get_descriptive_list_text_offset_y())

    def test_a_row_in_the_fallback_font_is_measured_with_it(self):
        self.start()
        view, heights = self.view(), {}
        fonts, fallback = {FontPurpose.LIST: mock.Mock(font="own")}, {FontPurpose.LIST: mock.Mock(font="fallback")}
        with mock.patch.multiple(Display, fonts=fonts, fallback_fonts=fallback), \
                mock.patch.object(Display, "requires_fallback_font", side_effect=lambda text, purpose: not text.isascii()), \
                mock.patch.object(Display, "get_text_dimensions_using_font", side_effect=lambda font, text: (0, {"own": 20, "fallback": 30}[font])) as measure:
            self.assertEqual([view._get_text_height(FontPurpose.LIST, text, heights) for text in ("a", "\u30b2", "b", "\u30a2")], [20, 30, 20, 30])
        self.assertEqual(measure.call_count, 2)

    def test_the_image_may_stand_in_for_the_icon(self):
        self.start()
        view = ViewCreator.create_view(ViewType.ICON_AND_DESC, self.entries(image_path=self.art()), "T", 0,
                                       icon_and_desc_use_image_in_place_of_icon=True)
        view.get_selection()
        self.assertIn("icon-folder.png", self.ui.images())

    def test_alphabetical_order_is_noticed(self):
        self.start()
        view = self.view()
        self.assertTrue(view.options_are_alphabetized())
        view.set_options(self.entries(["B", "A"]) + [GridOrListEntry(None, value=0)])
        self.assertFalse(view.options_are_alphabetized())
        self.assertEqual(len(view.options), 2)


class GridTest(ViewTestCase):
    def view(self, rows=2, cols=3, names=None, selected=0, **kwargs):
        options = self.entries(names, image_path=self.art())
        return ViewCreator.create_view(ViewType.GRID, options, "Title", selected, rows=rows, cols=cols, **kwargs)

    def test_buttons(self):
        self.start()
        for buttons, expected in ((("right",), "Bat"), (("left",), "Gnu"), (("down",), "Cow"), (("up",), "Gnu"),
                                  (("right", "up"), "Ant"), (("down", "up"), "Ant"), (("r1",), "Fox"),
                                  (("down", "down", "down", "down"), "Ant"), (("l2",), "Gnu"),
                                  (("right", "right", "r2"), "Dog")):
            with self.subTest(buttons=buttons):
                self.assertEqual(self.label_after(self.view(), *buttons), expected)
        self.assertIs(self.choose(self.view(), "b").get_input(), B)

    def test_a_page_shows_rows_times_columns(self):
        self.start()
        self.view().get_selection()
        self.assertLessEqual({"Ant", "Eel", "1/", "8", "A", "Title"}, set(self.ui.texts()))
        self.assertNotIn("Fox", self.ui.texts())
        self.assertEqual(self.ui.images().count("icon-folder.png"), 6)

    def test_text_can_be_hidden(self):
        self.start()
        self.view(show_grid_text=False).get_selection()
        self.assertNotIn("Ant", self.ui.texts())

    def test_the_selection_may_name_itself_in_a_bar(self):
        self.start()
        self.view(show_grid_text=False, set_top_bar_text_to_selection=True).get_selection()
        self.assertIn("Ant", self.ui.texts())
        self.assertNotIn("Title", self.ui.texts())
        self.view(show_grid_text=False, set_bottom_bar_text_to_selection=True).get_selection()
        self.assertLessEqual({"Ant", "Title"}, set(self.ui.texts()))

    def test_one_row_wraps_and_has_no_index(self):
        self.start()
        view = self.view(rows=1)
        self.choose(view, "left", "a")
        self.assertLessEqual({"Gnu", "Ant", "Bat"}, set(self.ui.texts()))
        self.assertNotIn("8", self.ui.texts())

    def test_a_missing_image_is_replaced(self):
        self.start()
        options = self.entries(image_path="nothing.png")
        ViewCreator.create_view(ViewType.GRID, options, "T", 0, rows=1, cols=2,
                                missing_image_path=self.art()).get_selection()
        self.assertEqual(self.ui.images().count("icon-folder.png"), 2)

    def test_resized_images_get_a_padded_highlight(self):
        self.start()
        view = self.view(grid_resized_width=100, grid_resized_height=80, grid_resize_type=ResizeType.ZOOM)
        view.get_selection()
        images = {os.path.basename(d[0]): d for d in self.ui.draws("image") if d[0]}
        self.assertEqual(images["icon-folder.png"][4:6], (100, 80))
        self.assertEqual(images[os.path.basename(view.selected_bg)][4:6], (int(120 * 1.05), int(100 * 1.05)))
        self.assertIsNone(self.view(grid_resized_width=0, grid_resized_height=0).resized_width)

    def test_touch(self):
        self.start()
        view = self.view()
        width, top = view.icon_width, Display.get_top_bar_height()
        height = Display.get_usable_screen_height() / 2
        fifth = (10 + width * 1.5, top + height * 1.5)
        selection = self.touch(view, ControllerInput.TOUCH_TAP, fifth)
        self.assertEqual((selection.get_input(), selection.get_index()), (A, 4))
        self.touch(view, ControllerInput.TOUCH_DRAG, (15, top + 5))
        self.assertEqual(view.selected, 0)
        self.touch(view, ControllerInput.TOUCH_SCROLL_UP, fifth)
        self.assertEqual(view.current_left, 3)
        self.touch(view, ControllerInput.TOUCH_SCROLL_DOWN, fifth)
        self.assertEqual(view.current_left, 0)

    def test_touch_questions_for_rows(self):
        self.start()
        view = self.view()
        top = Display.get_top_bar_height()
        self.assertEqual((view.touch_scroll_axis(), view.touch_edge_scroll_axis()), ("vertical", "vertical"))
        self.assertEqual(view.touch_scroll_step_size(), Display.get_usable_screen_height() / 2)
        self.assertTrue(view.touch_scroll_other_axis_follows_finger())
        self.assertFalse(view.touch_ignores_vertical_swipes())
        self.assertFalse(view.touch_follows_finger_from_anywhere())
        self.assertEqual([view.touch_uses_dpad_swipe(p) for p in (None, (1, 1), (1, top + 5), (1, 479))],
                         [False, True, False, True])
        self.assertFalse(view.touch_starts_scroll((15, top + 5)))
        self.assertTrue(view.touch_starts_scroll((15 + view.icon_width, top + 5)))
        self.assertEqual([view.touch_swipe_direction(*d) for d in ((9, 0), (-9, 0), (0, 9))], [RIGHT, LEFT, None])

    def test_touch_questions_for_one_row(self):
        self.start()
        view = self.view(rows=1)
        self.assertEqual((view.touch_scroll_axis(), view.touch_edge_scroll_axis()), ("horizontal", "horizontal"))
        self.assertEqual(view.touch_scroll_step_size(), view.icon_width)
        self.assertTrue(view.touch_ignores_vertical_swipes())
        self.assertFalse(view.touch_uses_dpad_swipe((1, 1)))
        self.touch(view, ControllerInput.TOUCH_SCROLL_LEFT, (0, 0))
        self.assertEqual(view.current_left, 1)
        self.touch(view, ControllerInput.TOUCH_SCROLL_RIGHT, (0, 0))
        self.assertEqual(view.current_left, 0)
        few = self.view(rows=1, names=["Ant", "Bat"])
        self.assertEqual(few.touch_drag_index_at((15 + few.icon_width, 470)), 1)  # anywhere below its column

    def test_skip_by_letter_is_a_setting_without_a_main_menu(self):
        self.start(theme={"skipMainMenu": True})
        self.assertEqual(self.label_after(self.view(rows=2, cols=2, names=["A1", "A2", "A3", "A4", "A5", "B1"]), "r2"),
                         "A5")
        self.ui.config.set_skip_by_letter(True)
        self.assertEqual(self.label_after(self.view(rows=2, cols=2, names=["A1", "A2", "A3", "A4", "A5", "B1"]), "r2"),
                         "B1")

    def test_nothing_is_selected_outside_the_list(self):
        self.start()
        view = self.view()
        view.selected = 99
        self.assertIsNone(view.get_selected_option())


class FullScreenGridTest(ViewTestCase):
    def view(self, names=None, selected=0, **kwargs):
        options = self.entries(names, image_path=self.art(), description="Folder")
        return ViewCreator.create_view(ViewType.FULLSCREEN_GRID, options, "Title", selected, rows=1, cols=1, **kwargs)

    def test_buttons(self):
        self.start()
        self.ui.config.set_animations_enabled(False)
        for buttons, expected in ((("right",), "Bat"), (("left",), "Gnu"), (("up",), "Bat"), (("down",), "Gnu"),
                                  (("r1",), "Eel"), (("l1",), "Cow"), (("right", "right", "r2"), "Dog"),
                                  (("l2",), "Gnu")):
            with self.subTest(buttons=buttons):
                self.assertEqual(self.label_after(self.view(), *buttons), expected)
        self.assertIs(self.choose(self.view(), "b").get_input(), B)

    def test_one_game_fills_the_screen_and_the_names_line_the_bottom(self):
        self.start()
        self.view().get_selection()
        self.assertEqual(self.ui.images().count("icon-folder.png"), 1)
        self.assertLessEqual({"Ant", "Bat", "Folder", "Title"}, set(self.ui.texts()))

    def test_without_the_overlay(self):
        self.start()
        self.view(full_screen_grid_render_text_overlay=False).get_selection()
        self.assertNotIn("Folder", self.ui.texts())

    def test_true_full_screen_has_no_names_below(self):
        self.start()
        view = self.view(image_resize_height_multiplier=1.0)
        view.get_selection()
        self.assertEqual((view.resized_height, view.get_top_bar_height()), (480, 0))
        self.assertNotIn("Bat", self.ui.texts())

    def test_the_selection_may_name_itself_in_the_top_bar(self):
        self.start()
        self.view(set_top_bar_text_to_selection=True).get_selection()
        self.assertNotIn("Title", self.ui.texts())
        self.assertNotIn("Folder", self.ui.texts())

    def test_a_missing_image_is_replaced(self):
        self.start()
        options = self.entries(image_path="nothing.png")
        ViewCreator.create_view(ViewType.FULLSCREEN_GRID, options, "T", 0, rows=1, cols=1,
                                missing_image_path=self.art()).get_selection()
        self.assertIn("icon-folder.png", self.ui.images())

    def test_fit_and_zoom_place_the_image(self):
        self.start()
        for resize_type, mode in ((ResizeType.FIT, RenderMode.TOP_CENTER_ALIGNED),
                                  (ResizeType.ZOOM, RenderMode.MIDDLE_CENTER_ALIGNED)):
            self.view(full_screen_grid_resize_type=resize_type).get_selection()
            drawn = [d for d in self.ui.draws("image") if d[0] == self.art()][0]
            self.assertEqual((drawn[1], drawn[3], drawn[6]), (320, mode, resize_type))

    def test_moving_slides_from_one_to_the_next(self):
        self.start()
        clock = iter(i * 0.05 for i in range(1000))
        with mock.patch("views.full_screen_grid_view.time.time", side_effect=lambda: next(clock)):
            for buttons in (("right",), ("left",), ("up",), ("down",)):
                view, before = self.view(), len(self.ui.frames)
                self.assertEqual(view.selected, 0)
                self.label_after(view, *buttons)
                self.assertGreater(len(self.ui.frames) - before, 3)
                self.assertEqual(view.animated_count, 1)

    def test_the_names_below_start_so_the_selected_one_shows(self):
        self.start()
        names = [f"{n:010}" for n in range(30)]
        view = self.view(names=names, selected=20)
        start = view.calculate_start_index()
        self.assertLessEqual(start, 20)
        self.assertGreater(start, 0)
        view.get_selection()
        self.assertIn(names[20], self.ui.texts())

    def test_touch(self):
        self.start()
        view = self.view()
        self.assertIsNone(view.touch_index_at((1, 1)))
        self.assertEqual([view.touch_swipe_direction(*d) for d in ((9, 0), (-9, 0), (0, 9), (0, -9))],
                         [LEFT, RIGHT, DOWN, UP])
        view.set_options([])
        self.assertIsNone(view.get_selected_option())


class CarouselTest(ViewTestCase):
    def view(self, names=None, selected=0, cols=3, **kwargs):
        options = self.entries(names, image_path=self.art())
        kwargs.setdefault("set_bottom_bar_text_to_selection", True)
        return ViewCreator.create_view(ViewType.CAROUSEL, options, "Title", selected, carousel_cols=cols, **kwargs)

    def test_buttons(self):
        self.start()
        self.ui.config.set_animations_enabled(False)
        for vertical in (False, True):
            for buttons, expected in ((("right",), "Bat"), (("left",), "Gnu"), (("up",), "Gnu"), (("down",), "Bat"),
                                      (("r1",), "Cow"), (("l1",), "Eel"), (("right", "right", "r2"), "Dog"),
                                      (("l2",), "Gnu")):
                with self.subTest(buttons=buttons, vertical=vertical):
                    self.assertEqual(self.label_after(self.view(veritcal_carousel=vertical), *buttons), expected)
        self.assertIs(self.choose(self.view(), "b").get_input(), B)

    def test_shoulders_leave_when_the_main_menu_is_skipped(self):
        self.start(theme={"skipMainMenu": True})
        self.assertIs(self.choose(self.view(), "l1").get_input(), ControllerInput.L1)
        self.assertIs(self.choose(self.view(), "r1").get_input(), ControllerInput.R1)

    def test_a_short_list_repeats_but_counts_once(self):
        self.start()
        view = self.view(names=["Ant", "Bat"])
        self.assertGreater(len(view.options), 2)
        view.get_selection()
        self.assertLessEqual({"1/", "2"}, set(self.ui.texts()))

    def test_an_even_column_count_is_made_odd(self):
        self.start()
        self.assertEqual([self.view(cols=cols).cols for cols in (1, 3, 4)], [3, 3, 5])

    def test_the_selection_is_drawn_last_and_in_the_middle(self):
        self.start()
        for extra in ({}, {"carousel_sides_hang_off_edge": True}, {"carousel_shrink_further_away": True},
                      {"carousel_fixed_width": 120, "carousel_fixed_selected_width": 200, "carousel_x_offset": 5}):
            with self.subTest(**extra):
                self.view(**extra).get_selection()
                drawn = [d for d in self.ui.draws("image") if d[0] == self.art()]
                self.assertGreaterEqual(len(drawn), 3)
                self.assertAlmostEqual(drawn[-1][1], 320, delta=6)

    def test_vertical(self):
        self.start()
        for extra in ({}, {"carousel_sides_hang_off_edge": True},
                      {"carousel_fixed_width": 120, "carousel_fixed_selected_width": 200}):
            with self.subTest(**extra):
                self.view(veritcal_carousel=True, **extra).get_selection()
                drawn = [d for d in self.ui.draws("image") if d[0] == self.art()]
                self.assertAlmostEqual(drawn[-1][2], 240, delta=6)

    def test_moving_animates_both_ways(self):
        self.start()
        for vertical in (False, True):
            for hang in (False, True):
                for button in ("right", "left"):
                    with self.subTest(vertical=vertical, hang=hang, button=button):
                        view = self.view(veritcal_carousel=vertical, carousel_sides_hang_off_edge=hang)
                        before = len(self.ui.frames)
                        self.label_after(view, button)
                        self.assertGreater(len(self.ui.frames) - before, 6)
                        self.assertEqual(view.animated_count, 1)

    def test_each_frame_starts_with_an_empty_screen(self):
        self.start()
        present, first_draws = Display.present.__func__, []

        def spy(cls, *args):
            first_draws.append(cls._frame_draws[0][0])
            present(cls, *args)
        for vertical in (False, True):
            view = self.view(veritcal_carousel=vertical)
            with mock.patch.object(Display, "present", classmethod(spy)):
                self.label_after(view, "right")
        self.assertGreater(len(first_draws), 12)
        self.assertEqual(set(first_draws), {"clear"})

    def test_a_page_is_not_animated(self):
        self.start()
        view = self.view()
        before = len(self.ui.frames)
        self.label_after(view, "r1")
        self.assertEqual(len(self.ui.frames) - before, 2)

    def test_an_image_may_bring_its_own_background_and_overlay(self):
        self.start()
        folder = self.ui.root / "icons"
        for name in ("", "bg", "overlay"):
            (folder / name).mkdir(parents=True, exist_ok=True)
            shutil.copy(self.art(), folder / name / "a.png")
        options = self.entries(image_path=str(folder / "a.png"))
        view = ViewCreator.create_view(ViewType.CAROUSEL, options, "T", 0, carousel_cols=3,
                                       set_top_bar_text_to_selection=True)
        view.get_selection()
        paths = [d[0] for d in self.ui.draws("image")]
        self.assertIn(str(folder / "bg" / "a.png"), paths)
        self.assertIn(str(folder / "overlay" / "a.png"), paths)
        self.choose(view, "a")
        self.assertEqual(Display.bg_path, Theme.background())

    def test_a_missing_image_is_replaced(self):
        self.start()
        options = self.entries(image_path="nothing.png")
        ViewCreator.create_view(ViewType.CAROUSEL, options, "T", 0, carousel_cols=3,
                                missing_image_path=self.art()).get_selection()
        self.assertEqual(self.ui.images().count("icon-folder.png"), 3)

    def test_an_offset_draws_from_the_bottom(self):
        self.start()
        self.assertIs(self.view().get_img_render_mode(), RenderMode.MIDDLE_CENTER_ALIGNED)
        self.assertIs(self.view(carousel_additional_y_offset=5).get_img_render_mode(), RenderMode.BOTTOM_CENTER_ALIGNED)

    def test_new_options_do_not_replace_the_old(self):
        self.start()
        view = self.view()
        view.set_options([])
        self.assertEqual(view.get_selected_option().get_primary_text(), "Ant")
        view.selected = 1000
        self.assertIsNone(view.get_selected_option())

    def test_touch(self):
        self.start()
        self.ui.config.set_animations_enabled(False)
        for vertical in (False, True):
            with self.subTest(vertical=vertical):
                view = self.view(veritcal_carousel=vertical)
                self.assertIsNone(view.touch_option_at_point((1, 1)))  # not drawn yet
                view.get_selection()
                self.assertIsNone(view.touch_index_at((320, 240)))
                self.assertEqual(view.touch_option_at_point((320, 240)), 0)
                after = (320, view.prev_y_offsets[-1]) if vertical else (view.prev_x_offsets[-1], 240)
                selection = self.touch(view, ControllerInput.TOUCH_TAP, after)
                self.assertEqual((selection.get_input(), selection.get_index()), (A, 1))
        self.assertIsNone(self.view().touch_option_at_point(None))

    def test_a_tap_on_the_bars_is_not_on_an_image(self):
        self.start()
        view = self.view()
        view.get_selection()
        self.assertIsNone(view.touch_option_at_point((320, 2)))

    def test_swipes_follow_the_carousel(self):
        self.start()
        self.assertEqual([self.view().touch_swipe_direction(*d) for d in ((9, 0), (-9, 0), (0, 9))], [LEFT, RIGHT, None])
        self.assertEqual([self.view(veritcal_carousel=True).touch_swipe_direction(*d) for d in ((0, 9), (0, -9), (9, 0))],
                         [UP, DOWN, None])


class CarouselWindowTest(ViewTestCase):
    """Which options are on screen while a carousel moves by selected_offset."""

    def test_the_selected_option_is_always_found(self):
        self.start()
        for names in (self.NAMES, self.NAMES[:5]):
            for hang in (False, True):
                view = CarouselView("t", self.entries(names), cols=5, sides_hang_off_edge=hang)
                for selected in range(len(names)):
                    for offset in (-1, 0, 1):
                        with self.subTest(names=len(names), hang=hang, selected=selected, offset=offset):
                            view.selected, view.selected_offset = selected, offset
                            visible, index = view.get_visible_options()
                            self.assertIs(visible[index], view.options[selected])


if __name__ == "__main__":
    unittest.main()
