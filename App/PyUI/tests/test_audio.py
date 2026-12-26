"""The audio players: SDL_mixer on a worker thread (with SDL's dummy sound card), /dev/dsp on the Miyoo Mini, and none."""
import os
import subprocess
import time
import unittest
import wave
from types import SimpleNamespace
from unittest import mock

import sdl2.sdlmixer as sdlmixer

from tests.support import TestSupport

TestSupport.use_pyui_config(unittest.TestCase())

from audio import audio_player_oss, sdl2_audio_player
from audio.audio_player_delegate_sdl2 import AudioPlayerDelegateSdl2
from audio.audio_player_none import AudioPlayerNone
from audio.audio_player_oss import AudioPlayerOss
from audio.sdl2_audio_player import Sdl2AudioPlayer


class AudioTestCase(unittest.TestCase):
    def setUp(self):
        TestSupport.logger()
        self.dir = TestSupport.temp_dir(self)

    def wav(self, name="click.wav", width=2, rate=22050):
        path = self.dir / name
        with wave.open(str(path), "wb") as sound:
            sound.setnchannels(1)
            sound.setsampwidth(width)
            sound.setframerate(rate)
            sound.writeframes(b"\1\0" * 2000)
        return str(path)


class Sdl2AudioPlayerTest(AudioTestCase):
    def setUp(self):
        super().setUp()
        self.assertFalse(Sdl2AudioPlayer._running)
        saved = {name: getattr(Sdl2AudioPlayer, name) for name in ("_current_volume", "_idle_release", "IDLE_RELEASE_SEC")}
        self.addCleanup(lambda: [setattr(Sdl2AudioPlayer, name, value) for name, value in saved.items()])
        self.calls = []
        for name in ("Mix_PlayChannel", "Mix_PlayMusic", "Mix_HaltChannel", "Mix_HaltMusic", "Mix_CloseAudio", "Mix_OpenAudio",
                     "Mix_Volume", "Mix_VolumeMusic"):
            self.watch(name)
        self.addCleanup(Sdl2AudioPlayer.audio_cleanup)
        self.player = AudioPlayerDelegateSdl2()

    def watch(self, name):
        real = getattr(sdlmixer, name)

        def call(*args):
            result = real(*args)
            self.calls.append((name, *(arg for arg in args if isinstance(arg, int)), result))
            return result
        self.patch(sdlmixer, name, call)

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def do(self, command, *args):
        """The worker's answer to a command, which also means everything before it is done."""
        return Sdl2AudioPlayer._send_cmd(command, *args, expect_reply=True)

    def named(self, name):
        return [call[1:] for call in self.calls if call[0] == name]

    def wait_until(self, true):
        deadline = time.monotonic() + 5
        while not true() and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertTrue(true())

    def test_sounds_are_loaded_first_then_played(self):
        click = self.wav()
        self.assertFalse(self.do("play_wav_once", click))
        self.assertTrue(self.player.load_wav(click) is None and self.do("preload_wav", click))
        self.player.audio_play_wav(click)
        self.assertTrue(self.do("play_wav_once", click))
        self.assertEqual([call[:2] for call in self.named("Mix_PlayChannel")], [(-1, 0)] * 2)
        self.assertFalse(self.do("preload_wav", str(self.dir / "gone.wav")))

    def test_volume_goes_from_zero_to_ten(self):
        for volume, level in ((0, 0), (5, 64), (10, 128), (99, 128), (-1, 0)):
            self.player.audio_set_volume(volume)
            self.do("init")
            self.assertEqual((Sdl2AudioPlayer._current_volume, self.named("Mix_VolumeMusic")[-1][0]), (level, level))

    def test_a_loop_is_replaced_and_stopped(self):
        self.player.audio_loop_wav(self.wav("a.wav"))
        self.assertTrue(self.do("start_loop_wav", self.wav("b.wav")))
        self.assertEqual([call[1] for call in self.named("Mix_PlayChannel")], [-1, -1])
        self.assertEqual(len(self.named("Mix_HaltChannel")), 1)
        self.player.audio_stop_loop()
        self.do("init")
        self.assertEqual(len(self.named("Mix_HaltChannel")), 2)
        self.assertFalse(self.do("start_loop_wav", str(self.dir / "gone.wav")))

    def test_music_plays_from_its_converted_copy(self):
        song = self.wav("song.wav")
        with mock.patch.object(Sdl2AudioPlayer, "mp3_to_safe_ogg", side_effect=lambda path: song if path == "song.mp3" else path):
            self.player.audio_loop_mp3("song.mp3")
            self.assertTrue(self.do("start_loop_music", "song.mp3"))
            self.assertFalse(self.do("start_loop_music", None))
            self.assertFalse(self.do("start_loop_music", str(self.dir / "gone.ogg")))
        self.assertEqual([call[0] for call in self.named("Mix_PlayMusic")], [-1, -1])
        self.assertEqual(len(self.named("Mix_HaltMusic")), 2)

    def test_failures_to_play(self):
        click = self.wav()
        self.do("preload_wav", click)
        with mock.patch.object(Sdl2AudioPlayer, "mp3_to_safe_ogg", return_value=click):
            for answer in (mock.Mock(return_value=-1), mock.Mock(side_effect=OSError("no"))):
                with mock.patch.multiple(sdlmixer, Mix_PlayChannel=answer, Mix_PlayMusic=answer), \
                        self.assertLogs("pyui-tests", "WARNING"):
                    self.assertEqual([self.do("play_wav_once", click), self.do("start_loop_wav", click),
                                      self.do("start_loop_music", "x")], [False] * 3)
        with mock.patch.object(sdlmixer, "Mix_LoadWAV", side_effect=OSError("no")), \
                mock.patch.object(sdlmixer, "Mix_LoadMUS", side_effect=OSError("no")), \
                mock.patch.object(Sdl2AudioPlayer, "mp3_to_safe_ogg", return_value="x"), self.assertLogs("pyui-tests", "WARNING"):
            self.assertEqual([self.do("preload_wav", "x"), self.do("start_loop_wav", "x"), self.do("start_loop_music", "x")], [False] * 3)
        with self.assertLogs("pyui-tests", "WARNING"):
            self.assertFalse(self.do("dance"))

    def test_reopening_the_output_keeps_the_sounds(self):
        self.assertFalse(Sdl2AudioPlayer.request_reinit())
        click = self.wav()
        self.player.queue_wav(click)
        self.player.audio_loop_wav(self.wav("music.wav"))
        self.player.audio_reopen()
        self.assertEqual((len(self.named("Mix_OpenAudio")), len(self.named("Mix_CloseAudio"))), (2, 1))
        self.assertTrue(self.do("play_wav_once", click))

    def test_a_sound_card_that_does_not_open(self):
        with mock.patch.object(sdlmixer, "Mix_OpenAudio", return_value=-1), self.assertLogs("pyui-tests", "WARNING"):
            Sdl2AudioPlayer._init()
            self.assertEqual((Sdl2AudioPlayer._initialized, Sdl2AudioPlayer._init_failed), (False, True))
            self.assertFalse(self.do("set_volume", 3))
            self.assertFalse(self.do("play_wav_once", "x"))
        self.player.audio_reopen()
        self.assertTrue(self.do("set_volume", 3))

    def test_starting_and_cleaning_up(self):
        Sdl2AudioPlayer._init()
        self.assertEqual((Sdl2AudioPlayer._initialized, Sdl2AudioPlayer._init_failed), (True, False))
        self.do("preload_wav", self.wav())
        worker = Sdl2AudioPlayer._worker_thread
        Sdl2AudioPlayer._ensure_worker()
        self.assertIs(Sdl2AudioPlayer._worker_thread, worker)
        Sdl2AudioPlayer.audio_cleanup()
        self.assertFalse(worker.is_alive())
        self.assertEqual((Sdl2AudioPlayer._worker_thread, Sdl2AudioPlayer._running, Sdl2AudioPlayer._initialized), (None, False, False))
        Sdl2AudioPlayer.audio_cleanup()
        self.assertTrue(self.do("init"))

    def test_an_idle_device_is_closed_and_opened_by_the_next_sound(self):
        click = self.wav()
        self.do("preload_wav", click)
        Sdl2AudioPlayer.IDLE_RELEASE_SEC = 0.02
        self.player.set_idle_release(True)
        self.do("stop_loop")
        self.wait_until(lambda: self.named("Mix_CloseAudio"))
        self.player.audio_set_volume(4)
        self.player.audio_reopen()
        self.assertEqual(len(self.named("Mix_OpenAudio")), 1)
        self.assertTrue(self.do("play_wav_once", click))
        self.assertEqual(len(self.named("Mix_OpenAudio")), 2)
        self.assertIn((-1, 51), [call[:2] for call in self.named("Mix_Volume")])

    def test_music_is_not_idle(self):
        Sdl2AudioPlayer.IDLE_RELEASE_SEC = 0.02
        self.player.set_idle_release(True)
        with mock.patch.object(sdlmixer, "Mix_Playing", return_value=1) as playing:
            self.do("stop_loop")
            self.wait_until(lambda: mock.call(-1) in playing.call_args_list)
            self.assertEqual(self.named("Mix_CloseAudio"), [])


