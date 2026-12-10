"""Small Tk building blocks shared by the pages. Only drawing lives here: what a widget shows
comes from the UI-free modules (item_goal.goal_view, customize_model ...), so a later WebView
front end can draw the same data with HTML instead.
"""
import tkinter as tk


def scroll_area(parent, bg, max_height=None):
    """A frame that scrolls (wheel and bar) inside parent; the bar shows only when needed.
    max_height: the area grows with its contents up to this many pixels, then scrolls (None:
    it fills what parent gives it; inner.set_max(px) changes it later)."""
    holder = tk.Frame(parent, bg=bg) if max_height else parent
    cap = {"max": max_height}
    canvas = tk.Canvas(holder, bg=bg, highlightthickness=0, bd=0)
    bar = tk.Scrollbar(holder, command=canvas.yview)
    inner = tk.Frame(canvas, bg=bg)
    item = canvas.create_window(0, 0, window=inner, anchor="nw")
    canvas.configure(yscrollcommand=bar.set)

    def fit(_e=None):
        max_height = cap["max"]
        if max_height:
            canvas.configure(height=max(1, min(inner.winfo_reqheight(), max_height)))
        canvas.configure(scrollregion=canvas.bbox("all"))
        limit = max_height if max_height else canvas.winfo_height()
        need = inner.winfo_reqheight() > limit + 2
        if need and not bar.winfo_manager():
            bar.pack(side="right", fill="y", before=canvas)
        elif not need and bar.winfo_manager():
            bar.pack_forget()
            canvas.yview_moveto(0)
    inner.bind("<Configure>", fit)
    canvas.bind("<Configure>", lambda e: (canvas.itemconfigure(item, width=e.width), fit()))
    wheel = lambda e: canvas.yview_scroll(-e.delta // 120, "units") if bar.winfo_manager() else None
    canvas.bind("<Enter>", lambda _e: canvas.bind_all("<MouseWheel>", wheel))
    canvas.bind("<Leave>", lambda _e: canvas.unbind_all("<MouseWheel>"))
    canvas.pack(side="left", fill="both", expand=True)
    inner.canvas, inner.holder = canvas, holder

    def show(widget):
        """Scroll so `widget` (a row inside) is in view."""
        inner.update_idletasks()
        total = max(1, inner.winfo_reqheight())
        y, h = widget.winfo_y(), widget.winfo_height()
        top, bottom = (f * total for f in canvas.yview())
        if y < top:
            canvas.yview_moveto(y / total)
        elif y + h > bottom:
            canvas.yview_moveto((y + h - (bottom - top)) / total)
    inner.show = show

    def set_max(px):
        cap["max"] = px
        fit()
    inner.set_max = set_max
    return inner
