"""
SmashConverter Studio — Centralized GUI for Smash Bros Ultimate Modding Tools.
Consolidates the FBX Batch Exporter, Animation Previewer, and Unity Package Exporter.
"""

import os
import sys
import json
import queue
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox

try:
    import customtkinter as ctk
except ImportError:
    print("customtkinter is required. Install: pip install customtkinter")
    sys.exit(1)

APP_NAME = "SmashConverter Studio"
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(SCRIPT_DIR, "smash_converter_config.json")

SCRIPT_BATCH    = os.path.join(SCRIPT_DIR, "blender_batch.py")
SCRIPT_PREVIEW  = os.path.join(SCRIPT_DIR, "create_test_blend.py")
SCRIPT_UNITY    = os.path.join(SCRIPT_DIR, "unity_export_blender.py")

BLENDER_SEARCH_PATHS = [
    r"C:\Program Files\Blender Foundation",
    r"C:\Program Files (x86)\Blender Foundation",
]

# Theme Colors
CLR_BG           = "#0f0f14"
CLR_CARD         = "#1a1a24"
CLR_BORDER       = "#2a2a3a"
CLR_ACCENT       = "#4a9eff"
CLR_ACCENT_HOVER = "#6db4ff"
CLR_TEXT         = "#e8e6f0"
CLR_TEXT_DIM     = "#8885a0"
CLR_SUCCESS      = "#3dd68c"
CLR_ERROR        = "#f5456c"
CLR_LOG_BG       = "#12121a"


def find_blender() -> str:
    for base in BLENDER_SEARCH_PATHS:
        if not os.path.isdir(base): continue
        for entry in sorted(os.listdir(base), reverse=True):
            exe = os.path.join(base, entry, "blender.exe")
            if os.path.isfile(exe): return exe
    return ""


# ─── Worker Engines ──────────────────────────────────────────────────────────

class EngineBase:
    MSG_LOG      = "log"
    MSG_PROGRESS = "progress"
    MSG_DONE     = "done"
    MSG_ERROR    = "error"

    def __init__(self, blender, q):
        self.blender = blender
        self.q = q
        self._proc = None
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()
        if self._proc:
            try: self._proc.terminate()
            except: pass

    def run(self):
        try:
            self._run()
        except Exception as e:
            self.q.put((self.MSG_ERROR, f"Exception: {e}"))

    def _run(self):
        raise NotImplementedError


class BatchEngine(EngineBase):
    def __init__(self, blender, model_folder, anim_folder, output_folder, q):
        super().__init__(blender, q)
        self.model = model_folder
        self.anim = anim_folder
        self.output = output_folder

    def _run(self):
        cmd = [self.blender, "--background", "--python", SCRIPT_BATCH, "--", self.model, self.anim, self.output]
        self.q.put((self.MSG_LOG, "Launching FBX Exporter..."))
        self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, creationflags=0x08000000)
        
        total_anims = sum(1 for f in os.listdir(self.anim) if f.lower().endswith('.nuanmb'))
        converted = 0
        
        for line in self._proc.stdout:
            if self._cancel.is_set(): break
            line = line.rstrip()
            if not line: continue
            
            if line.startswith("CONVERT:"):
                self.q.put((self.MSG_LOG, line))
                converted += 1
                if total_anims > 0: self.q.put((self.MSG_PROGRESS, converted / total_anims))
            elif line.startswith("OK:") or line.startswith("FAIL:") or line.startswith("ERROR:"):
                self.q.put((self.MSG_LOG, f"  {line}"))
            elif line.startswith("STEP:") or line.startswith("DONE:"):
                self.q.put((self.MSG_LOG, f"\n{line}"))

        self._proc.wait()
        if self._cancel.is_set(): self.q.put((self.MSG_DONE, "Cancelled"))
        elif self._proc.returncode != 0: self.q.put((self.MSG_ERROR, f"Blender error (code {self._proc.returncode})"))
        else:
            self.q.put((self.MSG_PROGRESS, 1.0))
            self.q.put((self.MSG_DONE, f"Complete! Output at: {self.output}"))


