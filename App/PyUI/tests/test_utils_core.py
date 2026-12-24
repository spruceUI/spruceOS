"""Throttle, TimeLogger, ProcessRunner, the enum steppers and the progress bar geometry."""
import logging
import sys
import threading
import time
import unittest

from tests.support import TestSupport

from devices.utils import process_runner
from devices.utils.process_runner import ProcessRunner
from display import resize_type
from display.resize_type import ResizeType
from utils.progress_bar_geometry import ProgressBarGeometry
from utils import throttle
from utils.time_logger import TimeLogger
from views import view_type
from views.view_type import ViewType


class ThrottleTest(unittest.TestCase):
    def test_caches_for_the_window_then_reads_again(self):
        calls = []

        @throttle.limit_refresh(seconds=0.05)
        def read():
            calls.append(1)
            return len(calls)

        self.assertEqual((read(), read()), (1, 1))
        time.sleep(0.07)
        self.assertEqual(read(), 2)

    def test_force_refresh_drops_the_value_once(self):
        calls = []

        @throttle.limit_refresh(seconds=100)
        def read():
            calls.append(1)
            return len(calls)

        read()
        read.force_refresh()
        self.assertEqual((read(), read()), (2, 2))

    def test_classmethod_is_cached_per_function(self):
        class Source:
            reads = 0

            @throttle.limit_refresh(seconds=100)
            @classmethod
            def value(cls):
                cls.reads += 1
                return cls.reads

        self.assertEqual((Source.value(), Source.value()), (1, 1))
        Source.value.force_refresh()
        self.assertEqual(Source.value(), 2)

    def test_fast_window_while_the_deadline_is_ahead(self):
        class Source:
            fast_until = 0
            reads = 0

            @throttle.limit_refresh(seconds=100, fast_seconds=0.01, fast_while="fast_until")
            def value(self):
                Source.reads += 1
                return Source.reads

        source = Source()
        self.assertEqual(source.value(), 1)
        time.sleep(0.02)
        self.assertEqual(source.value(), 1)  # slow window: still cached
        Source.fast_until = time.time() + 5
        time.sleep(0.02)
        self.assertEqual(source.value(), 2)  # fast window: read again

    def test_background_refresh_returns_the_cached_value_at_once(self):
        release = threading.Event()
        calls = []

        @throttle.limit_refresh(seconds=0, background=True)
        def read():
            calls.append(1)
            if len(calls) == 1:
                return "old"
            release.wait(2)
            return "new"

        self.assertEqual(read(), "old")  # first read waits for its result
        started = time.monotonic()
        self.assertEqual(read(), "old")  # stale: old value at once, refresh in the background
        self.assertEqual(read(), "old")  # a refresh is running: no second one starts
        self.assertLess(time.monotonic() - started, 1)
        self.assertEqual(len(calls), 2)
        release.set()
        deadline = time.monotonic() + 2
        while read() != "new" and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(read(), "new")

    def test_background_refresh_failure_is_logged_and_keeps_the_value(self):
        calls = []

        @throttle.limit_refresh(seconds=0, background=True)
        def read():
            calls.append(1)
            if len(calls) > 1:
                raise RuntimeError("boom")
            return "first"

        self.assertEqual(read(), "first")
        with self.assertLogs(TestSupport.LOGGER_NAME, level="ERROR"):
            read()
            deadline = time.monotonic() + 2
            while len(calls) < 2 and time.monotonic() < deadline:
                time.sleep(0.01)
            time.sleep(0.05)
        self.assertEqual(read(), "first")

    def test_concurrent_first_reads_run_once(self):
        calls = []

        @throttle.limit_refresh(seconds=100)
        def read():
            calls.append(1)
            time.sleep(0.05)
            return "value"

        results = []
        threads = [threading.Thread(target=lambda: results.append(read())) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(results, ["value"] * 4)
        self.assertEqual(len(calls), 1)


class TimeLoggerTest(unittest.TestCase):
    def test_logs_how_long_the_block_took(self):
        logger = logging.getLogger("pyui-tests.timing")
        with self.assertLogs(logger, level="INFO") as logs:
            with TimeLogger.log_timing("Loading", logger):
                pass
        self.assertEqual(len(logs.records), 1)
        self.assertRegex(logs.output[0], r"Loading completed in \d+\.\d mS")

    def test_logs_even_when_the_block_raises(self):
        logger = logging.getLogger("pyui-tests.timing")
        with self.assertLogs(logger, level="INFO"), self.assertRaises(KeyError):
            with TimeLogger.log_timing("Failing", logger):
                raise KeyError()

    def test_disabled_logs_nothing(self):
        logger = logging.getLogger("pyui-tests.timing")
        logger.setLevel(logging.INFO)
        with self.assertNoLogs(logger):
            with TimeLogger.log_timing("Quiet", logger, log_enabled=False):
                pass


class ProcessRunnerTest(unittest.TestCase):
    def test_caller_info_names_the_calling_function(self):
        def caller():
            return helper()

        def helper():
            return process_runner.get_caller_info()

        self.assertRegex(caller(), r"^test_utils_core\.py:\d+ in caller\(\)$")

    def test_run_returns_the_result_and_logs_with_the_caller(self):
        with self.assertLogs(TestSupport.LOGGER_NAME, level="DEBUG") as logs:
            result = ProcessRunner.run([sys.executable, "-c", "print('out')"], print=True)
        self.assertEqual(result.stdout.strip(), "out")
        self.assertTrue(any("test_utils_core.py" in line and "Executing" in line for line in logs.output))
        self.assertTrue(any("stdout: out" in line for line in logs.output))

    def test_run_cmd_returns_output_and_never_raises(self):
        self.assertEqual(ProcessRunner.run_cmd("t", [sys.executable, "-c", "print('hi')"], log_stdout=False).strip(), "hi")
        self.assertEqual(ProcessRunner.run_cmd("t", ["no-such-program-pyui-test"], log_stdout=False), "")


class EnumStepperTest(unittest.TestCase):
    def test_view_type_skips_popup_by_default_and_wraps(self):
        self.assertEqual([v.name for v in ViewType],
                         ["ICON_AND_DESC", "FULLSCREEN_GRID", "GRID", "TEXT_AND_IMAGE", "TEXT_ONLY", "POPUP", "CAROUSEL"])
        self.assertEqual(view_type.get_next_view_type(ViewType.TEXT_ONLY, 1), ViewType.CAROUSEL)
        self.assertEqual(view_type.get_next_view_type(ViewType.CAROUSEL, 1), ViewType.ICON_AND_DESC)
        self.assertEqual(view_type.get_next_view_type(ViewType.ICON_AND_DESC, -1), ViewType.CAROUSEL)

    def test_view_type_with_an_explicit_exclusion(self):
        self.assertEqual(view_type.get_next_view_type(ViewType.TEXT_ONLY, 1, []), ViewType.POPUP)
        self.assertEqual(view_type.get_next_view_type(ViewType.GRID, 1, [ViewType.TEXT_AND_IMAGE]), ViewType.TEXT_ONLY)
        with self.assertRaises(ValueError):
            view_type.get_next_view_type(ViewType.POPUP, 1)

    def test_resize_type(self):
        self.assertEqual([r.name for r in ResizeType], ["FIT", "ZOOM", "NONE"])
        self.assertEqual(resize_type.get_next_resize_type(ResizeType.NONE, 1), ResizeType.FIT)
        self.assertEqual(resize_type.get_next_resize_type(ResizeType.FIT, -1), ResizeType.NONE)
        self.assertEqual(resize_type.get_next_resize_type(ResizeType.FIT, 1, [ResizeType.ZOOM]), ResizeType.NONE)
        with self.assertRaises(ValueError):
            resize_type.get_next_resize_type(ResizeType.ZOOM, 1, [ResizeType.ZOOM])


class ProgressBarGeometryTest(unittest.TestCase):
    def compute(self, **kwargs):
        return ProgressBarGeometry.compute(**kwargs)

    def test_bar_is_centred_at_seventy_percent(self):
        geo = self.compute(screen_w=640, percent=50)
        self.assertEqual((geo.bar_width, geo.x, geo.cells, geo.lit_cells), (448, 96, 20, 10))
        self.assertIsNone(geo.y)
        self.assertAlmostEqual(geo.cells * geo.cell_size + (geo.cells - 1) * geo.gap, geo.bar_width)

    def test_cell_size_given_solves_the_gap(self):
        geo = self.compute(screen_w=640, percent=100, cells=10, cell_px=40)
        self.assertEqual(geo.cell_size, 40)
        self.assertAlmostEqual(geo.gap, (448 - 400) / 9)
        self.assertEqual(geo.lit_cells, 10)

    def test_gap_given_solves_the_cell_size(self):
        geo = self.compute(screen_w=1000, percent=0, cells=5, gap_px=10)
        self.assertEqual(geo.gap, 10)
        self.assertAlmostEqual(geo.cell_size, (700 - 40) / 5)
        self.assertEqual(geo.lit_cells, 0)

    def test_percent_is_clamped(self):
        self.assertEqual(self.compute(screen_w=640, percent=250).percent, 100.0)
        self.assertEqual(self.compute(screen_w=640, percent=-5).lit_cells, 0)

    def test_rejects_bad_arguments(self):
        for kwargs in ({"screen_w": 0}, {"cells": 0}, {"width_ratio": 0}, {"width_ratio": 1.5},
                       {"cell_px": 0}, {"gap_px": -1}):
            arguments = {"screen_w": 640, "percent": 10, **kwargs}
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.compute(**arguments)


if __name__ == "__main__":
    unittest.main()
