"""Izaton's control panel: the small window a left click on the tray icon opens.

Drawn with tkinter on one canvas (rounded cards, the orange-pink Z gradient, switches), so it
looks the same on Windows 10 and 11. It runs in its own thread with its own Tk main loop;
other threads only call show()/toggle()/hide()/refresh(), which hand the work to that thread.

The panel knows nothing about the bridge: run_tray() passes a `state()` function returning a
dict and a dict of `actions`. Blocking actions (message boxes) are run off the Tk thread.
"""
import queue
import sys
import threading

IS_WINDOWS = sys.platform == "win32"

# colours (shared with the TV app's style.css)
BG = "#16171e"
CARD = "#1f2129"
CARD_HOVER = "#272a34"
LINE = "#2a2d36"
TEXT = "#eef0f4"
MUTED = "#8d93a1"
ORANGE = "#ff8a1f"
PINK = "#e3277f"
GREEN = "#3ddc84"
AMBER = "#f5b041"
RED = "#ff7a8a"
OFF = "#3a3e4a"

WIDTH = 380  # logical pixels; everything is multiplied by the screen scale

# Segoe MDL2 Assets glyphs (Windows 10 and 11), plain characters elsewhere
if IS_WINDOWS:
    ICON_FONT = "Segoe MDL2 Assets"
    ICONS = {"log": "", "test": "", "key": "", "help": "", "quit": "",
             "close": "", "update": "", "lock": ""}
    FONT = "Segoe UI"
    FONT_BOLD = "Segoe UI Semibold"
    MONO = "Consolas"
else:
    ICON_FONT = "DejaVu Sans"
    ICONS = {"log": "☰", "test": "⚗", "key": "⚿", "help": "?", "quit": "⏻",
             "close": "✕", "update": "⟳", "lock": "⚿"}
    FONT = "Inter"
    FONT_BOLD = "Inter Semi Bold"
    MONO = "DejaVu Sans Mono"


def screen_scale():
    """The main screen's scale (1.0 = 100 %, 1.5 = 150 %). Needs a DPI-aware process on Windows."""
    if IS_WINDOWS:
        try:
            import ctypes
            return max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96.0)
        except Exception:  # noqa: BLE001
            pass
    return 1.0


def work_area():
    """(left, top, right, bottom) of the main screen without the taskbar, or None."""
    if not IS_WINDOWS:
        return None
    try:
        import ctypes
        from ctypes import wintypes
        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):  # SPI_GETWORKAREA
            return rect.left, rect.top, rect.right, rect.bottom
    except Exception:  # noqa: BLE001
        pass
    return None


def cursor_pos():
    if not IS_WINDOWS:
        return None
    try:
        import ctypes
        from ctypes import wintypes
        pt = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y
    except Exception:  # noqa: BLE001
        return None