class ConvertedMusicTest(AudioTestCase):
    """SDL_mixer's mp3 decoder is not trusted: music is converted to ogg once."""

    def setUp(self):
        super().setUp()
        self.mp3 = self.dir / "song.mp3"
        self.mp3.write_bytes(b"mp3")
        self.ogg = self.dir / "song.__safe__.ogg"

    def convert(self, writes=b"ogg", returncode=0, error=None):
        def run(command, **_):
            if writes is not None:
                self.ogg.write_bytes(writes)
            if error is not None:
                raise error
            return SimpleNamespace(returncode=returncode)
        with mock.patch.object(sdl2_audio_player.subprocess, "run", side_effect=run) as self.ffmpeg:
            return Sdl2AudioPlayer.mp3_to_safe_ogg(str(self.mp3))

    def test_it_is_converted_once(self):
        self.assertEqual(self.convert(), str(self.ogg))
        self.assertIn("-y", self.ffmpeg.call_args.args[0])
        self.assertEqual(self.convert(), str(self.ogg))
        self.ffmpeg.assert_not_called()

    def test_an_empty_copy_is_made_again(self):
        self.assertIsNone(self.convert(writes=b""))
        self.assertFalse(self.ogg.exists())
        self.ogg.write_bytes(b"")
        self.assertEqual(self.convert(), str(self.ogg))

    def test_without_a_song_or_ffmpeg(self):
        self.assertIsNone(Sdl2AudioPlayer.mp3_to_safe_ogg(str(self.dir / "gone.mp3")))
        self.assertIsNone(self.convert(writes=None, error=FileNotFoundError("ffmpeg")))
        self.assertIsNone(self.convert(writes=None, returncode=1))

    def test_half_a_song_is_not_kept(self):
        """ffmpeg gets 10 seconds. What it wrote by then would be taken for the whole song the next time."""
        for how in ({"error": subprocess.TimeoutExpired("ffmpeg", 10)}, {"returncode": 1}):
            with self.subTest(how):
                self.assertIsNone(self.convert(writes=b"half", **how))
                self.assertEqual(self.convert(writes=b"whole"), str(self.ogg))
                self.assertEqual(self.ogg.read_bytes(), b"whole")
            self.ogg.unlink(missing_ok=True)


