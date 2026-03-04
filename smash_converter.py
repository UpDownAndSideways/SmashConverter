"""
SmashConverter — Blender-based Batch Animation Exporter
Imports .numdlb models via smash-ultimate-blender addon,
attaches .nuanmb animations, and exports Unity-ready .fbx files.
"""

import os
import sys
import json
import queue
import subprocess
import threading
import re
import tkinter as tk
from tkinter import filedialog, messagebox
from datetime import datetime

try:
    import customtkinter as ctk
except ImportError:
    print("customtkinter is required. Install it with:  pip install customtkinter")
    sys.exit(1)

# ─── Constants ────────────────────────────────────────────────────────────────

APP_NAME = "SmashConverter"
APP_VERSION = "2.0.0"
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(SCRIPT_DIR, "smash_converter_config.json")
BATCH_SCRIPT = os.path.join(SCRIPT_DIR, "blender_batch.py")

# Default Blender paths to search
BLENDER_SEARCH_PATHS = [
    r"C:\Program Files\Blender Foundation",
    r"C:\Program Files (x86)\Blender Foundation",
    os.path.expanduser(r"~\AppData\Local\Blender Foundation"),
]

# Color palette
CLR_BG          = "#0f0f14"
CLR_CARD        = "#1a1a24"
CLR_CARD_HOVER  = "#22222e"
CLR_BORDER      = "#2a2a3a"
CLR_ACCENT      = "#7c5cfc"
CLR_ACCENT_HOVER = "#9579ff"
CLR_TEXT         = "#e8e6f0"
CLR_TEXT_DIM     = "#8885a0"
CLR_SUCCESS      = "#3dd68c"
CLR_ERROR        = "#f5456c"
CLR_WARNING      = "#f0a84a"
CLR_LOG_BG       = "#12121a"


# ─── Auto-detect Blender ─────────────────────────────────────────────────────

def find_blender() -> str:
    """Try to auto-detect Blender installation."""
    for base in BLENDER_SEARCH_PATHS:
        if not os.path.isdir(base):
            continue
        for entry in sorted(os.listdir(base), reverse=True):
            exe = os.path.join(base, entry, "blender.exe")
            if os.path.isfile(exe):
                return exe
    return ""


# ─── Config persistence ──────────────────────────────────────────────────────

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


# ─── Conversion engine (Blender headless) ────────────────────────────────────

class ConversionEngine:
    """
    Runs blender_batch.py in a subprocess and streams its stdout
    back to the GUI via a threading.Queue.
    """

    MSG_LOG      = "log"
    MSG_PROGRESS = "progress"
    MSG_DONE     = "done"
    MSG_ERROR    = "error"

    def __init__(
        self,
        blender_path: str,
        model_folder: str,
        anim_folder: str,
        output_folder: str,
        msg_queue: queue.Queue,
    ):
        self.blender_path = blender_path
        self.model_folder = model_folder
        self.anim_folder = anim_folder
        self.output_folder = output_folder
        self.q = msg_queue
        self._process: subprocess.Popen | None = None
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()
        if self._process:
            self._process.terminate()

    def run(self) -> None:
        try:
            self._run_internal()
        except Exception as exc:
            self.q.put((self.MSG_ERROR, str(exc)))

    def _run_internal(self) -> None:
        cmd = [
            self.blender_path,
            "--background",
            "--python", BATCH_SCRIPT,
            "--",
            self.model_folder,
            self.anim_folder,
            self.output_folder,
        ]

        self.q.put((self.MSG_LOG, f"Launching Blender headless…"))
        self.q.put((self.MSG_LOG, f"CMD: {' '.join(cmd)}"))

        try:
            self._process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                creationflags=0x08000000,  # CREATE_NO_WINDOW
            )
        except FileNotFoundError:
            self.q.put((self.MSG_ERROR, f"Blender not found at: {self.blender_path}"))
            return

        # Count total anims for progress
        total = sum(1 for f in os.listdir(self.anim_folder) if f.lower().endswith(".nuanmb"))
        converted = 0

        # Stream stdout line by line
        for line in self._process.stdout:
            if self._cancel.is_set():
                self._process.terminate()
                self.q.put((self.MSG_LOG, "⚠ Cancelled by user."))
                break

            line = line.rstrip()
            if not line:
                continue

            # Parse structured messages from blender_batch.py
            if line.startswith("ERROR:"):
                self.q.put((self.MSG_LOG, f"  ✗ {line}"))
            elif line.startswith("CONVERT:"):
                # e.g. "CONVERT: [1/343] b00wait1.nuanmb"
                self.q.put((self.MSG_LOG, line.replace("CONVERT: ", "")))
            elif line.startswith("OK:"):
                self.q.put((self.MSG_LOG, f"  ✓ {line[4:]}"))
                converted += 1
                if total > 0:
                    self.q.put((self.MSG_PROGRESS, converted / total))
            elif line.startswith("FAIL:"):
                self.q.put((self.MSG_LOG, f"  ✗ {line}"))
            elif line.startswith("DONE:"):
                self.q.put((self.MSG_LOG, line))
            elif line.startswith("STEP:") or line.startswith("ANIM_COUNT:") or line.startswith("ARMATURE:"):
                self.q.put((self.MSG_LOG, line))
            elif line.startswith("ADDON_READY") or line.startswith("IMPORT_MODEL_OK"):
                self.q.put((self.MSG_LOG, f"  ✓ {line}"))
            # Skip noisy Blender startup messages

        self._process.wait()

        if self._cancel.is_set():
            summary = f"Cancelled — {converted} converted before stop."
        elif self._process.returncode != 0:
            summary = f"Blender exited with error (code {self._process.returncode})"
            self.q.put((self.MSG_ERROR, summary))
            return
        else:
            summary = f"Done — {converted} animations converted."

        self.q.put((self.MSG_PROGRESS, 1.0))
        self.q.put((self.MSG_DONE, summary))