class ControlPanel:
    def __init__(self, state, actions, logo_path):
        self.state = state
        self.actions = actions
        self.logo_path = logo_path
        self.jobs = queue.Queue()
        self.root = None
        self.visible = False
        self.thread = None
        self.images = {}
        self.flash = None  # (text, until) shown in place of the IP for a moment
        self.hidden_at = 0.0

    # ------------------------------------------------------------- thread-safe calls
    def start(self):
        self.thread = threading.Thread(target=self._run, name="panel", daemon=True)
        self.thread.start()

    def toggle(self):
        self.jobs.put("toggle")

    def show(self):
        self.jobs.put("show")

    def hide(self):
        self.jobs.put("hide")

    def refresh(self):
        self.jobs.put("refresh")

    def stop(self):
        self.jobs.put("stop")

    # ------------------------------------------------------------- Tk thread
    def _run(self):
        import tkinter as tk
        self.tk = tk
        root = self.root = tk.Tk()
        root.withdraw()
        self.scale = screen_scale()
        try:
            root.tk.call("tk", "scaling", self.scale * 96 / 72)
        except tk.TclError:
            pass
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.configure(bg=BG)
        self.canvas = tk.Canvas(root, bg=BG, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        root.bind("<Escape>", lambda e: self._hide())
        root.bind("<FocusOut>", self._focus_out)
        root.after(50, self._poll)
        root.mainloop()

    def _poll(self):
        try:
            while True:
                job = self.jobs.get_nowait()
                if job == "toggle":
                    import time
                    # a click on the tray icon first takes the focus away (hiding the panel):
                    # don't open it again straight away
                    if self.visible:
                        self._hide()
                    elif time.monotonic() - self.hidden_at > 0.3:
                        self._show()
                elif job == "show":
                    self._show()
                elif job == "hide":
                    self._hide()
                elif job == "refresh":
                    if self.visible:
                        self._draw()
                elif job == "stop":
                    self.root.destroy()
                    return
        except queue.Empty:
            pass
        self.root.after(50, self._poll)

    def _tick(self):
        if self.visible:
            self._draw()
            self.root.after(1000, self._tick)

    def _show(self):
        self._draw()
        root = self.root
        root.update_idletasks()
        w, h = self.size
        area = work_area()
        if area:
            left, top, right, bottom = area
            gap = self.px(12)
            x, y = right - w - gap, bottom - h - gap
            cur = cursor_pos()
            if cur and cur[1] < top + (bottom - top) // 2:  # taskbar at the top
                y = top + gap
            if cur and cur[0] < left + (right - left) // 2:  # taskbar on the left
                x = left + gap
        else:
            x = root.winfo_screenwidth() - w - 24
            y = root.winfo_screenheight() - h - 72
        root.geometry(f"{w}x{h}+{x}+{y}")
        root.deiconify()
        root.lift()
        self._round_corners()
        root.focus_force()
        self.visible = True
        self.root.after(1000, self._tick)

    def _hide(self):
        import time
        if self.visible:
            self.hidden_at = time.monotonic()
        self.visible = False
        self.root.withdraw()

    def _focus_out(self, event):
        # closes when another window is clicked; a message box this panel opened also counts
        self.root.after(150, self._maybe_hide)

    def _maybe_hide(self):
        try:
            if self.visible and self.root.focus_get() is None:
                self._hide()
        except KeyError:  # focus is on a dialog this panel doesn't know about
            self._hide()

    def _round_corners(self):
        if not IS_WINDOWS:
            return
        try:  # Windows 11: rounded corners and a shadow for this borderless window
            import ctypes
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            pref = ctypes.c_int(2)  # DWMWCP_ROUND
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------- drawing helpers
    def px(self, v):
        return int(round(v * self.scale))

    def font(self, size, bold=False, family=None):
        return (family or (FONT_BOLD if bold else FONT), -self.px(size))

    def shape(self, w, h, r, fill=None, grad=False, outline=None, dash=False, alpha=255):
        """A smooth rounded rectangle as a Tk image (logical size w x h)."""
        key = (w, h, r, fill, grad, outline, dash, alpha)
        if key in self.images:
            return self.images[key]
        from PIL import Image, ImageDraw, ImageTk
        ss = 4
        W, H, R = self.px(w) * ss, self.px(h) * ss, self.px(r) * ss
        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), R, fill=alpha)
        if grad:
            body = gradient(W, H)
        else:
            body = Image.new("RGBA", (W, H), fill or BG)
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        img.paste(body, (0, 0), mask)
        if outline:
            d = ImageDraw.Draw(img)
            lw = max(ss, self.px(1) * ss)
            if dash:
                dashed_round_rect(d, W, H, R, outline, lw, self.px(5) * ss)
            else:
                d.rounded_rectangle((0, 0, W - 1, H - 1), R, outline=outline, width=lw)
        img = img.resize((self.px(w), self.px(h)), Image.LANCZOS)
        photo = ImageTk.PhotoImage(img)
        self.images[key] = photo
        return photo

    def logo(self, size):
        key = ("logo", size)
        if key not in self.images:
            from PIL import Image, ImageTk
            try:
                img = Image.open(self.logo_path).convert("RGBA").resize((self.px(size), self.px(size)), Image.LANCZOS)
                self.images[key] = ImageTk.PhotoImage(img)
            except OSError:
                self.images[key] = None
        return self.images[key]

    def button(self, tag, action, hover_items=()):
        """Make every canvas item tagged `tag` clickable."""
        c = self.canvas
        c.tag_bind(tag, "<Button-1>", lambda e: self._do(action))
        c.tag_bind(tag, "<Enter>", lambda e: c.configure(cursor="hand2"))
        c.tag_bind(tag, "<Leave>", lambda e: c.configure(cursor=""))
        for item, normal, hover in hover_items:
            c.tag_bind(tag, "<Enter>", lambda e, i=item, h=hover: c.itemconfigure(i, **h), add="+")
            c.tag_bind(tag, "<Leave>", lambda e, i=item, n=normal: c.itemconfigure(i, **n), add="+")

    def _do(self, action):
        name, *args = action if isinstance(action, tuple) else (action,)
        if name == "close":
            self._hide()
            return
        if name == "copy_ip":
            ip = self.state().get("ip", "")
            if ip:
                import time
                self.root.clipboard_clear()
                self.root.clipboard_append(ip.split(",")[0].strip())
                self.flash = ("Copied", time.monotonic() + 1.5)
                self._draw()
            return
        fn = self.actions.get(name)
        if fn is None:
            return
        if name in ("quit", "open_log", "open_probe", "help", "mic_help", "pad_help", "set_token", "add_key", "forget_tvs"):
            self._hide()
        threading.Thread(target=lambda: (fn(*args), self.refresh()), daemon=True).start()
        self.root.after(120, self._draw)

    # ------------------------------------------------------------- the panel
    def _draw(self):
        import time
        s = self.state()
        c = self.canvas
        c.delete("all")
        P = self.px
        x0, inner = 14, WIDTH - 28

        # header: tinted band, logo, name, version, close button
        c.create_image(0, 0, anchor="nw", image=self.shape(WIDTH, 72, 0, grad=True, alpha=70))
        lg = self.logo(40)
        if lg:
            c.create_image(P(18), P(16), anchor="nw", image=lg)
        c.create_text(P(70), P(20), anchor="nw", text="Izaton", fill=TEXT, font=self.font(18, True))
        c.create_text(P(70), P(44), anchor="nw", text=s.get("version", ""), fill=MUTED, font=self.font(12))
        cx = c.create_text(P(WIDTH - 22), P(36), text=ICONS["close"], fill=MUTED, font=self.font(12, family=ICON_FONT),
                           tags=("close",))
        self.button("close", "close", [(cx, {"fill": MUTED}, {"fill": TEXT})])
        y = 84

        # status card
        c.create_image(P(x0), P(y), anchor="nw", image=self.shape(inner, 62, 10, CARD))
        dot = {"ok": GREEN, "warn": RED}.get(s.get("level"), AMBER)
        c.create_oval(P(x0 + 14), P(y + 18), P(x0 + 24), P(y + 28), fill=dot, outline="")
        c.create_text(P(x0 + 36), P(y + 13), anchor="nw", text=s.get("title", ""), fill=TEXT, font=self.font(14, True))
        c.create_text(P(x0 + 36), P(y + 35), anchor="nw", text=s.get("detail", ""), fill=MUTED, font=self.font(11.5),
                      width=P(inner - 48))
        ip = s.get("ip", "") or "unknown"
        if self.flash and time.monotonic() < self.flash[1]:
            ip = self.flash[0]
        chip_w = 14 + len(ip) * 7.2
        chip = c.create_image(P(x0 + inner - 12 - chip_w), P(y + 11), anchor="nw",
                              image=self.shape(chip_w, 24, 6, "#2a2d38"), tags=("ip",))
        c.create_text(P(x0 + inner - 12 - chip_w / 2), P(y + 23), text=ip, fill="#cfd3dc", font=self.font(11.5, family=MONO),
                      tags=("ip",))
        self.button("ip", "copy_ip", [(chip, {"image": self.shape(chip_w, 24, 6, "#2a2d38")},
                                       {"image": self.shape(chip_w, 24, 6, "#363a47")})])
        y += 62 + 14

        # controller
        y = self.section(y, "CONTROLLER")
        if s.get("pad_missing"):
            c.create_text(P(x0 + inner - 4), P(y - 20), anchor="ne", text="Get ViGEmBus", fill=ORANGE,
                          font=self.font(10.5, True), tags=("pad-help",))
            self.button("pad-help", "pad_help")
            c.create_text(P(18), P(y), anchor="nw", text="ViGEmBus driver is not installed: controllers can't work yet",
                          fill=RED, font=self.font(12), width=P(inner - 8))
            y += 22
        c.create_text(P(18), P(y), anchor="nw", text="The PC sees the controller as", fill=MUTED, font=self.font(12))
        y += 22
        y = self.segments(y, "mode", s.get("modes", []), s.get("pad_mode"), "set_pad_mode")
        y = self.switch(y, "step_aside", "Step aside for a controller on this PC",
                        "A controller plugged into this PC wins; the TV waits", s.get("step_aside"))

        # keyboard and mouse
        y = self.section(y + 4, "KEYBOARD AND MOUSE")
        y = self.switch(y, "kbm", "Keyboard and mouse from the TV", "A keyboard and mouse on the TV control this PC", s.get("kbm"))
        c.create_text(P(18), P(y), anchor="nw", text="Mouse speed", fill=MUTED, font=self.font(12))
        y += 22
        y = self.segments(y, "speed", s.get("speeds", []), s.get("mouse_speed"), "set_mouse_speed")

        # microphone
        y = self.section(y + 4, "MICROPHONE")
        if s.get("mic_help"):
            c.create_text(P(x0 + inner - 4), P(y - 20), anchor="ne", text="Get VB-CABLE", fill=ORANGE,
                          font=self.font(10.5, True), tags=("mic-help",))
            self.button("mic-help", "mic_help")
        y = self.switch(y, "mic", "Microphone from the TV", s.get("mic_text") or "", s.get("mic"),
                        desc_fill={True: GREEN, False: RED}.get(s.get("mic_ok")))

        # pairing
        y = self.section(y + 4, "PAIRING")
        c.create_image(P(x0), P(y), anchor="nw", image=self.shape(inner, 40, 9, BG, outline="#3a3e4a", dash=True))
        c.create_text(P(x0 + 12), P(y + 20), anchor="w", text=ICONS["lock"], fill=MUTED, font=self.font(12, family=ICON_FONT))
        c.create_text(P(x0 + 32), P(y + 20), anchor="w",
                      text="On: TVs pair with a code" if s.get("pairing_required") else "Off while in development",
                      fill="#b9bec9", font=self.font(12.5))
        n = s.get("paired", 0)
        if n:
            c.create_text(P(x0 + inner - 12), P(y + 20), anchor="e", text="Forget", fill=RED, font=self.font(12.5, True),
                          tags=("forget",))
            self.button("forget", "forget_tvs")
            pill = f"{n} paired TV" + ("s" if n != 1 else "")
            pw = 16 + len(pill) * 6.4
            c.create_image(P(x0 + inner - 66 - pw), P(y + 10), anchor="nw", image=self.shape(pw, 20, 10, "#2c2f3a"))
            c.create_text(P(x0 + inner - 66 - pw / 2), P(y + 20), text=pill, fill="#c8ccd6", font=self.font(11))
        y += 40 + 8

        # general
        y = self.section(y, "GENERAL")
        y = self.switch(y, "autostart", "Start with Windows", None, s.get("autostart"))
        # update card: what the last check found, and its buttons (no dialogs)
        sub = s.get("update_sub", "")
        ch = 58 if sub else 44
        c.create_image(P(x0), P(y + 2), anchor="nw", image=self.shape(inner, ch, 10, CARD))
        c.create_text(P(x0 + 14), P(y + 2 + ch / 2), anchor="w", text=ICONS["update"], fill=MUTED,
                      font=self.font(13, family=ICON_FONT))
        bx = x0 + inner - 10
        for i, (label, act, primary) in enumerate(reversed(s.get("update_buttons") or [])):
            bw = 22 + len(label) * 7.2
            bx -= bw
            tag = f"upd-{i}"
            by = y + 2 + ch / 2 - 13
            if primary:
                c.create_image(P(bx), P(by), anchor="nw", image=self.shape(bw, 26, 7, grad=True), tags=(tag,))
                self.button(tag, act)
            else:
                img = c.create_image(P(bx), P(by), anchor="nw", image=self.shape(bw, 26, 7, "#2c2f3a"), tags=(tag,))
                self.button(tag, act, [(img, {"image": self.shape(bw, 26, 7, "#2c2f3a")},
                                        {"image": self.shape(bw, 26, 7, "#3a3e4a")})])
            c.create_text(P(bx + bw / 2), P(by + 13), text=label, fill="#ffffff", font=self.font(12.5, True), tags=(tag,))
            bx -= 6
        text_w = bx - (x0 + 36) - 4
        if sub:
            c.create_text(P(x0 + 36), P(y + 12), anchor="nw", text=s.get("update_text", ""), fill=TEXT,
                          font=self.font(13), width=P(text_w))
            c.create_text(P(x0 + 36), P(y + 33), anchor="nw", text=sub, fill=MUTED, font=self.font(11),
                          width=P(text_w))
        else:
            c.create_text(P(x0 + 36), P(y + 24), anchor="w", text=s.get("update_text", ""), fill=TEXT,
                          font=self.font(13), width=P(text_w))
        y += 2 + ch + 12

        # footer
        c.create_line(0, P(y), P(WIDTH), P(y), fill=LINE)
        items = [("log", "Log", "open_log"), ("test", "TV tests", "open_probe"), ("key", "Update key", "set_token"),
                 ("help", "Help", "help"), ("quit", "Quit", "quit")]
        fw = WIDTH / len(items)
        for i, (icon, text, act) in enumerate(items):
            fx = i * fw
            tag = f"foot-{act}"
            col = RED if act == "quit" else "#b9bec9"
            bg = c.create_rectangle(P(fx), P(y + 1), P(fx + fw), P(y + 58), fill=BG, outline="", tags=(tag,))
            c.create_text(P(fx + fw / 2), P(y + 20), text=ICONS[icon], fill=col, font=self.font(15, family=ICON_FONT), tags=(tag,))
            c.create_text(P(fx + fw / 2), P(y + 42), text=text, fill=col, font=self.font(11.5), tags=(tag,))
            if i:
                c.create_line(P(fx), P(y + 1), P(fx), P(y + 58), fill=LINE)
            self.button(tag, act, [(bg, {"fill": BG}, {"fill": CARD})])
        y += 58

        self.size = (P(WIDTH), P(y))
        c.configure(width=P(WIDTH), height=P(y))
        if self.visible:
            g = self.root.geometry()  # keep the bottom edge in place if the height changed
            try:
                wh, x, yy = g.split("+")[0], int(g.split("+")[1]), int(g.split("+")[2])
                old_h = int(wh.split("x")[1])
                if old_h != P(y):
                    self.root.geometry(f"{P(WIDTH)}x{P(y)}+{x}+{yy + old_h - P(y)}")
            except (IndexError, ValueError):
                pass

    def section(self, y, title):
        self.canvas.create_text(self.px(18), self.px(y), anchor="nw", text=title, fill=MUTED, font=self.font(10.5, True))
        return y + 20

    def segments(self, y, name, items, current, action):
        """A row of choices, the current one in the gradient; a click runs (action, key)."""
        c, P = self.canvas, self.px
        x0, inner = 14, WIDTH - 28
        c.create_image(P(x0), P(y), anchor="nw", image=self.shape(inner, 36, 9, CARD))
        seg_w = (inner - 6) / max(1, len(items))
        for i, (key, label) in enumerate(items):
            sx = x0 + 3 + i * seg_w
            tag = f"{name}-{i}"
            if key == current:
                c.create_image(P(sx), P(y + 3), anchor="nw", image=self.shape(seg_w, 30, 7, grad=True), tags=(tag,))
                c.create_text(P(sx + seg_w / 2), P(y + 18), text=label, fill="#ffffff", font=self.font(13, True), tags=(tag,))
            else:
                bgi = c.create_image(P(sx), P(y + 3), anchor="nw", image=self.shape(seg_w, 30, 7, CARD), tags=(tag,))
                c.create_text(P(sx + seg_w / 2), P(y + 18), text=label, fill="#b9bec9", font=self.font(13), tags=(tag,))
                self.button(tag, (action, key), [(bgi, {"image": self.shape(seg_w, 30, 7, CARD)},
                                                  {"image": self.shape(seg_w, 30, 7, CARD_HOVER)})])
        return y + 36 + 6

    def switch(self, y, key, title, desc, on, desc_fill=None):
        c, P = self.canvas, self.px
        h = 44 if desc else 34
        tag = f"sw-{key}"
        bg = c.create_rectangle(P(6), P(y), P(WIDTH - 6), P(y + h), fill=BG, outline="", tags=(tag,))
        c.create_text(P(18), P(y + (6 if desc else 17)), anchor="nw" if desc else "w", text=title, fill=TEXT,
                      font=self.font(13.5), tags=(tag,))
        if desc:
            c.create_text(P(18), P(y + 26), anchor="nw", text=desc, fill=desc_fill or MUTED, font=self.font(11), tags=(tag,),
                          width=P(WIDTH - 18 - 40 - 30))
        sx, sy = WIDTH - 18 - 40, y + h / 2 - 11
        c.create_image(P(sx), P(sy), anchor="nw", image=self.shape(40, 22, 11, OFF if not on else None, grad=bool(on)),
                       tags=(tag,))
        kx = sx + (21 if on else 3)
        c.create_oval(P(kx), P(sy + 3), P(kx + 16), P(sy + 19), fill="#ffffff" if on else "#aab0bd", outline="", tags=(tag,))
        self.button(tag, key, [(bg, {"fill": BG}, {"fill": "#1b1c23"})])
        return y + h + 2


