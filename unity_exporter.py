"""
UnityExporter — GUI for creating self-contained Unity-ready packages.
Exports model FBX (mesh + skeleton + embedded textures) + all animation FBXes
into a folder that anyone can drop into Unity.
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
    print("customtkinter is required. Install: pip install customtkinter")
    sys.exit(1)

# ─── Constants ────────────────────────────────────────────────────────────────

APP_NAME = "UnityExporter"
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(SCRIPT_DIR, "unity_exporter_config.json")
EXPORT_SCRIPT = os.path.join(SCRIPT_DIR, "unity_export_blender.py")

BLENDER_SEARCH_PATHS = [
    r"C:\Program Files\Blender Foundation",
    r"C:\Program Files (x86)\Blender Foundation",
]

CLR_BG           = "#0f0f14"
CLR_CARD         = "#1a1a24"
CLR_BORDER       = "#2a2a3a"
CLR_ACCENT       = "#4a9eff"
CLR_ACCENT_HOVER = "#6db4ff"
CLR_TEXT         = "#e8e6f0"
CLR_TEXT_DIM     = "#8885a0"
CLR_SUCCESS      = "#3dd68c"
CLR_ERROR        = "#f5456c"
CLR_WARNING      = "#f0a84a"
CLR_LOG_BG       = "#12121a"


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
            with open(CONFIG_FILE, "r") as f:
                return json.load(f)
        except:
            pass
    return {}

def save_config(d: dict):
    try:
        with open(CONFIG_FILE, "w") as f:
            json.dump(d, f, indent=2)
    except:
        pass


# ─── Export Engine ────────────────────────────────────────────────────────────

class ExportEngine:
    MSG_LOG = "log"
    MSG_PROGRESS = "progress"
    MSG_DONE = "done"
    MSG_ERROR = "error"

    def __init__(self, blender, model_folder, anim_folder, output_folder, char_name, q):
        self.blender = blender
        self.model = model_folder
        self.anim = anim_folder
        self.output = output_folder
        self.name = char_name
        self.q = q
        self._proc = None
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()
        if self._proc:
            self._proc.terminate()

    def run(self):
        try:
            self._run()
        except Exception as e:
            self.q.put((self.MSG_ERROR, str(e)))

    def _run(self):
        cmd = [
            self.blender, "--background",
            "--python", EXPORT_SCRIPT,
            "--",
            self.model, self.anim, self.output, self.name,
        ]
        self.q.put((self.MSG_LOG, f"Launching Blender…"))
        self.q.put((self.MSG_LOG, f"Output: {self.output}"))

        try:
            self._proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1, creationflags=0x08000000,
            )
        except FileNotFoundError:
            self.q.put((self.MSG_ERROR, f"Blender not found: {self.blender}"))
            return

        total_anims = sum(1 for f in os.listdir(self.anim) if f.lower().endswith('.nuanmb'))
        converted = 0

        for line in self._proc.stdout:
            if self._cancel.is_set():
                self._proc.terminate()
                self.q.put((self.MSG_LOG, "⚠ Cancelled"))
                break
            line = line.rstrip()
            if not line:
                continue

            if line.startswith("STEP:"):
                self.q.put((self.MSG_LOG, f"\n{line}"))
            elif line.startswith("OK:"):
                self.q.put((self.MSG_LOG, f"  ✓ {line[4:]}"))
            elif line.startswith("CONVERT:"):
                self.q.put((self.MSG_LOG, line.replace("CONVERT: ", "  ")))
                converted += 1
                if total_anims > 0:
                    self.q.put((self.MSG_PROGRESS, converted / total_anims))
            elif line.startswith("TEX:"):
                self.q.put((self.MSG_LOG, f"  🖼 {line[5:]}"))
            elif line.startswith("FAIL") or line.startswith("ERROR"):
                self.q.put((self.MSG_LOG, f"  ✗ {line}"))
            elif line.startswith("ARMATURE:") or line.startswith("MESHES:") or line.startswith("ANIM_COUNT:"):
                self.q.put((self.MSG_LOG, f"  {line}"))
            elif line.startswith("DONE:"):
                self.q.put((self.MSG_LOG, f"\n✅ {line}"))
            elif line.startswith("SAVED:"):
                self.q.put((self.MSG_LOG, f"  ✓ {line}"))

        self._proc.wait()
        if self._cancel.is_set():
            self.q.put((self.MSG_DONE, "Cancelled"))
        elif self._proc.returncode != 0:
            self.q.put((self.MSG_ERROR, f"Blender error (code {self._proc.returncode})"))
        else:
            self.q.put((self.MSG_PROGRESS, 1.0))
            self.q.put((self.MSG_DONE, f"Package created at: {self.output}"))


# ─── GUI ──────────────────────────────────────────────────────────────────────

class UnityExporterApp(ctk.CTk):

    def __init__(self):
        super().__init__()
        self.title(f"🎮 {APP_NAME} — Self-Contained Unity Package")
        self.geometry("780x680")
        self.minsize(680, 600)
        self.configure(fg_color=CLR_BG)
        ctk.set_appearance_mode("dark")

        self._q = queue.Queue()
        self._worker = None
        self._engine = None

        cfg = load_config()
        self._blender_var = tk.StringVar(value=cfg.get("blender_path", find_blender()))
        self._model_var   = tk.StringVar(value=cfg.get("model_folder", ""))
        self._anim_var    = tk.StringVar(value=cfg.get("anim_folder", ""))
        self._output_var  = tk.StringVar(value=cfg.get("output_folder", ""))
        self._name_var    = tk.StringVar(value=cfg.get("char_name", "Character"))

        self._build_ui()
        self._update_counts()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self):
        # Header
        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.pack(fill="x", padx=24, pady=(18, 4))
        ctk.CTkLabel(hdr, text=f"🎮 {APP_NAME}",
                     font=ctk.CTkFont(size=22, weight="bold"),
                     text_color=CLR_TEXT).pack(side="left")
        ctk.CTkLabel(hdr, text="Self-Contained Unity Package",
                     font=ctk.CTkFont(size=13),
                     text_color=CLR_TEXT_DIM).pack(side="left", padx=(12, 0))

        # Paths
        paths = ctk.CTkFrame(self, fg_color=CLR_CARD, corner_radius=12,
                              border_width=1, border_color=CLR_BORDER)
        paths.pack(fill="x", padx=24, pady=(10, 0))
        self._row(paths, "Blender.exe",        self._blender_var, self._pick_blender,  0)
        self._row(paths, "Model Folder",       self._model_var,   self._pick_model,    1)
        self._row(paths, "Animations Folder",  self._anim_var,    self._pick_anim,     2)
        self._row(paths, "Output Folder",      self._output_var,  self._pick_output,   3)

        # Character Name
        name_frame = ctk.CTkFrame(self, fg_color="transparent")
        name_frame.pack(fill="x", padx=24, pady=(10, 0))
        ctk.CTkLabel(name_frame, text="Character Name:",
                     font=ctk.CTkFont(size=12, weight="bold"),
                     text_color=CLR_TEXT_DIM).pack(side="left")
        ctk.CTkEntry(name_frame, textvariable=self._name_var,
                     font=ctk.CTkFont(size=13), fg_color=CLR_LOG_BG,
                     text_color=CLR_TEXT, border_color=CLR_BORDER,
                     corner_radius=8, height=32, width=200,
        ).pack(side="left", padx=(8, 0))

        self._count_label = ctk.CTkLabel(name_frame, text="",
                     font=ctk.CTkFont(size=12), text_color=CLR_TEXT_DIM)
        self._count_label.pack(side="right")

        # What will be exported
        info = ctk.CTkFrame(self, fg_color=CLR_CARD, corner_radius=10,
                             border_width=1, border_color=CLR_BORDER)
        info.pack(fill="x", padx=24, pady=(10, 0))

        ctk.CTkLabel(info, text="📦 Output Package Structure",
                     font=ctk.CTkFont(size=13, weight="bold"),
                     text_color=CLR_TEXT).pack(anchor="w", padx=14, pady=(10, 2))

        structure_text = (
            "  📁 <Output>/\n"
            "  ├── 📁 Model/        → Character.fbx (mesh + skeleton + embedded textures)\n"
            "  ├── 📁 Textures/     → Extracted PNG textures\n"
            "  ├── 📁 Animations/   → All animation .fbx clips (skeleton only)\n"
            "  └── 📄 README.txt    → Unity import instructions"
        )
        ctk.CTkLabel(info, text=structure_text,
                     font=ctk.CTkFont(family="Consolas", size=11),
                     text_color=CLR_TEXT_DIM, justify="left",
        ).pack(anchor="w", padx=14, pady=(0, 10))

        # Actions
        act = ctk.CTkFrame(self, fg_color="transparent")
        act.pack(fill="x", padx=24, pady=(12, 0))

        self._export_btn = ctk.CTkButton(
            act, text="▶  Export Unity Package",
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color=CLR_ACCENT, hover_color=CLR_ACCENT_HOVER,
            corner_radius=10, height=42, command=self._on_export,
        )
        self._export_btn.pack(side="left")

        self._cancel_btn = ctk.CTkButton(
            act, text="✕  Cancel",
            font=ctk.CTkFont(size=13), fg_color=CLR_ERROR,
            hover_color="#d93a5c", corner_radius=10, height=42,
            state="disabled", command=self._on_cancel,
        )
        self._cancel_btn.pack(side="left", padx=(10, 0))

        self._open_btn = ctk.CTkButton(
            act, text="📂  Open Output",
            font=ctk.CTkFont(size=13), fg_color="#333346",
            hover_color="#444458", corner_radius=10, height=42,
            command=self._on_open_output,
        )
        self._open_btn.pack(side="right")

        # Progress
        self._progress = ctk.CTkProgressBar(
            self, progress_color=CLR_ACCENT, fg_color=CLR_CARD,
            corner_radius=6, height=8,
        )
        self._progress.pack(fill="x", padx=24, pady=(12, 0))
        self._progress.set(0)

        # Log
        log_hdr = ctk.CTkFrame(self, fg_color="transparent")
        log_hdr.pack(fill="x", padx=24, pady=(8, 0))
        ctk.CTkLabel(log_hdr, text="Log",
                     font=ctk.CTkFont(size=13, weight="bold"),
                     text_color=CLR_TEXT_DIM).pack(side="left")
        ctk.CTkButton(log_hdr, text="Clear", font=ctk.CTkFont(size=11),
                      fg_color=CLR_CARD, hover_color="#333346",
                      corner_radius=6, width=55, height=24,
                      command=self._clear_log).pack(side="right")

        self._log = ctk.CTkTextbox(
            self, fg_color=CLR_LOG_BG, text_color=CLR_TEXT,
            font=ctk.CTkFont(family="Consolas", size=12),
            corner_radius=10, border_width=1, border_color=CLR_BORDER,
            state="disabled", wrap="word",
        )
        self._log.pack(fill="both", expand=True, padx=24, pady=(4, 18))

    def _row(self, parent, label, var, cmd, row):
        parent.columnconfigure(1, weight=1)
        ctk.CTkLabel(parent, text=label,
                     font=ctk.CTkFont(size=12, weight="bold"),
                     text_color=CLR_TEXT_DIM, width=150, anchor="w",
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

    def _pick_blender(self):
        p = filedialog.askopenfilename(filetypes=[("Blender", "blender.exe")])
        if p: self._blender_var.set(p)

    def _pick_model(self):
        p = filedialog.askdirectory(title="Model folder (contains .numdlb)")
        if p:
            self._model_var.set(p)
            # Auto-detect character name from folder path
            parts = p.replace("\\", "/").split("/")
            for i, part in enumerate(parts):
                if part == "fighter" and i + 1 < len(parts):
                    self._name_var.set(parts[i + 1].title())
                    break
            self._update_counts()

    def _pick_anim(self):
        p = filedialog.askdirectory(title="Animations folder (.nuanmb files)")
        if p:
            self._anim_var.set(p)
            self._update_counts()

    def _pick_output(self):
        p = filedialog.askdirectory(title="Output folder")
        if p: self._output_var.set(p)

    def _update_counts(self):
        parts = []
        m = self._model_var.get().strip()
        if m and os.path.isdir(m):
            mdl = sum(1 for f in os.listdir(m) if f.endswith('.numdlb'))
            tex = sum(1 for f in os.listdir(m) if f.endswith('.nutexb'))
            parts.append(f"{mdl} model, {tex} textures")
        a = self._anim_var.get().strip()
        if a and os.path.isdir(a):
            anims = sum(1 for f in os.listdir(a) if f.endswith('.nuanmb'))
            parts.append(f"{anims} animations")
        self._count_label.configure(
            text=" • ".join(parts) if parts else "",
            text_color=CLR_SUCCESS if parts else CLR_TEXT_DIM,
        )

    def _on_open_output(self):
        p = self._output_var.get().strip()
        if p and os.path.isdir(p):
            os.startfile(p)

    def _validate(self):
        if not os.path.isfile(self._blender_var.get().strip()):
            return "Select a valid blender.exe."
        m = self._model_var.get().strip()
        if not os.path.isdir(m):
            return "Select a valid model folder."
        if not any(f.endswith('.numdlb') for f in os.listdir(m)):
            return "Model folder has no .numdlb file."
        a = self._anim_var.get().strip()
        if not os.path.isdir(a):
            return "Select a valid animations folder."
        if not any(f.endswith('.nuanmb') for f in os.listdir(a)):
            return "No .nuanmb files in animations folder."
        if not self._output_var.get().strip():
            return "Select an output folder."
        if not self._name_var.get().strip():
            return "Enter a character name."
        if not os.path.isfile(EXPORT_SCRIPT):
            return f"unity_export_blender.py not found"
        return None

    def _on_export(self):
        err = self._validate()
        if err:
            messagebox.showwarning("Validation", err)
            return

        self._persist()
        self._progress.set(0)
        self._set_running(True)
        self._log_msg(f"{'─' * 50}")
        self._log_msg(f"  Unity Export — {datetime.now().strftime('%H:%M:%S')}")
        self._log_msg(f"{'─' * 50}")

        self._engine = ExportEngine(
            self._blender_var.get().strip(),
            self._model_var.get().strip(),
            self._anim_var.get().strip(),
            self._output_var.get().strip(),
            self._name_var.get().strip(),
            self._q,
        )
        self._worker = threading.Thread(target=self._engine.run, daemon=True)
        self._worker.start()
        self._poll()

    def _on_cancel(self):
        if self._engine:
            self._engine.cancel()

    def _poll(self):
        try:
            while True:
                t, p = self._q.get_nowait()
                if t == ExportEngine.MSG_LOG:
                    self._log_msg(p)
                elif t == ExportEngine.MSG_PROGRESS:
                    self._progress.set(p)
                elif t == ExportEngine.MSG_DONE:
                    self._log_msg(f"\n✅ {p}")
                    self._progress.set(1)
                    self._set_running(False)
                    return
                elif t == ExportEngine.MSG_ERROR:
                    self._log_msg(f"\n❌ {p}")
                    self._set_running(False)
                    return
        except queue.Empty:
            pass
        if self._worker and self._worker.is_alive():
            self.after(80, self._poll)
        else:
            self._set_running(False)

    def _set_running(self, r):
        self._export_btn.configure(state="disabled" if r else "normal")
        self._cancel_btn.configure(state="normal" if r else "disabled")

    def _log_msg(self, t):
        self._log.configure(state="normal")
        self._log.insert("end", t + "\n")
        self._log.see("end")
        self._log.configure(state="disabled")

    def _clear_log(self):
        self._log.configure(state="normal")
        self._log.delete("1.0", "end")
        self._log.configure(state="disabled")

    def _persist(self):
        save_config({
            "blender_path": self._blender_var.get().strip(),
            "model_folder": self._model_var.get().strip(),
            "anim_folder": self._anim_var.get().strip(),
            "output_folder": self._output_var.get().strip(),
            "char_name": self._name_var.get().strip(),
        })

    def _on_close(self):
        self._persist()
        if self._engine:
            self._engine.cancel()
        self.destroy()


if __name__ == "__main__":
    UnityExporterApp().mainloop()