class UnityEngine(EngineBase):
    def __init__(self, blender, model_folder, anim_folder, output_folder, char_name, q):
        super().__init__(blender, q)
        self.model = model_folder
        self.anim = anim_folder
        self.output = output_folder
        self.name = char_name

    def _run(self):
        cmd = [self.blender, "--background", "--python", SCRIPT_UNITY, "--", self.model, self.anim, self.output, self.name]
        self.q.put((self.MSG_LOG, "Launching Unity Package Exporter..."))
        self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, creationflags=0x08000000)
        
        total_anims = sum(1 for f in os.listdir(self.anim) if f.lower().endswith('.nuanmb'))
        converted = 0
        
        for line in self._proc.stdout:
            if self._cancel.is_set(): break
            line = line.rstrip()
            if not line: continue
            
            if line.startswith("STEP:"): self.q.put((self.MSG_LOG, f"\n{line}"))
            elif line.startswith("OK:"): self.q.put((self.MSG_LOG, f"  ✓ {line[4:]}"))
            elif line.startswith("CONVERT:"):
                self.q.put((self.MSG_LOG, line.replace("CONVERT: ", "  ")))
                converted += 1
                if total_anims > 0: self.q.put((self.MSG_PROGRESS, converted / total_anims))
            elif line.startswith("TEX:"): self.q.put((self.MSG_LOG, f"  🖼 {line[5:]}"))
            elif line.startswith("FAIL") or line.startswith("ERROR"): self.q.put((self.MSG_LOG, f"  ✗ {line}"))
            elif line.startswith("DONE:"): self.q.put((self.MSG_LOG, f"\n✅ {line}"))
            elif line.startswith("SAVED:"): self.q.put((self.MSG_LOG, f"  ✓ {line}"))

        self._proc.wait()
        if self._cancel.is_set(): self.q.put((self.MSG_DONE, "Cancelled"))
        elif self._proc.returncode != 0: self.q.put((self.MSG_ERROR, f"Blender error (code {self._proc.returncode})"))
        else:
            self.q.put((self.MSG_PROGRESS, 1.0))
            self.q.put((self.MSG_DONE, f"Package created at: {self.output}"))


class PreviewEngine(EngineBase):
    def __init__(self, blender, model_folder, fbx_folder, output_blend, anims, q):
        super().__init__(blender, q)
        self.model = model_folder
        self.fbx = fbx_folder
        self.output = output_blend
        self.anims = anims

    def _run(self):
        cmd = [self.blender, "--background", "--python", SCRIPT_PREVIEW, "--", self.model, self.fbx, self.output] + self.anims
        self.q.put((self.MSG_LOG, "Launching Blend Generator..."))
        self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, creationflags=0x08000000)
        
        total_anims = len(self.anims)
        converted = 0
        
        for line in self._proc.stdout:
            if self._cancel.is_set(): break
            line = line.rstrip()
            if not line: continue
            
            if line.startswith("IMPORT_ANIM:"):
                self.q.put((self.MSG_LOG, line))
                converted += 1
                if total_anims > 0: self.q.put((self.MSG_PROGRESS, converted / total_anims))
            elif line.startswith("OK:") or line.startswith("FAIL:") or line.startswith("ERROR:"):
                self.q.put((self.MSG_LOG, f"  {line}"))
            elif line.startswith("STEP:") or line.startswith("DONE:"):
                self.q.put((self.MSG_LOG, f"\n{line}"))

        self._proc.wait()
        if self._cancel.is_set(): self.q.put((self.MSG_DONE, "Cancelled"))
        elif self._proc.returncode != 0: self.q.put((self.MSG_ERROR, f"Blender error (code {self._proc.returncode})"))
        else:
            self.q.put((self.MSG_PROGRESS, 1.0))
            self.q.put((self.MSG_DONE, f"Success! Blend file at: {self.output}"))


# ─── Main GUI ────────────────────────────────────────────────────────────────

class SmashStudioApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title(f"🦊 {APP_NAME}")
        self.geometry("860x780")
        self.minsize(800, 700)
        self.configure(fg_color=CLR_BG)
        ctk.set_appearance_mode("dark")

        self.cfg = self._load_config()
        self.blender_var = tk.StringVar(value=self.cfg.get("blender_path", find_blender()))
        
        # Shared worker state
        self._q = queue.Queue()
        self._worker = None
        self._engine = None

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _load_config(self):
        if os.path.isfile(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r") as f: return json.load(f)
            except: pass
        return {}

    def _save_config(self, d):
        self.cfg.update(d)
        try:
            with open(CONFIG_FILE, "w") as f: json.dump(self.cfg, f, indent=2)
        except: pass

    def _build_ui(self):
        # Header
        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.pack(fill="x", padx=24, pady=(18, 10))
        ctk.CTkLabel(hdr, text=f"🦊 {APP_NAME}", font=ctk.CTkFont(size=24, weight="bold"), text_color=CLR_TEXT).pack(side="left")
        
        # Global Blender Path
        b_frame = ctk.CTkFrame(hdr, fg_color="transparent")
        b_frame.pack(side="right")
        ctk.CTkLabel(b_frame, text="Blender EXE:", font=ctk.CTkFont(size=12, weight="bold"), text_color=CLR_TEXT_DIM).pack(side="left", padx=(0, 8))
        ctk.CTkEntry(b_frame, textvariable=self.blender_var, width=180, height=28, fg_color=CLR_LOG_BG, text_color=CLR_TEXT, border_color=CLR_BORDER).pack(side="left")
        ctk.CTkButton(b_frame, text="Browse", width=60, height=28, fg_color=CLR_ACCENT, hover_color=CLR_ACCENT_HOVER, command=self._pick_blender).pack(side="left", padx=(8, 0))

        # Tabs
        self.tabs = ctk.CTkTabview(self, fg_color=CLR_CARD, segmented_button_selected_color=CLR_ACCENT, segmented_button_selected_hover_color=CLR_ACCENT_HOVER, corner_radius=12)
        self.tabs.pack(fill="x", padx=24, pady=0)
        
        self.tab_batch = self.tabs.add("🎮 FBX Batch Exporter")
        self.tab_unity = self.tabs.add("📦 Unity Package Exporter")
        self.tab_prev  = self.tabs.add("🎬 Animation Previewer")
        
        self._build_batch_tab(self.tab_batch)
        self._build_unity_tab(self.tab_unity)
        self._build_prev_tab(self.tab_prev)

        # Global Progress & Log
        self.progress = ctk.CTkProgressBar(self, progress_color=CLR_ACCENT, fg_color=CLR_CARD, corner_radius=6, height=8)
        self.progress.pack(fill="x", padx=24, pady=(15, 0))
        self.progress.set(0)

        log_hdr = ctk.CTkFrame(self, fg_color="transparent")
        log_hdr.pack(fill="x", padx=24, pady=(10, 0))
        ctk.CTkLabel(log_hdr, text="Log", font=ctk.CTkFont(size=13, weight="bold"), text_color=CLR_TEXT_DIM).pack(side="left")
        ctk.CTkButton(log_hdr, text="Clear", font=ctk.CTkFont(size=11), fg_color=CLR_CARD, hover_color="#333346", width=55, height=24, command=self._clear_log).pack(side="right")

        self.log = ctk.CTkTextbox(self, fg_color=CLR_LOG_BG, text_color=CLR_TEXT, font=ctk.CTkFont(family="Consolas", size=12), corner_radius=10, border_color=CLR_BORDER, border_width=1, state="disabled", wrap="word")
        self.log.pack(fill="both", expand=True, padx=24, pady=(4, 18))

    # --- UI Helpers ---
    def _row(self, parent, label, var, cmd, row):
        parent.columnconfigure(1, weight=1)
        ctk.CTkLabel(parent, text=label, font=ctk.CTkFont(size=12, weight="bold"), text_color=CLR_TEXT_DIM, width=150, anchor="w").grid(row=row, column=0, padx=(14, 4), pady=(8, 4), sticky="w")
        ctk.CTkEntry(parent, textvariable=var, font=ctk.CTkFont(size=12), fg_color=CLR_LOG_BG, text_color=CLR_TEXT, border_color=CLR_BORDER, corner_radius=8, height=32).grid(row=row, column=1, padx=(0, 4), pady=(8, 4), sticky="ew")
        ctk.CTkButton(parent, text="Browse", font=ctk.CTkFont(size=11), fg_color=CLR_ACCENT, hover_color=CLR_ACCENT_HOVER, corner_radius=8, width=70, height=32, command=cmd).grid(row=row, column=2, padx=(4, 14), pady=(8, 4))
        if var: var.trace_add("write", lambda *_: self._save_all_configs())

    def _pick_blender(self):
        p = filedialog.askopenfilename(filetypes=[("Blender", "blender.exe")])
        if p: self.blender_var.set(p)

    def _pick_dir(self, var, title):
        p = filedialog.askdirectory(title=title)
        if p: var.set(p)

    def _pick_file(self, var, title, ext):
        p = filedialog.asksaveasfilename(title=title, defaultextension=ext[1], filetypes=[ext])
        if p: var.set(p)

    def _save_all_configs(self):
        self._save_config({
            "blender_path": self.blender_var.get().strip(),
            "batch_model": self.b_model_var.get().strip(),
            "batch_anim":  self.b_anim_var.get().strip(),
            "batch_out":   self.b_out_var.get().strip(),
            "unity_model": self.u_model_var.get().strip(),
            "unity_anim":  self.u_anim_var.get().strip(),
            "unity_out":   self.u_out_var.get().strip(),
            "unity_name":  self.u_name_var.get().strip(),
            "prev_model":  self.p_model_var.get().strip(),
            "prev_fbx":    self.p_fbx_var.get().strip(),
            "prev_out":    self.p_out_var.get().strip(),
        })

    # --- Batch Tab ---
    def _build_batch_tab(self, parent):
        self.b_model_var = tk.StringVar(value=self.cfg.get("batch_model", ""))
        self.b_anim_var  = tk.StringVar(value=self.cfg.get("batch_anim", ""))
        self.b_out_var   = tk.StringVar(value=self.cfg.get("batch_out", ""))

        paths = ctk.CTkFrame(parent, fg_color="transparent")
        paths.pack(fill="x", pady=5)
        self._row(paths, "Model (.numdlb)", self.b_model_var, lambda: self._pick_dir(self.b_model_var, "Model Folder"), 0)
        self._row(paths, "Animations (.nuanmb)", self.b_anim_var, lambda: self._pick_dir(self.b_anim_var, "Anims Folder"), 1)
        self._row(paths, "Output Folder", self.b_out_var, lambda: self._pick_dir(self.b_out_var, "Output Folder"), 2)

        act = ctk.CTkFrame(parent, fg_color="transparent")
        act.pack(fill="x", pady=10, padx=14)
        self.b_run_btn = ctk.CTkButton(act, text="▶ Run Batch Export", font=ctk.CTkFont(size=14, weight="bold"), height=40, command=self._run_batch)
        self.b_run_btn.pack(side="left")
        self.b_cancel_btn = ctk.CTkButton(act, text="✕ Cancel", font=ctk.CTkFont(size=13), fg_color=CLR_ERROR, hover_color="#d93a5c", height=40, state="disabled", command=self._cancel)
        self.b_cancel_btn.pack(side="left", padx=10)

    # --- Unity Tab ---
    def _build_unity_tab(self, parent):
        self.u_model_var = tk.StringVar(value=self.cfg.get("unity_model", ""))
        self.u_anim_var  = tk.StringVar(value=self.cfg.get("unity_anim", ""))
        self.u_out_var   = tk.StringVar(value=self.cfg.get("unity_out", ""))
        self.u_name_var  = tk.StringVar(value=self.cfg.get("unity_name", "Character"))

        paths = ctk.CTkFrame(parent, fg_color="transparent")
        paths.pack(fill="x", pady=5)
        self._row(paths, "Model (.numdlb)", self.u_model_var, lambda: self._pick_unity_model(), 0)
        self._row(paths, "Animations (.nuanmb)", self.u_anim_var, lambda: self._pick_dir(self.u_anim_var, "Anims Folder"), 1)
        self._row(paths, "Output Folder", self.u_out_var, lambda: self._pick_dir(self.u_out_var, "Output Folder"), 2)

        nm = ctk.CTkFrame(parent, fg_color="transparent")
        nm.pack(fill="x", padx=14, pady=5)
        ctk.CTkLabel(nm, text="Package Name:", font=ctk.CTkFont(size=12, weight="bold"), text_color=CLR_TEXT_DIM, width=150, anchor="w").pack(side="left")
        ctk.CTkEntry(nm, textvariable=self.u_name_var, height=32, corner_radius=8, fg_color=CLR_LOG_BG, border_color=CLR_BORDER).pack(side="left", fill="x", expand=True, padx=(0, 84))

        act = ctk.CTkFrame(parent, fg_color="transparent")
        act.pack(fill="x", pady=10, padx=14)
        self.u_run_btn = ctk.CTkButton(act, text="▶ Build Unity Package", font=ctk.CTkFont(size=14, weight="bold"), height=40, command=self._run_unity)
        self.u_run_btn.pack(side="left")
        self.u_cancel_btn = ctk.CTkButton(act, text="✕ Cancel", font=ctk.CTkFont(size=13), fg_color=CLR_ERROR, hover_color="#d93a5c", height=40, state="disabled", command=self._cancel)
        self.u_cancel_btn.pack(side="left", padx=10)

    def _pick_unity_model(self):
        p = filedialog.askdirectory(title="Model Folder")
        if p:
            self.u_model_var.set(p)
            parts = p.replace("\\", "/").split("/")
            for i, part in enumerate(parts):
                if part == "fighter" and i + 1 < len(parts):
                    self.u_name_var.set(parts[i + 1].title())
                    break

    # --- Preview Tab ---
    def _build_prev_tab(self, parent):
        self.p_model_var = tk.StringVar(value=self.cfg.get("prev_model", ""))
        self.p_fbx_var   = tk.StringVar(value=self.cfg.get("prev_fbx", ""))
        self.p_out_var   = tk.StringVar(value=self.cfg.get("prev_out", ""))

        paths = ctk.CTkFrame(parent, fg_color="transparent")
        paths.pack(fill="x", pady=5)
        self._row(paths, "Model (.numdlb)", self.p_model_var, lambda: self._pick_dir(self.p_model_var, "Model Folder"), 0)
        self._row(paths, "FBX Animations", self.p_fbx_var, lambda: self._pick_prev_fbx(), 1)
        self._row(paths, "Output .blend", self.p_out_var, lambda: self._pick_file(self.p_out_var, "Save Blend", ("Blender", "*.blend")), 2)

        self.p_fbx_var.trace_add("write", lambda *_: self._refresh_prev_list())

        # Checklist
        chk_frame = ctk.CTkFrame(parent, fg_color=CLR_LOG_BG, corner_radius=8, border_width=1, border_color=CLR_BORDER)
        chk_frame.pack(fill="both", expand=True, padx=14, pady=5)
        
        c_hdr = ctk.CTkFrame(chk_frame, fg_color="transparent")
        c_hdr.pack(fill="x", padx=10, pady=(10, 5))
        ctk.CTkLabel(c_hdr, text="Animations to Include:", font=ctk.CTkFont(size=12, weight="bold")).pack(side="left")
        ctk.CTkButton(c_hdr, text="All", width=40, height=24, command=lambda: self._set_all_prev(True)).pack(side="right")
        ctk.CTkButton(c_hdr, text="None", width=40, height=24, command=lambda: self._set_all_prev(False)).pack(side="right", padx=5)

        self.p_scroll = ctk.CTkScrollableFrame(chk_frame, fg_color="transparent")
        self.p_scroll.pack(fill="both", expand=True, padx=5, pady=5)
        
        self.p_chks = {}
        
        act = ctk.CTkFrame(parent, fg_color="transparent")
        act.pack(fill="x", pady=10, padx=14)
        self.p_run_btn = ctk.CTkButton(act, text="▶ Generate Preview Blend", font=ctk.CTkFont(size=14, weight="bold"), height=40, command=self._run_prev)
        self.p_run_btn.pack(side="left")
        self.p_cancel_btn = ctk.CTkButton(act, text="✕ Cancel", font=ctk.CTkFont(size=13), fg_color=CLR_ERROR, hover_color="#d93a5c", height=40, state="disabled", command=self._cancel)
        self.p_cancel_btn.pack(side="left", padx=10)
        self.p_open_btn = ctk.CTkButton(act, text="📂 Open in Blender", font=ctk.CTkFont(size=13), fg_color="#333346", hover_color="#444458", height=40, command=self._open_prev)
        self.p_open_btn.pack(side="right")

        self.after(500, self._refresh_prev_list)

    def _pick_prev_fbx(self):
        p = filedialog.askdirectory(title="FBX Folder")
        if p:
            self.p_fbx_var.set(p)
            self._refresh_prev_list()

    def _refresh_prev_list(self):
        for w in self.p_scroll.winfo_children(): w.destroy()
        self.p_chks.clear()
        
        d = self.p_fbx_var.get().strip()
        if not d or not os.path.isdir(d):
            ctk.CTkLabel(self.p_scroll, text="No folder selected", text_color=CLR_TEXT_DIM).pack(pady=20)
            return

        fbxs = sorted(f for f in os.listdir(d) if f.lower().endswith('.fbx') and f.lower() != 'model.fbx')
        if not fbxs:
            ctk.CTkLabel(self.p_scroll, text="No .fbx files found", text_color=CLR_TEXT_DIM).pack(pady=20)
            return

        for f in fbxs:
            v = tk.BooleanVar(value=True)
            chk = ctk.CTkCheckBox(self.p_scroll, text=f, variable=v, font=ctk.CTkFont(size=12), fg_color=CLR_ACCENT)
            chk.pack(anchor="w", pady=2, padx=5)
            self.p_chks[f] = v

    def _set_all_prev(self, state):
        for v in self.p_chks.values(): v.set(state)

    def _open_prev(self):
        o = self.p_out_var.get().strip()
        if o and os.path.isfile(o): os.startfile(o)

    # --- Execution Logic ---
    def _run_batch(self):
        b = self.blender_var.get()
        if not b or not os.path.isfile(b): return messagebox.showwarning("Error", "Invalid Blender path")
        if not self.b_model_var.get(): return messagebox.showwarning("Error", "Select Model folder")
        if not self.b_anim_var.get(): return messagebox.showwarning("Error", "Select Animation folder")
        if not self.b_out_var.get(): return messagebox.showwarning("Error", "Select Output folder")
        
        self.tabs.set("🎮 FBX Batch Exporter")
        self._set_running(True)
        self._engine = BatchEngine(b, self.b_model_var.get(), self.b_anim_var.get(), self.b_out_var.get(), self._q)
        self._start_engine()

    def _run_unity(self):
        b = self.blender_var.get()
        if not b or not os.path.isfile(b): return messagebox.showwarning("Error", "Invalid Blender path")
        if not self.u_model_var.get(): return messagebox.showwarning("Error", "Select Model folder")
        if not self.u_anim_var.get(): return messagebox.showwarning("Error", "Select Animation folder")
        if not self.u_out_var.get(): return messagebox.showwarning("Error", "Select Output folder")
        
        self.tabs.set("📦 Unity Package Exporter")
        self._set_running(True)
        self._engine = UnityEngine(b, self.u_model_var.get(), self.u_anim_var.get(), self.u_out_var.get(), self.u_name_var.get() or "Character", self._q)
        self._start_engine()

    def _run_prev(self):
        b = self.blender_var.get()
        if not b or not os.path.isfile(b): return messagebox.showwarning("Error", "Invalid Blender path")
        if not self.p_model_var.get(): return messagebox.showwarning("Error", "Select Model folder")
        if not self.p_fbx_var.get(): return messagebox.showwarning("Error", "Select FBX folder")
        if not self.p_out_var.get(): return messagebox.showwarning("Error", "Select Output file")
        
        anims = [f for f, v in self.p_chks.items() if v.get()]
        if not anims: return messagebox.showwarning("Error", "Select at least one animation")

        self.tabs.set("🎬 Animation Previewer")
        self._set_running(True)
        self._engine = PreviewEngine(b, self.p_model_var.get(), self.p_fbx_var.get(), self.p_out_var.get(), anims, self._q)
        self._start_engine()

    def _start_engine(self):
        self._save_all_configs()
        self.progress.set(0)
        self._clear_log()
        self._worker = threading.Thread(target=self._engine.run, daemon=True)
        self._worker.start()
        self._poll()

    def _cancel(self):
        if self._engine: self._engine.cancel()

    def _poll(self):
        try:
            while True:
                t, p = self._q.get_nowait()
                if t == EngineBase.MSG_LOG: self._log_msg(p)
                elif t == EngineBase.MSG_PROGRESS: self.progress.set(p)
                elif t == EngineBase.MSG_DONE:
                    self._log_msg(f"\n✅ {p}")
                    self.progress.set(1)
                    self._set_running(False)
                    return
                elif t == EngineBase.MSG_ERROR:
                    self._log_msg(f"\n❌ {p}")
                    self._set_running(False)
                    return
        except queue.Empty: pass

        if self._worker and self._worker.is_alive():
            self.after(80, self._poll)
        else:
            self._set_running(False)

    def _set_running(self, r):
        # Disable/Enable appropriate buttons
        for btn in [self.b_run_btn, self.u_run_btn, self.p_run_btn, self.p_open_btn]:
            btn.configure(state="disabled" if r else "normal")
        for btn in [self.b_cancel_btn, self.u_cancel_btn, self.p_cancel_btn]:
            btn.configure(state="normal" if r else "disabled")

    def _log_msg(self, t):
        self.log.configure(state="normal")
        self.log.insert("end", t + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _on_close(self):
        self._save_all_configs()
        self._cancel()
        self.destroy()

if __name__ == "__main__":
    SmashStudioApp().mainloop()