def gradient(w, h):
    """The Izaton orange -> pink diagonal gradient."""
    from PIL import Image
    a, b = (0xff, 0x8a, 0x1f), (0xe3, 0x27, 0x7f)
    small = Image.new("RGBA", (64, 64))
    px = small.load()
    for yy in range(64):
        for xx in range(64):
            t = (xx + yy) / 126
            px[xx, yy] = tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3)) + (255,)
    return small.resize((max(1, w), max(1, h)), Image.BILINEAR)


def dashed_round_rect(d, W, H, R, colour, lw, step):
    """A dashed outline: straight dashed sides and solid rounded corners."""
    for x in range(R, W - R, step * 2):
        d.line((x, lw // 2, min(x + step, W - R), lw // 2), fill=colour, width=lw)
        d.line((x, H - 1 - lw // 2, min(x + step, W - R), H - 1 - lw // 2), fill=colour, width=lw)
    for y in range(R, H - R, step * 2):
        d.line((lw // 2, y, lw // 2, min(y + step, H - R)), fill=colour, width=lw)
        d.line((W - 1 - lw // 2, y, W - 1 - lw // 2, min(y + step, H - R)), fill=colour, width=lw)
    for box, start in (((0, 0, 2 * R, 2 * R), 180), ((W - 1 - 2 * R, 0, W - 1, 2 * R), 270),
                       ((W - 1 - 2 * R, H - 1 - 2 * R, W - 1, H - 1), 0), ((0, H - 1 - 2 * R, 2 * R, H - 1), 90)):
        d.arc(box, start, start + 90, fill=colour, width=lw)
