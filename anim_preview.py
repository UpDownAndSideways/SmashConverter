"""
AnimPreview — GUI for creating test .blend files with selected animations.
Pick a model folder, FBX folder, choose animations from a checklist,
and generate a Blender file with all selected animations as NLA tracks.
"""

import os
import sys
import json
import queue
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
from datetime import datetime

try:
    import customtkinter as ctk
except ImportError:
    print("customtkinter is required. Install it with:  pip install customtkinter")
    sys.exit(1)

# ─── Constants ────────────────────────────────────────────────────────────────

APP_NAME = "AnimPreview"
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(SCRIPT_DIR, "anim_preview_config.json")
BLEND_SCRIPT = os.path.join(SCRIPT_DIR, "create_test_blend.py")

BLENDER_SEARCH_PATHS = [
    r"C:\Program Files\Blender Foundation",
    r"C:\Program Files (x86)\Blender Foundation",
]

CLR_BG           = "#0f0f14"
CLR_CARD         = "#1a1a24"
CLR_CARD_HOVER   = "#22222e"
CLR_BORDER       = "#2a2a3a"
CLR_ACCENT       = "#e85d9b"
CLR_ACCENT_HOVER = "#f07ab3"
CLR_TEXT         = "#e8e6f0"
CLR_TEXT_DIM     = "#8885a0"
CLR_SUCCESS      = "#3dd68c"
CLR_ERROR        = "#f5456c"
CLR_WARNING      = "#f0a84a"
CLR_LOG_BG       = "#12121a"
CLR_CHECK_ON     = "#7c5cfc"
CLR_CHECK_OFF    = "#2a2a3a"


def find_blender() -> str:
    for base in BLENDER_SEARCH_PATHS:
        if not os.path.isdir(base):
            continue
        for entry in sorted(os.listdir(base), reverse=True):
            exe = os.path.join(base, entry, "blender.exe")
            if os.path.isfile(exe):
                return exe
    return ""


def load_config() -> dict:
    if os.path.isfile(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def save_config(data: dict) -> None:
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except OSError:
        pass


# ─── Build Engine ────────────────────────────────────────────────────────────

class BuildEngine:
    MSG_LOG  = "log"
    MSG_DONE = "done"
    MSG_ERROR = "error"

    def __init__(self, blender_path, model_folder, fbx_folder, blend_output, anim_files, msg_queue):
        self.blender = blender_path
        self.model = model_folder
        self.fbx = fbx_folder
        self.output = blend_output
        self.anims = anim_files
        self.q = msg_queue
        self._process = None
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()
        if self._process:
            self._process.terminate()

    def run(self):
        try:
            self._run_internal()
        except Exception as e:
            self.q.put((self.MSG_ERROR, str(e)))

    def _run_internal(self):
        cmd = [
            self.blender, "--background",
            "--python", BLEND_SCRIPT,
            "--",
            self.model, self.fbx, self.output,
        ] + self.anims

        self.q.put((self.MSG_LOG, "Launching Blender..."))

        try:
            self._process = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1, creationflags=0x08000000,
            )
        except FileNotFoundError:
            self.q.put((self.MSG_ERROR, f"Blender not found at: {self.blender}"))
            return

        for line in self._process.stdout:
            if self._cancel.is_set():
                self._process.terminate()
                break
            line = line.rstrip()
            if not line:
                continue
            if line.startswith(("STEP:", "OK:", "ARMATURE:", "IMPORT:", "SKIP:", "SAVED:", "DONE:", "ANIM_COUNT:", "ERROR:")):
                self.q.put((self.MSG_LOG, line))

        self._process.wait()
        if self._process.returncode != 0 and not self._cancel.is_set():
            self.q.put((self.MSG_ERROR, f"Blender exited with code {self._process.returncode}"))
        else:
            self.q.put((self.MSG_DONE, f"Blend file saved!"))


# ─── GUI ──────────────────────────────────────────────────────────────────────

