"""Drain worker results from Tk's own thread."""
from queue import Empty, SimpleQueue
import tkinter as tk


class UiDispatch:
    def __init__(self, window):
        self.window = window
        self.pending = SimpleQueue()
        self.closed = False
        self.timer = self.window.after(25, self._drain)
        self.window.bind("<Destroy>", self._on_destroy, add="+")

    def post(self, callback, *args):
        if not self.closed:
            self.pending.put((callback, args))

    def _on_destroy(self, event):
        if event.widget is self.window:
            self.closed = True
            if self.timer is not None:
                self.window.after_cancel(self.timer)

    def _drain(self):
        self.timer = None
        # Limit each pass so a busy render log cannot monopolize Tk.
        for _ in range(100):
            if self.closed:
                return
            try:
                callback, args = self.pending.get_nowait()
            except Empty:
                break
            try:
                callback(*args)
            except Exception as exc:
                self.window._root().report_callback_exception(type(exc), exc, exc.__traceback__)
        if not self.closed:
            try:
                self.timer = self.window.after(25, self._drain)
            except tk.TclError:
                self.closed = True
