import socket
import threading
import sys
import queue
import json
from pathlib import Path
from display.display import Display
from menus.language.language import Language
from option_select_ui import OptionSelectUI
from utils.logger import PyUiLogger
from utils.progress_renderer import (
    ProgressReading,
    render_progress,
    render_percentage_bar as _render_percentage_bar_impl,
    bar_colors,
    dim_track,
    normalize_color,
)


class RealtimeMessageNetworkListener:
    def __init__(self, port: int, hosted: bool = False):
        """
        Using an abstract unix socket named after the port. 
        In Linux, prefixing with \0 makes it an 'abstract' socket that 
        doesn't exist on the filesystem and requires no cleanup.

        hosted: PyUI's menu listens for a script it runs (apps/script_app.py), so stopping
        neither closes the display nor exits, and EXIT_APP is ignored.
        """
        self.port = int(port)
        self.hosted = hosted
        self.socket_address = f"\0{self.port}"
        self.server_socket = None
        self.stop_event = threading.Event()
        self.logger = PyUiLogger.get_logger()
        self.threads = []
        self.message_queue = queue.Queue()  # thread-safe message handoff
        self._last_count_percent = {}  # per-screen % throttle for count wire

    def _write_to_file(self, result):
        """Write selection result to selection.txt next to package root (two levels up)."""
        script_dir = Path(__file__).resolve().parent.parent.parent
        result_file = script_dir / "realtime_message_network_listener.txt"
        PyUiLogger.get_logger().info(f"Writing {result} to {result_file}")
        try:
            with result_file.open("w", encoding="utf-8") as f:
                f.write(result)
        except Exception as e:
            PyUiLogger.get_logger().error(f"Error writing result to file: {e}")

    def bind(self):
        """Take the socket: from now on, scripts' messages come to this process."""
        # Setup AF_UNIX socket for local IPC
        self.server_socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server_socket.bind(self.socket_address)
        self.server_socket.listen(5)
        self.logger.info(f"Listening for local connections on abstract addr: {self.port}")
        self._write_to_file("Listening on port " + str(self.port))

    def start(self, until=None):
        """Start the message listener server using Unix Domain Sockets.

        until: also stop once this returns True, checked between messages.
        """
        self.logger.info(f"Starting RealtimeMessageNetworkListener on abstract socket: {self.port}...")

        try:
            if self.server_socket is None:
                self.bind()

            while not self.stop_event.is_set() and not (until and until()):
                self.server_socket.settimeout(0.2)

                # Process any queued messages safely on the main thread
                self._process_queued_messages()

                # Accept new clients
                try:
                    conn, addr = self.server_socket.accept()
                    # addr is usually empty for AF_UNIX, so we label it for logging
                    client_label = "local_process"
                    thread = threading.Thread(
                        target=self._handle_client, args=(conn, client_label), daemon=True
                    )
                    thread.start()
                    self.threads.append(thread)
                except socket.timeout:
                    continue

        except KeyboardInterrupt:
            self.logger.info("Keyboard interrupt received, shutting down...")
        finally:
            self.stop()

    def _handle_client(self, conn, addr):
        """Handle messages from a single client (runs in background thread)."""
        self.logger.info(f"Client connected: {addr}")
        try:
            with conn:
                buf = b""
                while not self.stop_event.is_set():
                    data = conn.recv(1024)
                    if not data:
                        break
                    buf += data
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        raw_message = line.decode("utf-8", errors="ignore").strip()
                        self._enqueue_message(raw_message)

                        if self.stop_event.is_set():
                            break

        except Exception:
            self.logger.error(f"Error handling client {addr}", exc_info=True)
        finally:
            self.logger.info(f"Client {addr} disconnected")

    def _enqueue_message(self, raw_message: str):
        """Push a message into the main-thread queue (raw JSON string)."""
        self.logger.info(f"Received Raw Message: {raw_message}")
        self.message_queue.put(raw_message)

    def _process_queued_messages(self):
        """Main thread: drain and process queued messages."""
        try:
            while True:
                raw_message = self.message_queue.get_nowait()
                self._handle_ui_message(raw_message)
        except queue.Empty:
            pass

    @staticmethod
    def _parse_percentage(raw):
        """Best-effort int percent; never raises (geometry clamps the range)."""
        try:
            return int(float(raw))
        except (ValueError, TypeError):
            return 0

    @staticmethod
    def _render_percentage_bar(percentage):
        """Draw the segmented box bar (thin delegate to the renderer seam)."""
        return _render_percentage_bar_impl(percentage)

    def _handle_ui_message(self, raw_message: str):
        """Handle a JSON-formatted UI command."""
        try:
            data = json.loads(raw_message)
            cmd = str(data.get("cmd", "")).upper()
            args = data.get("args", [])
            if not isinstance(args, list):
                args = [args]

            self.logger.info(f"Parsed cmd={cmd}, args={args}")

        except Exception:
            self.logger.error(f"Invalid JSON received: {raw_message}", exc_info=True)
            Display.display_message(
                Language.shell_message(raw_message),
                render_bottom_bar_icons_and_images=False,
            )
            return

        try:
            if cmd == "EXIT_APP":
                if self.hosted:
                    self.logger.info("Ignoring EXIT_APP: the menu shows this script's messages")
                    return
                self.logger.info("Received EXIT_APP command, shutting down...")
                self.stop_event.set()
                return

            elif cmd == "RENDER_IMAGE":
                if args:
                    image_path = args[0]
                    self.logger.info(f"Rendering image from path: {image_path}")
                    Display.display_image(image_path, render_bottom_bar_icons_and_images=False)
                else:
                    self.logger.error("RENDER_IMAGE missing args")

            elif cmd == "IMAGE_AND_TEXT":
                if args:
                    image_path = args[0]
                    text = Language.shell_message(args[1])
                    self.logger.info(f"Rendering image: {image_path} with text: {text}")
                    Display.clear("", render_bottom_bar_icons_and_images=False)
                    Display.render_image_and_text(
                        image_path=image_path,
                        text=text,
                        height_percent=int(args[2]),
                        image_y_percent=int(args[3]),
                        text_y_percent=int(args[4]),
                    )
                    Display.present()
                else:
                    self.logger.error("IMAGE_AND_TEXT missing args")

            elif cmd == "TEXT_WITH_COUNTS":
                if len(args) < 2:
                    self.logger.error("TEXT_WITH_COUNTS missing args")
                else:
                    bottom_text = (
                        Language.shell_message(args[3])
                        if len(args) > 3 and args[3] else None
                    )
                    loading_screen = args[4] if len(args) > 4 else None
                    reading = ProgressReading(
                        text=Language.shell_message(args[0]),
                        current=args[1],
                        total=args[2] if len(args) > 2 else None,
                        bottom_text=bottom_text,
                        loading_screen=loading_screen,
                        show_percent=False,
                        bottom_lines=(bottom_text,) if bottom_text else None,
                    )
                    # The seam has already converted counts -> percent. Keep
                    # the old "draw only when % changes" behaviour here.
                    key = loading_screen or ""
                    last = self._last_count_percent.get(key)
                    if reading.percent != last or reading.percent == 100:
                        self._last_count_percent[key] = reading.percent
                        render_progress(reading)

            elif cmd == "TEXT_WITH_PERCENTAGE_BAR":
                if args:
                    text = Language.shell_message(args[0])
                    percentage = self._parse_percentage(args[1])
                    self.logger.info(f"Rendering text: {text} w/ percentage bar: {percentage}%")
                    bottom_text = (
                        Language.shell_message(args[2]) if len(args) > 2 else None
                    )
                    reading = ProgressReading(
                        text=text,
                        percent=percentage,
                        bottom_text=bottom_text,
                        loading_screen=args[3] if len(args) > 3 else None,
                    )
                    render_progress(reading)
                else:
                    self.logger.error("TEXT_WITH_PERCENTAGE_BAR missing args")

            elif cmd == "OPTION_LIST":
                if args:
                    file_path = args[0]
                    self.logger.info(f"Option list file: {file_path}")
                    OptionSelectUI.display_option_list("", file_path, False)
                else:
                    self.logger.error("OPTION_LIST missing args")

            elif cmd == "MESSAGE":
                if args:
                    msg = Language.shell_message(" ".join(str(a) for a in args))
                    self.logger.info(f"Displaying message: {msg}")
                    Display.display_message(msg, render_bottom_bar_icons_and_images=False)
                else:
                    self.logger.error("MESSAGE missing args")

            else:
                msg = Language.shell_message(" ".join(str(a) for a in args) if args else cmd)
                self.logger.info(f"Displaying message: {msg}")
                Display.display_message(msg, render_bottom_bar_icons_and_images=False)

        except Exception:
            self.logger.error(f"Error processing command: {cmd} with args: {args}", exc_info=True)

    def stop(self):
        """Gracefully stop the server and all threads."""
        self.stop_event.set()
        if self.server_socket:
            try:
                self.server_socket.close()
            except Exception:
                pass

        self.logger.info("RealtimeMessageNetworkListener shutting down")

        for t in self.threads:
            if t.is_alive():
                t.join(timeout=1)

        if self.hosted:
            return  # the menu carries on with the display
        Display.deinit_display()
        sys.exit(0)