class AnimPreviewApp(ctk.CTk):

    def __init__(self):
        super().__init__()
        self.title(f"🎬 {APP_NAME}")
        self.geometry("800x780")
        self.minsize(700, 650)
        self.configure(fg_color=CLR_BG)
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self._msg_queue = queue.Queue()
        self._worker = None
        self._engine = None
        self._anim_vars: dict[str, tk.BooleanVar] = {}

        cfg = load_config()
        self._blender_var = tk.StringVar(value=cfg.get("blender_path", find_blender()))
        self._model_var   = tk.StringVar(value=cfg.get("model_folder", ""))
        self._fbx_var     = tk.StringVar(value=cfg.get("fbx_folder", ""))
        self._output_var  = tk.StringVar(value=cfg.get("blend_output",
                                         os.path.join(SCRIPT_DIR, "AnimPreview.blend")))

        self._build_ui()
        self._scan_fbx_folder()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self):
        # Header
        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.pack(fill="x", padx=24, pady=(18, 4))
        ctk.CTkLabel(hdr, text=f"🎬 {APP_NAME}",
                     font=ctk.CTkFont(size=22, weight="bold"),
                     text_color=CLR_TEXT).pack(side="left")
        ctk.CTkLabel(hdr, text="Create Blender preview files",
                     font=ctk.CTkFont(size=13),
                     text_color=CLR_TEXT_DIM).pack(side="left", padx=(12, 0))

        # Path rows
        paths = ctk.CTkFrame(self, fg_color=CLR_CARD, corner_radius=12,
                              border_width=1, border_color=CLR_BORDER)
        paths.pack(fill="x", padx=24, pady=(10, 0))
        self._add_row(paths, "Blender.exe",    self._blender_var, self._pick_blender, 0)
        self._add_row(paths, "Model Folder",   self._model_var,   self._pick_model,   1)
        self._add_row(paths, "FBX Folder",     self._fbx_var,     self._pick_fbx,     2)
        self._add_row(paths, "Save .blend As", self._output_var,  self._pick_output,  3)

        # ── Animation selector ────────────────────────────────────────────
        sel_hdr = ctk.CTkFrame(self, fg_color="transparent")
        sel_hdr.pack(fill="x", padx=24, pady=(12, 0))

        ctk.CTkLabel(sel_hdr, text="Animations",
                     font=ctk.CTkFont(size=14, weight="bold"),
                     text_color=CLR_TEXT).pack(side="left")

        self._count_label = ctk.CTkLabel(
            sel_hdr, text="", font=ctk.CTkFont(size=12),
            text_color=CLR_TEXT_DIM)
        self._count_label.pack(side="left", padx=(10, 0))

        btn_frame = ctk.CTkFrame(sel_hdr, fg_color="transparent")
        btn_frame.pack(side="right")

        ctk.CTkButton(
            btn_frame, text="All", width=50, height=26,
            font=ctk.CTkFont(size=11), fg_color=CLR_CHECK_ON,
            hover_color=CLR_ACCENT_HOVER, corner_radius=6,
            command=self._select_all,
        ).pack(side="left", padx=2)

        ctk.CTkButton(
            btn_frame, text="None", width=50, height=26,
            font=ctk.CTkFont(size=11), fg_color=CLR_CARD,
            hover_color=CLR_CARD_HOVER, corner_radius=6,
            command=self._select_none,
        ).pack(side="left", padx=2)

        ctk.CTkButton(
            btn_frame, text="Refresh", width=60, height=26,
            font=ctk.CTkFont(size=11), fg_color=CLR_CARD,
            hover_color=CLR_CARD_HOVER, corner_radius=6,
            command=self._scan_fbx_folder,
        ).pack(side="left", padx=2)

        # Scrollable checkbox grid
        self._scroll_frame = ctk.CTkScrollableFrame(
            self, fg_color=CLR_LOG_BG, corner_radius=10,
            border_width=1, border_color=CLR_BORDER, height=200,
        )
        self._scroll_frame.pack(fill="both", expand=True, padx=24, pady=(6, 0))

        # ── Actions ───────────────────────────────────────────────────────
        act = ctk.CTkFrame(self, fg_color="transparent")
        act.pack(fill="x", padx=24, pady=(12, 0))

        self._build_btn = ctk.CTkButton(
            act, text="▶  Build .blend",
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color=CLR_ACCENT, hover_color=CLR_ACCENT_HOVER,
            corner_radius=10, height=40, command=self._on_build,
        )
        self._build_btn.pack(side="left")

        self._cancel_btn = ctk.CTkButton(
            act, text="✕  Cancel",
            font=ctk.CTkFont(size=13), fg_color=CLR_ERROR,
            hover_color="#d93a5c", corner_radius=10, height=40,
            state="disabled", command=self._on_cancel,
        )
        self._cancel_btn.pack(side="left", padx=(10, 0))

        self._open_btn = ctk.CTkButton(
            act, text="📂  Open in Blender",
            font=ctk.CTkFont(size=13), fg_color=CLR_CHECK_ON,
            hover_color=CLR_ACCENT_HOVER, corner_radius=10, height=40,
            state="disabled", command=self._on_open_blend,
        )
        self._open_btn.pack(side="right")

        # Status
        self._status = ctk.CTkLabel(
            self, text="Ready", font=ctk.CTkFont(size=12),
            text_color=CLR_TEXT_DIM, anchor="w",
        )
        self._status.pack(fill="x", padx=28, pady=(6, 16))

    def _add_row(self, parent, label, var, cmd, row):
        parent.columnconfigure(1, weight=1)
        ctk.CTkLabel(parent, text=label,
                     font=ctk.CTkFont(size=12, weight="bold"),
                     text_color=CLR_TEXT_DIM, width=130, anchor="w",
        ).grid(row=row, column=0, padx=(14, 4), pady=(8, 4), sticky="w")

        ctk.CTkEntry(parent, textvariable=var,
                     font=ctk.CTkFont(size=12), fg_color=CLR_LOG_BG,
                     text_color=CLR_TEXT, border_color=CLR_BORDER,
                     corner_radius=8, height=32,
        ).grid(row=row, column=1, padx=(0, 4), pady=(8, 4), sticky="ew")

        ctk.CTkButton(parent, text="Browse",
                      font=ctk.CTkFont(size=11), fg_color=CLR_ACCENT,
                      hover_color=CLR_ACCENT_HOVER, corner_radius=8,
                      width=70, height=32, command=cmd,
        ).grid(row=row, column=2, padx=(4, 14), pady=(8, 4))

    # ── Dialogs ───────────────────────────────────────────────────────────

    def _pick_blender(self):
        p = filedialog.askopenfilename(title="Select blender.exe",
            filetypes=[("Blender", "blender.exe"), ("All", "*.*")])
        if p: self._blender_var.set(p)

    def _pick_model(self):
        p = filedialog.askdirectory(title="Model folder (contains .numdlb)")
        if p: self._model_var.set(p)

    def _pick_fbx(self):
        p = filedialog.askdirectory(title="FBX folder (converted animations)")
        if p:
            self._fbx_var.set(p)
            self._scan_fbx_folder()

    def _pick_output(self):
        p = filedialog.asksaveasfilename(title="Save .blend as",
            defaultextension=".blend",
            filetypes=[("Blender", "*.blend"), ("All", "*.*")])
        if p: self._output_var.set(p)

    # ── Animation list ────────────────────────────────────────────────────

    def _scan_fbx_folder(self):
        # Clear old checkboxes
        for w in self._scroll_frame.winfo_children():
            w.destroy()
        self._anim_vars.clear()

        folder = self._fbx_var.get().strip()
        if not folder or not os.path.isdir(folder):
            self._count_label.configure(text="(select an FBX folder)")
            return

        files = sorted(f for f in os.listdir(folder) if f.lower().endswith(".fbx"))
        if not files:
            self._count_label.configure(text="0 .fbx files found", text_color=CLR_WARNING)
            return

        # Create a 3-column grid of checkboxes
        cols = 3
        self._scroll_frame.columnconfigure(list(range(cols)), weight=1)

        for i, fname in enumerate(files):
            var = tk.BooleanVar(value=True)
            self._anim_vars[fname] = var

            cb = ctk.CTkCheckBox(
                self._scroll_frame,
                text=os.path.splitext(fname)[0],
                variable=var,
                font=ctk.CTkFont(size=11),
                text_color=CLR_TEXT,
                fg_color=CLR_CHECK_ON,
                hover_color=CLR_ACCENT_HOVER,
                border_color=CLR_BORDER,
                corner_radius=4,
                height=24,
                command=self._update_count,
            )
            cb.grid(row=i // cols, column=i % cols, padx=6, pady=2, sticky="w")

        self._update_count()

    def _update_count(self):
        sel = sum(1 for v in self._anim_vars.values() if v.get())
        total = len(self._anim_vars)
        self._count_label.configure(
            text=f"{sel} / {total} selected",
            text_color=CLR_SUCCESS if sel > 0 else CLR_WARNING,
        )

    def _select_all(self):
        for v in self._anim_vars.values():
            v.set(True)
        self._update_count()

    def _select_none(self):
        for v in self._anim_vars.values():
            v.set(False)
        self._update_count()

    # ── Build action ──────────────────────────────────────────────────────

    def _validate(self) -> str | None:
        if not os.path.isfile(self._blender_var.get().strip()):
            return "Select a valid blender.exe."
        if not os.path.isdir(self._model_var.get().strip()):
            return "Select a valid model folder."
        if not os.path.isdir(self._fbx_var.get().strip()):
            return "Select a valid FBX folder."
        if not self._output_var.get().strip():
            return "Specify an output .blend path."
        sel = [f for f, v in self._anim_vars.items() if v.get()]
        if not sel:
            return "Select at least one animation."
        if not os.path.isfile(BLEND_SCRIPT):
            return f"create_test_blend.py not found at {BLEND_SCRIPT}"
        return None

    def _on_build(self):
        err = self._validate()
        if err:
            messagebox.showwarning("Validation", err)
            return

        self._persist()
        sel = [f for f, v in self._anim_vars.items() if v.get()]

        self._set_running(True)
        self._status.configure(text=f"Building .blend with {len(sel)} animations…",
                               text_color=CLR_TEXT_DIM)
        self._open_btn.configure(state="disabled")

        self._engine = BuildEngine(
            self._blender_var.get().strip(),
            self._model_var.get().strip(),
            self._fbx_var.get().strip(),
            self._output_var.get().strip(),
            sel,
            self._msg_queue,
        )
        self._worker = threading.Thread(target=self._engine.run, daemon=True)
        self._worker.start()
        self._poll()

    def _on_cancel(self):
        if self._engine:
            self._engine.cancel()

    def _on_open_blend(self):
        out = self._output_var.get().strip()
        if os.path.isfile(out):
            os.startfile(out)

    def _poll(self):
        try:
            while True:
                t, p = self._msg_queue.get_nowait()
                if t == BuildEngine.MSG_LOG:
                    self._status.configure(text=p, text_color=CLR_TEXT_DIM)
                elif t == BuildEngine.MSG_DONE:
                    self._status.configure(text=f"✓ {p}", text_color=CLR_SUCCESS)
                    self._set_running(False)
                    self._open_btn.configure(state="normal")
                    return
                elif t == BuildEngine.MSG_ERROR:
                    self._status.configure(text=f"✗ {p}", text_color=CLR_ERROR)
                    self._set_running(False)
                    return
        except queue.Empty:
            pass
        if self._worker and self._worker.is_alive():
            self.after(100, self._poll)
        else:
            self._set_running(False)

    def _set_running(self, r):
        self._build_btn.configure(state="disabled" if r else "normal")
        self._cancel_btn.configure(state="normal" if r else "disabled")

    def _persist(self):
        save_config({
            "blender_path": self._blender_var.get().strip(),
            "model_folder": self._model_var.get().strip(),
            "fbx_folder": self._fbx_var.get().strip(),
            "blend_output": self._output_var.get().strip(),
        })

    def _on_close(self):
        self._persist()
        if self._engine:
            self._engine.cancel()
        self.destroy()


if __name__ == "__main__":
    AnimPreviewApp().mainloop()