class OssAudioPlayerTest(AudioTestCase):
    """Menu sounds on the Miyoo Mini."""

    def setUp(self):
        super().setUp()
        self.libc = mock.Mock()
        self.libc.open.return_value = 33
        self.ioctls = []
        for patcher in (mock.patch.object(audio_player_oss.ctypes, "CDLL", return_value=self.libc),
                        mock.patch.object(audio_player_oss.threading, "Thread"),
                        mock.patch.object(audio_player_oss.fcntl, "ioctl", create=True,
                                          new=lambda fd, request, value: self.ioctls.append((request, int.from_bytes(value, "little")))),
                        mock.patch.object(audio_player_oss.os, "write"), mock.patch.object(audio_player_oss.os, "close")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.player = AudioPlayerOss()

    def test_a_sound_is_sent_in_its_own_format(self):
        for width, code in ((2, AudioPlayerOss.AFMT_S16_LE), (1, AudioPlayerOss.AFMT_U8)):
            self.ioctls.clear()
            self.player._play(self.player._load(self.wav(f"{width}.wav", width=width, rate=11025)))
            self.assertEqual(self.ioctls, [(AudioPlayerOss.SNDCTL_DSP_SETFMT, code), (AudioPlayerOss.SNDCTL_DSP_CHANNELS, 1),
                                           (AudioPlayerOss.SNDCTL_DSP_SPEED, 11025)])
        self.assertEqual(audio_player_oss.os.write.call_args.args, (33, b"\1\0" * 2000))
        self.assertEqual(audio_player_oss.os.close.call_count, 2)

    def test_the_worker_goes_on_after_a_bad_sound(self):
        good = self.wav()
        with mock.patch.object(self.player, "_queue") as sounds, mock.patch.object(self.player, "_play") as play:
            sounds.get.side_effect = ["gone.wav", good, good, KeyboardInterrupt()]
            play.side_effect = [OSError("busy"), None]
            with self.assertLogs("pyui-tests", "WARNING") as logs, self.assertRaises(KeyboardInterrupt):
                self.player._worker()
        self.assertEqual((len(logs.output), play.call_count), (2, 2))

    def test_a_device_that_does_not_open(self):
        self.libc.open.return_value = -1
        with self.assertRaises(OSError):
            self.player._play((1, 1, 2, b""))

    def test_one_sound_waits_and_the_rest_are_dropped(self):
        for name in "abc":
            self.player.audio_play_wav(name)
        self.assertEqual((self.player._queue.get_nowait(), self.player._queue.empty()), ("a", True))

    def test_a_sound_is_read_once(self):
        path = self.wav()
        self.player.load_wav(path)
        os.unlink(path)
        self.assertEqual(self.player._load(path)[0], 22050)

    def test_what_it_cannot_do_is_ignored(self):
        self.assertEqual([self.player.audio_set_volume(3), self.player.audio_loop_wav("x"), self.player.audio_loop_mp3("x"),
                          self.player.audio_stop_loop(), self.player.audio_reopen()], [None] * 5)


class NoAudioPlayerTest(unittest.TestCase):
    def test_it_answers_what_the_others_do(self):
        silent = AudioPlayerNone()
        for name in ("audio_play_wav", "audio_loop_wav", "audio_loop_mp3", "load_wav", "audio_set_volume"):
            self.assertIsNone(getattr(silent, name)("x"))
        self.assertIsNone(silent.audio_stop_loop())
        self.assertIsNone(silent.audio_reopen())

    def test_every_player_has_every_method(self):
        wanted = {name for name in vars(AudioPlayerNone) if not name.startswith("_")}
        for player in (AudioPlayerDelegateSdl2, AudioPlayerOss):
            self.assertEqual({name for name in wanted if not hasattr(player, name)}, set(), player)


if __name__ == "__main__":
    unittest.main()
