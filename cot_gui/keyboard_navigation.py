"""Keyboard activation and visible focus for CustomTkinter controls."""
import tkinter as tk



def scroll_into_view(widget):
    """Reveal a focused widget in an enclosing vertical CTk scroll canvas."""
    child = widget.master
    while child is not None:
        if isinstance(child, tk.Canvas):
            bounds = child.bbox("all")
            if bounds is not None and bounds[3] > child.winfo_height():
                visible_top = child.canvasy(0)
                top = visible_top + widget.winfo_rooty() - child.winfo_rooty()
                bottom = top + widget.winfo_height()
                if top < visible_top:
                    child.yview_moveto(max(0, top - 4) / bounds[3])
                elif bottom > visible_top + child.winfo_height():
                    child.yview_moveto((bottom - child.winfo_height() + 4) / bounds[3])
        child = getattr(child, "master", None)


def install_keyboard_navigation(window):
    """Apply keyboard behavior to controls as each window and dialog maps."""
    actions = {
        "CTkButton": "invoke",
        "CTkCheckBox": "toggle",
        "CTkRadioButton": "invoke",
        "CTkSwitch": "toggle",
        "CTkOptionMenu": "_clicked",
    }

    def make_focusable(event):
        widget = event.widget
        method = actions.get(type(widget).__name__)
        if method is None or getattr(widget, "_toolkit_keyboard", False):
            return
        if not isinstance(widget, tk.Frame):
            return
        widget._toolkit_keyboard = True

        def can_focus(_path):
            return widget.cget("state") != "disabled"

        def activate(_event):
            if can_focus(None):
                getattr(widget, method)()
            return "break"

        def focus_received(_event):
            widget.tk.call(widget._w, "configure", "-highlightcolor", "#1D70BF",
                           "-highlightthickness", 2)
            scroll_into_view(widget)

        def focus_lost(_event):
            widget.tk.call(widget._w, "configure", "-highlightthickness", 0)

        widget.tk.call(widget._w, "configure", "-takefocus", widget.register(can_focus))
        tk.Misc.bind(widget, "<FocusIn>", focus_received, add="+")
        tk.Misc.bind(widget, "<FocusOut>", focus_lost, add="+")
        tk.Misc.bind(widget, "<space>", activate, add="+")
        tk.Misc.bind(widget, "<Return>", activate, add="+")

    window.bind_all("<Map>", make_focusable, add="+")
