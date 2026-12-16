"""Shared desktop styles. No third-party theme or browser settings."""
import sys
from tkinter import ttk

FONT = "Malgun Gothic" if sys.platform == "win32" else "Noto Sans CJK KR"
BODY = (FONT, 10)
BOLD = (FONT, 10, "bold")
BG = "#101824"
CARD = "#1b2738"
FIELD = "#101b2a"
EDGE = "#465b73"
TEXT = "#f1f6fc"
SUB = "#bdcde0"
MINT = "#66e4cf"
INK = "#08282c"
PICK = "#174740"
BLUE = "#99ceff"
AMBER = "#ffd18b"
PINK = "#ffacb4"
FADED = "#a1b3c8"
DISABLED = "#223043"
SELECT = "#285886"


def install_theme(root):
    root.configure(background=BG)
    root.option_add("*Font", BODY)
    for key, value in (("background", FIELD), ("foreground", TEXT), ("font", BODY),
                       ("selectBackground", SELECT), ("selectForeground", TEXT),
                       ("borderWidth", 0), ("highlightThickness", 0)):
        root.option_add("*TCombobox*Listbox." + key, value)
    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", font=BODY, background=CARD, foreground=TEXT, bordercolor=EDGE,
                lightcolor=CARD, darkcolor=CARD, troughcolor=FIELD, focuscolor=MINT,
                selectbackground=SELECT, selectforeground=TEXT)
    s.map(".", background=[("disabled", CARD), ("active", CARD)],
          foreground=[("disabled", FADED)], selectbackground=[("!focus", SELECT)],
          selectforeground=[("!focus", TEXT)])
    s.configure("Base.TFrame", background=BG)
    s.configure("Inset.TFrame", background=FIELD)
    s.configure("TSeparator", background=EDGE)
    s.configure("Title.TLabel", background=BG, font=(FONT, 17, "bold"))
    s.configure("Version.TLabel", background=PICK, foreground=MINT, padding=(8, 3), font=BOLD)
    s.configure("Heading.TLabel", font=(FONT, 12, "bold"))
    s.configure("Dialog.TLabel", font=(FONT, 15, "bold"))
    s.configure("Sub.TLabel", foreground=SUB)
    s.configure("Accent.TLabel", foreground=MINT, font=BOLD)
    s.configure("Hint.TLabel", foreground=BLUE)
    s.configure("Warning.TLabel", foreground=AMBER, font=BOLD)
    s.configure("Note.TLabel", background=FIELD, foreground=TEXT, padding=(14, 12))
    for name, bg, fg, hover, pressed in (
        ("TButton", "#2b3c53", TEXT, "#3b526d", "#233349"),
        ("Primary.TButton", MINT, INK, "#88f3df", "#48cbb7"),
        ("Stop.TButton", "#542e3c", PINK, "#703848", "#472637"),
        ("Action.TButton", "#214269", "#d3eaff", "#2f5682", "#203b5b"),
        ("Save.TButton", AMBER, "#36240a", "#ffdda9", "#edb863"),
    ):
        s.configure(name, background=bg, foreground=fg, padding=(11, 6), relief="flat",
                    borderwidth=1, bordercolor=bg, lightcolor=bg, darkcolor=bg,
                    focuscolor=fg, font=BODY if name=="TButton" else BOLD, width=0)
        colors=[("disabled", DISABLED), ("pressed", pressed), ("active", hover)]
        s.map(name, background=colors, lightcolor=colors, darkcolor=colors,
              bordercolor=[("disabled", DISABLED), ("focus", BLUE), *colors[1:]],
              foreground=[("disabled", FADED)])
    for kind in ("TEntry", "TCombobox"):
        s.configure(kind, padding=(9, 6), fieldbackground=FIELD, foreground=TEXT,
                    insertcolor=TEXT, background=FIELD, bordercolor=EDGE, darkcolor=FIELD,
                    lightcolor=FIELD, arrowcolor=SUB, arrowsize=15)
        fill=[("disabled", DISABLED), ("readonly", FIELD), ("!disabled", FIELD)]
        s.map(kind, background=fill, fieldbackground=fill, lightcolor=fill, darkcolor=fill,
              foreground=[("disabled", FADED), ("readonly", TEXT)],
              arrowcolor=[("disabled", FADED), ("active", MINT)],
              bordercolor=[("disabled", DISABLED), ("focus", MINT), ("active", BLUE)])
    for kind, tiled in (("TCheckbutton", False), ("Site.TCheckbutton", True),
                        ("Site.TRadiobutton", True)):
        s.configure(kind, background=FIELD if tiled else CARD, font=BOLD if tiled else BODY,
                    foreground=TEXT, padding=(12, 7) if tiled else (0, 2),
                    indicatormargin=(1, 0, 8, 0), indicatorbackground=FIELD,
                    indicatorforeground=INK, bordercolor=SUB, lightcolor=EDGE, darkcolor=EDGE)
        s.map(kind, background=([("selected", PICK), ("active", "#304259"), ("!selected", FIELD)]
                                if tiled else [("selected", CARD), ("!selected", CARD)]),
              foreground=[("selected", MINT), ("disabled", FADED), ("active", BLUE)],
              indicatorbackground=[("selected", MINT), ("active", SELECT), ("!selected", FIELD)],
              indicatorforeground=[("selected", INK), ("!selected", SUB)])
    s.configure("Vertical.TScrollbar", background=EDGE, bordercolor=FIELD,
                troughcolor=FIELD, lightcolor=EDGE, darkcolor=EDGE, arrowcolor=TEXT, arrowsize=12)
    s.map("Vertical.TScrollbar", background=[("active", "#55728e")])
    s.configure("Horizontal.TProgressbar", background=MINT, lightcolor=MINT,
                darkcolor=MINT, bordercolor=FIELD, troughcolor=FIELD)


def size_main(root):
    """Use requested control sizes. Allow the log to give up space on short displays."""
    root.update_idletasks()
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    available_w, available_h = max(320, sw-32), max(300, sh-96)
    w = min(available_w, max(1080, root.winfo_reqwidth()+28))
    h = min(available_h, max(720, root.winfo_reqheight()+28))
    root.minsize(min(w, max(940, root.winfo_reqwidth())), min(h, 610))
    root.geometry(f"{w}x{h}+{max(0,(sw-w)//2)}+{max(0,(sh-h-44)//2)}")