# ─── GUI ──────────────────────────────────────────────────────────────────────

class SmashConverterApp(ctk.CTk):

    POLL_INTERVAL_MS = 50

    def __init__(self) -> None:
        super().__init__()

        self.title(f"{APP_NAME}  v{APP_VERSION}")
        self.geometry("760x700")
        self.minsize(640, 580)
        self.configure(fg_color=CLR_BG)

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self._msg_queue: queue.Queue = queue.Queue()
        self._worker_thread: threading.Thread | None = None
        self._engine: ConversionEngine | None = None

        cfg = load_config()
        self._blender_var = tk.StringVar(value=cfg.get("blender_path", find_blender()))
        self._model_var   = tk.StringVar(value=cfg.get("model_folder", ""))
        self._anim_var    = tk.StringVar(value=cfg.get("anim_folder", ""))
        self._output_var  = tk.StringVar(value=cfg.get("output_folder", ""))

        self._anim_count = 0

        self._build_ui()
        self._update_anim_count()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ── UI ────────────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        # Header
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=24, pady=(20, 4))

        ctk.CTkLabel(
            header, text=f"⚡ {APP_NAME}",
            font=ctk.CTkFont(size=22, weight="bold"), text_color=CLR_TEXT,
        ).pack(side="left")

        ctk.CTkLabel(
            header, text="Blender Batch Animation Exporter",
            font=ctk.CTkFont(size=13), text_color=CLR_TEXT_DIM,
        ).pack(side="left", padx=(12, 0))

        # Path rows
        paths = ctk.CTkFrame(self, fg_color=CLR_CARD, corner_radius=12,
                              border_width=1, border_color=CLR_BORDER)
        paths.pack(fill="x", padx=24, pady=(12, 0))

        self._add_path_row(paths, "Blender.exe",          self._blender_var, self._pick_blender,  row=0)
        self._add_path_row(paths, "Model Folder",         self._model_var,   self._pick_model,    row=1)
        self._add_path_row(paths, "Animations Folder",    self._anim_var,    self._pick_anim,     row=2)
        self._add_path_row(paths, "Output Folder",        self._output_var,  self._pick_output,   row=3)

        # Anim count
        self._anim_count_label = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=12), text_color=CLR_TEXT_DIM,
        )
        self._anim_count_label.pack(anchor="w", padx=36, pady=(4, 0))

        # Note
        ctk.CTkLabel(
            self,
            text="Model folder should contain .numdlb, .nusktb, .numshb, etc. files",
            font=ctk.CTkFont(size=11), text_color=CLR_TEXT_DIM,
        ).pack(anchor="w", padx=36, pady=(2, 0))

        # Actions
        action = ctk.CTkFrame(self, fg_color="transparent")
        action.pack(fill="x", padx=24, pady=(14, 0))

        self._convert_btn = ctk.CTkButton(
            action, text="▶  Convert All",
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color=CLR_ACCENT, hover_color=CLR_ACCENT_HOVER,
            corner_radius=10, height=40, command=self._on_convert,
        )
        self._convert_btn.pack(side="left")

        self._cancel_btn = ctk.CTkButton(
            action, text="✕  Cancel",
            font=ctk.CTkFont(size=13),
            fg_color=CLR_ERROR, hover_color="#d93a5c",
            corner_radius=10, height=40, state="disabled",
            command=self._on_cancel,
        )
        self._cancel_btn.pack(side="left", padx=(10, 0))

        # Progress
        self._progress = ctk.CTkProgressBar(
            self, progress_color=CLR_ACCENT, fg_color=CLR_CARD,
            corner_radius=6, height=8,
        )
        self._progress.pack(fill="x", padx=24, pady=(12, 0))
        self._progress.set(0)

        self._status_label = ctk.CTkLabel(
            self, text="Ready", font=ctk.CTkFont(size=12),
            text_color=CLR_TEXT_DIM, anchor="w",
        )
        self._status_label.pack(fill="x", padx=28, pady=(2, 0))

        # Log
        log_hdr = ctk.CTkFrame(self, fg_color="transparent")
        log_hdr.pack(fill="x", padx=24, pady=(10, 0))

        ctk.CTkLabel(
            log_hdr, text="Log", font=ctk.CTkFont(size=13, weight="bold"),
            text_color=CLR_TEXT_DIM,
        ).pack(side="left")

        ctk.CTkButton(
            log_hdr, text="Clear", font=ctk.CTkFont(size=11),
            fg_color=CLR_CARD, hover_color=CLR_CARD_HOVER,
            corner_radius=6, width=60, height=26, command=self._clear_log,
        ).pack(side="right")

        self._log_box = ctk.CTkTextbox(
            self, fg_color=CLR_LOG_BG, text_color=CLR_TEXT,
            font=ctk.CTkFont(family="Consolas", size=12),
            corner_radius=10, border_width=1, border_color=CLR_BORDER,
            state="disabled", wrap="word",
        )
        self._log_box.pack(fill="both", expand=True, padx=24, pady=(6, 20))

    def _add_path_row(self, parent, label, var, command, row):
        parent.columnconfigure(1, weight=1)

        ctk.CTkLabel(
            parent, text=label, font=ctk.CTkFont(size=12, weight="bold"),
            text_color=CLR_TEXT_DIM, width=160, anchor="w",
        ).grid(row=row, column=0, padx=(14, 4), pady=(10, 4), sticky="w")

        ctk.CTkEntry(
            parent, textvariable=var, font=ctk.CTkFont(size=12),
            fg_color=CLR_LOG_BG, text_color=CLR_TEXT,
            border_color=CLR_BORDER, corner_radius=8, height=34,
        ).grid(row=row, column=1, padx=(0, 4), pady=(10, 4), sticky="ew")

        ctk.CTkButton(
            parent, text="Browse", font=ctk.CTkFont(size=12),
            fg_color=CLR_ACCENT, hover_color=CLR_ACCENT_HOVER,
            corner_radius=8, width=80, height=34, command=command,
        ).grid(row=row, column=2, padx=(4, 14), pady=(10, 4))

    # ── Dialogs ───────────────────────────────────────────────────────────

    def _pick_blender(self):
        p = filedialog.askopenfilename(
            title="Select blender.exe",
            filetypes=[("Blender", "blender.exe"), ("All files", "*.*")],
        )
        if p:
            self._blender_var.set(p)

    def _pick_model(self):
        p = filedialog.askdirectory(title="Select Model Folder (contains .numdlb)")
        if p:
            self._model_var.set(p)

    def _pick_anim(self):
        p = filedialog.askdirectory(title="Select Animations Folder")
        if p:
            self._anim_var.set(p)
            self._update_anim_count()

    def _pick_output(self):
        p = filedialog.askdirectory(title="Select Output Folder")
        if p:
            self._output_var.set(p)

    def _update_anim_count(self):
        folder = self._anim_var.get()
        if folder and os.path.isdir(folder):
            count = sum(1 for f in os.listdir(folder) if f.lower().endswith(".nuanmb"))
            self._anim_count = count
            self._anim_count_label.configure(
                text=f"  {count} .nuanmb file(s) found",
                text_color=CLR_SUCCESS if count > 0 else CLR_WARNING,
            )
        else:
            self._anim_count = 0
            self._anim_count_label.configure(text="", text_color=CLR_TEXT_DIM)

    # ── Actions ───────────────────────────────────────────────────────────

    def _validate(self) -> str | None:
        b = self._blender_var.get().strip()
        if not b or not os.path.isfile(b):
            return "Please select a valid blender.exe path."

        m = self._model_var.get().strip()
        if not m or not os.path.isdir(m):
            return "Please select a valid model folder."
        if not any(f.lower().endswith('.numdlb') for f in os.listdir(m)):
            return "The model folder has no .numdlb file."

        a = self._anim_var.get().strip()
        if not a or not os.path.isdir(a):
            return "Please select a valid animations folder."
        self._update_anim_count()
        if self._anim_count == 0:
            return "No .nuanmb files found in the animations folder."

        o = self._output_var.get().strip()
        if not o:
            return "Please select an output folder."

        if not os.path.isfile(BATCH_SCRIPT):
            return f"blender_batch.py not found at {BATCH_SCRIPT}"

        return None

    def _on_convert(self):
        err = self._validate()
        if err:
            messagebox.showwarning("Validation Error", err)
            return

        self._persist_config()
        self._progress.set(0)
        self._set_running(True)
        self._log(f"{'─' * 50}")
        self._log(f"  Conversion started at {datetime.now().strftime('%H:%M:%S')}")
        self._log(f"{'─' * 50}")

        self._engine = ConversionEngine(
            blender_path=self._blender_var.get().strip(),
            model_folder=self._model_var.get().strip(),
            anim_folder=self._anim_var.get().strip(),
            output_folder=self._output_var.get().strip(),
            msg_queue=self._msg_queue,
        )
        self._worker_thread = threading.Thread(target=self._engine.run, daemon=True)
        self._worker_thread.start()
        self._poll_queue()

    def _on_cancel(self):
        if self._engine:
            self._engine.cancel()

    def _poll_queue(self):
        try:
            while True:
                msg_type, payload = self._msg_queue.get_nowait()

                if msg_type == ConversionEngine.MSG_LOG:
                    self._log(payload)
                elif msg_type == ConversionEngine.MSG_PROGRESS:
                    self._progress.set(payload)
                    pct = int(payload * 100)
                    self._status_label.configure(text=f"Converting… {pct}%")
                elif msg_type == ConversionEngine.MSG_DONE:
                    self._status_label.configure(text=payload, text_color=CLR_SUCCESS)
                    self._progress.set(1)
                    self._set_running(False)
                    return
                elif msg_type == ConversionEngine.MSG_ERROR:
                    self._log(f"ERROR: {payload}")
                    self._status_label.configure(
                        text=f"Error: {payload[:80]}", text_color=CLR_ERROR)
                    self._set_running(False)
                    return
        except queue.Empty:
            pass

        if self._worker_thread and self._worker_thread.is_alive():
            self.after(self.POLL_INTERVAL_MS, self._poll_queue)
        else:
            self._set_running(False)

    # ── Helpers ───────────────────────────────────────────────────────────

    def _set_running(self, running: bool):
        self._convert_btn.configure(state="disabled" if running else "normal")
        self._cancel_btn.configure(state="normal" if running else "disabled")

    def _log(self, text: str):
        self._log_box.configure(state="normal")
        self._log_box.insert("end", text + "\n")
        self._log_box.see("end")
        self._log_box.configure(state="disabled")

    def _clear_log(self):
        self._log_box.configure(state="normal")
        self._log_box.delete("1.0", "end")
        self._log_box.configure(state="disabled")

    def _persist_config(self):
        save_config({
            "blender_path": self._blender_var.get().strip(),
            "model_folder": self._model_var.get().strip(),
            "anim_folder": self._anim_var.get().strip(),
            "output_folder": self._output_var.get().strip(),
        })

    def _on_close(self):
        self._persist_config()
        if self._engine:
            self._engine.cancel()
        self.destroy()


# ─── Entry point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app = SmashConverterApp()
    app.mainloop()
