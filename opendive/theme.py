"""Shared look: palette + font selection for the Tk surfaces (dock, classic app).

The Tk build on some hosts lacks Xft and only offers X bitmap fonts — so
pick the best *real* outline family available, preferring modern UI sans
faces, and fall back gracefully. (The default `opendive app` uses the web
UI, which doesn't depend on Tk fonts at all.)
"""
from __future__ import annotations

PREFERRED_FAMILIES = (
    "Inter", "SF Pro Text", "SF Pro Display", "Segoe UI", "Helvetica Neue",
    "Roboto", "Noto Sans", "DejaVu Sans", "texgyreadventor", "Arial",
    "Liberation Sans", "Helvetica",
)

# dark palette shared with the web UI (indigo / lavender brand)
BG = "#0a0817"
BAR_BG = "#100d20"
BAR_BG2 = "#17132e"
BAR_LINE = "#241e44"
BAR_LINE2 = "#352c60"
FG = "#f0edfb"
FG_DIM = "#8e86b3"
MUTED = "#6b6390"
CYAN = "#c4a4ff"          # brand accent (lavender) — name kept for callers
BLUE = "#8b6bff"
GREEN = "#5ee3a1"
AMBER = "#ffc56b"
RED = "#ff7a8a"
GREY = "#5b5678"


def pick_family(root=None) -> str:
    try:
        import tkinter.font as tkfont

        fams = set(tkfont.families(root))
        lowered = {f.lower(): f for f in fams}
        for want in PREFERRED_FAMILIES:
            if want.lower() in lowered:
                return lowered[want.lower()]
        # anything sane that isn't a bitmap pseudo-family
        for f in sorted(fams):
            if f.lower() not in ("fixed", "clean", "nil", "newspaper", "gothic", "mincho"):
                return f
    except Exception:
        pass
    return "TkDefaultFont"


_TK_DEFAULT = None


def font(root, size: int = 11, bold: bool = False):
    """(family, size, weight) tuple for a Tk widget."""
    global _TK_DEFAULT
    if _TK_DEFAULT is None:
        _TK_DEFAULT = pick_family(root)
    return (_TK_DEFAULT, size, "bold" if bold else "normal")


def apply_dark_ttk(root):
    """Dark 'clam' theme for ttk widgets — the classic --tk window."""
    from tkinter import ttk

    st = ttk.Style(root)
    try:
        st.theme_use("clam")
    except Exception:
        pass
    root.configure(bg=BG)
    st.configure(".", background=BG, foreground=FG, troughcolor=BAR_BG,
                 bordercolor=BAR_LINE, lightcolor=BAR_LINE, darkcolor=BAR_LINE,
                 focuscolor=BAR_LINE2)
    st.configure("TFrame", background=BG)
    st.configure("TLabel", background=BG, foreground=FG_DIM, font=font(root, 11))
    st.configure("TButton", background="#191433", foreground=FG, bordercolor=BAR_LINE2,
                 focuscolor=BAR_LINE2, padding=(10, 6), font=font(root, 11))
    st.map("TButton", background=[("active", "#241c46"), ("disabled", "#120e24")],
           foreground=[("disabled", MUTED)])
    st.configure("TEntry", fieldbackground=BAR_BG2, foreground=FG, insertcolor=FG,
                 bordercolor=BAR_LINE2, font=font(root, 12))
    st.configure("TCombobox", fieldbackground=BAR_BG2, background="#191433", foreground=FG,
                 arrowcolor=FG_DIM, bordercolor=BAR_LINE2, selectbackground=BAR_BG2,
                 selectforeground=FG)
    st.map("TCombobox", fieldbackground=[("readonly", BAR_BG2)], foreground=[("readonly", FG)])
    st.configure("TScrollbar", background="#141a26", troughcolor=BG, bordercolor=BG,
                 arrowcolor=FG_DIM)
    # readonly combobox dropdown list colours (Tk option database)
    try:
        root.option_add("*TCombobox*Listbox.background", BAR_BG2)
        root.option_add("*TCombobox*Listbox.foreground", FG)
        root.option_add("*TCombobox*Listbox.selectBackground", "#243149")
        root.option_add("*TCombobox*Listbox.selectForeground", FG)
    except Exception:
        pass
    return st
