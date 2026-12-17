"""
Start-up checker for the Impedance Test Panel.

Checks that everything the app needs is on this PC. If it is, the app starts straight away.
If something is missing, a window lists it with an "Install all missing" button
(pip packages, 32-bit Python helper, arduino-cli + AVR core) and download links for the parts
that need an installer (ADI AD5933 evaluation software / USB driver).

Uses only the standard library (tkinter), so it runs before PySide6 is installed.
  python start.py            check, then start the app
  python start.py --check    always show the checker window
"""

import json
import os
import queue
import subprocess
import sys
import threading
import webbrowser

import deps

APP = os.path.join(deps.APP_DIR, "mux_app.py")
PREFS = os.path.join(deps.APP_DIR, "startup.json")


def load_prefs():
    try:
        with open(PREFS, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_prefs(d):
    try:
        with open(PREFS, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=1)
    except OSError:
        pass


def launch_app():
    exe = sys.executable
    w = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.isfile(w):
        exe = w
    flags = (0x00000008 | 0x00000200) if os.name == "nt" else 0       # DETACHED_PROCESS | NEW_PROCESS_GROUP
    subprocess.Popen([exe, APP], cwd=deps.APP_DIR, creationflags=flags, close_fds=True)


def needs_window(results, prefs):
    if any(r["required"] and not r["ok"] for r in results):
        return True
    return any(not r["ok"] for r in results) and not prefs.get("ignore_optional")


# ----------------------------------------------------------------------------- console fallback
def console_mode():
    """No tkinter: print the list, install pip packages, then start if possible."""
    res = deps.check_all()
    for r in res:
        print(("OK   " if r["ok"] else "MISS ") + r["title"] + " - " + r["detail"])
    for r in res:
        if not r["ok"] and r["fix"][0] in ("pip", "py32"):
            for desc, argv in deps.fix_commands(r):
                print(">", desc)
                subprocess.call(deps.resolve(argv))
    res = deps.check_all()
    missing = [r for r in res if r["required"] and not r["ok"]]
    for r in missing:
        if r["fix"][0] == "url":
            print(f"\n{r['title']}: {r['fix'][2]}\n  {r['fix'][1]}")
    if not missing:
        launch_app()
    else:
        input("\nPress Enter to close.")


# ----------------------------------------------------------------------------- window
def gui_mode(force):
    import tkinter as tk
    from tkinter import ttk

    prefs = load_prefs()
    root = tk.Tk()
    root.title("Impedance Test Panel — setup check")
    root.configure(bg="#eef0f4")
    root.minsize(760, 420)
    try:
        root.tk.call("tk", "scaling", root.winfo_fpixels("1i") / 72.0)
    except tk.TclError:
        pass
    F = ("Segoe UI", 10)
    FB = ("Segoe UI Semibold", 10)
    BG, CARD, MUTED = "#eef0f4", "#ffffff", "#6e6e73"
    GREEN, RED, ORANGE, BLUE = "#1f9d4c", "#d70015", "#c26a00", "#0071e3"

    style = ttk.Style(root)
    try:
        style.theme_use("vista")
    except tk.TclError:
        pass

    head = tk.Frame(root, bg=BG)
    head.pack(fill="x", padx=20, pady=(16, 6))
    tk.Label(head, text="Setup check", font=("Segoe UI Semibold", 17), bg=BG).pack(anchor="w")
    status = tk.Label(head, text="Checking the software on this PC…", font=F, bg=BG, fg=MUTED)
    status.pack(anchor="w")

    card = tk.Frame(root, bg=CARD, highlightbackground="#d9dce3", highlightthickness=1)
    card.pack(fill="x", padx=20, pady=6)

    logbox = tk.Text(root, height=8, font=("Consolas", 9), bg="#1c1c1e", fg="#e5e5ea", relief="flat",
                     insertbackground="#e5e5ea", padx=8, pady=6)

    bar = tk.Frame(root, bg=BG)
    bar.pack(fill="x", side="bottom", padx=20, pady=14)
    ign = tk.BooleanVar(value=bool(prefs.get("ignore_optional")))
    ign_cb = tk.Checkbutton(bar, text="Don't show this window for missing optional items", variable=ign,
                            bg=BG, font=F, activebackground=BG,
                            command=lambda: save_prefs({**load_prefs(), "ignore_optional": ign.get()}))
    ign_cb.pack(side="left")
    quit_btn = ttk.Button(bar, text="Quit", command=root.destroy)
    quit_btn.pack(side="right", padx=(6, 0))
    start_btn = ttk.Button(bar, text="Start app", command=lambda: (launch_app(), root.destroy()))
    start_btn.pack(side="right", padx=(6, 0))
    recheck_btn = ttk.Button(bar, text="Check again", command=lambda: begin_check())
    recheck_btn.pack(side="right", padx=(6, 0))
    install_btn = ttk.Button(bar, text="Install all missing", command=lambda: begin_install())
    install_btn.pack(side="right", padx=(6, 0))

    state = {"results": [], "busy": False}
    q = queue.Queue()

    def log(text):
        if not logbox.winfo_ismapped():
            logbox.pack(fill="both", expand=True, padx=20, pady=(4, 0))
        logbox.insert("end", text)
        logbox.see("end")

    def draw(results):
        for wdg in card.winfo_children():
            wdg.destroy()
        card.columnconfigure(2, weight=1)
        for i, r in enumerate(results):
            if r["ok"]:
                icon, col, tag = "✔", GREEN, ""
            elif r["required"]:
                icon, col, tag = "✖", RED, "missing"
            else:
                icon, col, tag = "!", ORANGE, "optional · missing"
            pad = (10 if i == 0 else 4, 10 if i == len(results) - 1 else 4)
            tk.Label(card, text=icon, fg=col, bg=CARD, font=("Segoe UI Semibold", 13), width=2) \
                .grid(row=i, column=0, sticky="n", padx=(12, 4), pady=pad)
            tk.Label(card, text=r["title"], bg=CARD, font=FB, anchor="w") \
                .grid(row=i, column=1, sticky="nw", pady=pad)
            info = r["detail"] if r["ok"] else f"{r['detail']}  ·  needed for: {r['use']}"
            if not r["ok"] and r["fix"][0] == "url":
                info += "\n" + r["fix"][2]
            elif not r["ok"] and not deps.fix_commands(r):
                info += "\nCannot be installed automatically here (winget missing)."
            tk.Label(card, text=(f"[{tag}]  " if tag else "") + info, bg=CARD, fg=MUTED if r["ok"] else col,
                     font=F, anchor="w", justify="left", wraplength=480) \
                .grid(row=i, column=2, sticky="nw", padx=12, pady=pad)
            if not r["ok"] and r["fix"][0] == "url":
                ttk.Button(card, text="Open download page", command=lambda u=r["fix"][1]: webbrowser.open(u)) \
                    .grid(row=i, column=3, sticky="ne", padx=12, pady=pad)

    def update_buttons():
        res = state["results"]
        busy = state["busy"]
        req_ok = res and all(r["ok"] for r in res if r["required"])
        fixable = [r for r in res if not r["ok"] and deps.fix_commands(r)]
        install_btn.configure(state="disabled" if busy or not fixable else "normal")
        recheck_btn.configure(state="disabled" if busy else "normal")
        start_btn.configure(state="normal" if req_ok and not busy else "disabled",
                            text="Start app" if res and all(r["ok"] for r in res) else "Start anyway")
        if busy:
            return
        missing_req = [r for r in res if r["required"] and not r["ok"]]
        missing_opt = [r for r in res if not r["required"] and not r["ok"]]
        if missing_req:
            status.configure(fg=RED, text=f"{len(missing_req)} required item(s) missing. "
                                          + ("Press 'Install all missing'." if fixable else
                                             "Install them with the download links, then press 'Check again'."))
        elif missing_opt:
            status.configure(fg=ORANGE, text="Everything required is installed. Optional: "
                                             + ", ".join(r["title"] for r in missing_opt) + ".")
        else:
            status.configure(fg=GREEN, text="Everything is installed.")

    def begin_check(auto_start=False):
        state["busy"] = True
        status.configure(text="Checking the software on this PC…", fg=MUTED)
        update_buttons()
        threading.Thread(target=lambda: q.put(("checked", deps.check_all(), auto_start)), daemon=True).start()

    def begin_install():
        todo = [r for r in state["results"] if not r["ok"] and deps.fix_commands(r)]
        order = {"pyside": 0, "serial": 1, "numpy": 2, "py32": 3, "cli": 4, "core": 5}
        todo.sort(key=lambda r: order.get(r["key"], 9))
        if not todo:
            return
        state["busy"] = True
        update_buttons()
        status.configure(text="Installing… this can take a few minutes.", fg=BLUE)

        def work():
            for r in todo:
                if r["key"] == "core" and not deps.find_arduino_cli():
                    q.put(("log", "\n=== skip AVR core: arduino-cli is not available ===\n"))
                    continue
                for desc, argv in deps.fix_commands(r):
                    argv = deps.resolve(argv)
                    q.put(("log", f"\n=== {desc} ===\n"))
                    if not argv:
                        q.put(("log", "tool not found, skipped\n"))
                        continue
                    try:
                        p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                             errors="replace", creationflags=deps.NO_WINDOW, cwd=deps.APP_DIR)
                        for line in p.stdout:
                            q.put(("log", line))
                        rc = p.wait()
                    except OSError as ex:
                        q.put(("log", f"{ex}\n"))
                        rc = -1
                    q.put(("log", "done\n" if rc == 0 else f"failed (exit code {rc})\n"))
            q.put(("installed",))
        threading.Thread(target=work, daemon=True).start()

    def poll():
        try:
            while True:
                m = q.get_nowait()
                if m[0] == "log":
                    log(m[1])
                elif m[0] == "checked":
                    state["busy"] = False
                    state["results"] = m[1]
                    draw(m[1])
                    update_buttons()
                    if m[2] and not needs_window(m[1], load_prefs()):
                        status.configure(text="Everything is installed — starting the app…", fg=GREEN)
                        root.after(800, lambda: (launch_app(), root.destroy()))
                elif m[0] == "installed":
                    log("\n=== finished — checking again ===\n")
                    begin_check(auto_start=True)
        except queue.Empty:
            pass
        root.after(100, poll)

    draw([])
    root.after(100, poll)
    begin_check()
    root.mainloop()


def main():
    force = "--check" in sys.argv
    if not force:
        res = deps.check_all()
        if not needs_window(res, load_prefs()):
            launch_app()
            return
    try:
        import tkinter  # noqa: F401
    except ImportError:
        console_mode()
        return
    gui_mode(force)


if __name__ == "__main__":
    main()
