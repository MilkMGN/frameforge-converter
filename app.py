"""FrameForge desktop interface."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from engine import BUILTINS, CODECS, SPEEDS, Profile, config_dir, load_settings, save_settings, find_tools, output_path, convert

@dataclass
class Job:
    source: Path
    profile: Profile
    target: Path
    status: str = "Queued"
    progress: float = 0
    speed: str = ""

class App:
    def __init__(self, root):
        self.root = root
        root.title("FrameForge • Video Converter")
        root.geometry("1140x700")
        root.minsize(850, 580)
        self.jobs = {}
        self.next_id = 0
        self.active = None
        self.running = False
        self.closing = False
        self.cancel = threading.Event()
        self.events = queue.Queue()
        self.settings_path = config_dir() / "settings.json"
        settings = load_settings(self.settings_path)
        self.custom = settings.get("presets", {})
        self.binary = tk.StringVar(value=settings.get("ffmpeg", ""))
        self.folder = tk.StringVar(value=settings.get("output", ""))
        self.profile_name = tk.StringVar(value=next(iter(BUILTINS)))
        self.codec = tk.StringVar()
        self.mode = tk.StringVar()
        self.crf = tk.IntVar(value=18)
        self.speed = tk.StringVar()
        self.message = tk.StringVar(value="Ready • Original files are never overwritten")
        self.active_text = tk.StringVar(value="No active job")
        self.progress = tk.DoubleVar(value=0)
        self.build()
        self.load_profile()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)

    def build(self):
        style = ttk.Style()
        style.theme_use("clam")
        bg, panel, fg, accent = "#171c25", "#242c38", "#eef2f8", "#7cd7bc"
        self.root.configure(bg=bg)
        style.configure(".", background=bg, foreground=fg, fieldbackground=panel, font=("TkDefaultFont", 10))
        style.configure("TButton", padding=7, background=panel, foreground=fg)
        style.map("TButton", background=[("active","#38475a")])
        style.configure("Accent.TButton", background="#2b705f", foreground="#ffffff", font=("TkDefaultFont", 10, "bold"))
        style.configure("TCombobox", fieldbackground=panel, foreground=fg, arrowcolor=fg)
        style.map("TCombobox", fieldbackground=[("readonly",panel)], foreground=[("readonly",fg)])
        style.configure("TEntry", fieldbackground=panel, foreground=fg)
        style.configure("Treeview", background=panel, fieldbackground=panel, foreground=fg, rowheight=29)
        style.configure("Treeview.Heading", background=bg, foreground=fg)
        style.map("Treeview", background=[("selected","#376c81")])
        style.configure("Horizontal.TProgressbar", troughcolor=panel, background=accent)
        style.configure("Title.TLabel", font=("TkDefaultFont", 22, "bold"), foreground=accent)
        style.configure("Muted.TLabel", foreground="#b3bdcc")
        outer = ttk.Frame(self.root, padding=18)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="FrameForge", style="Title.TLabel").pack(anchor="w")
        ttk.Label(outer, text="LOCAL VIDEO CONVERSION  /  QUEUE  /  QUALITY PROFILES", style="Muted.TLabel").pack(anchor="w", pady=(0,15))
        config = ttk.LabelFrame(outer, text=" Compression & quality ", padding=10)
        config.pack(fill="x")
        ttk.Label(config, text="Quality profile").grid(row=0,column=0,sticky="w")
        self.profile_box = ttk.Combobox(config, textvariable=self.profile_name, state="readonly", width=32, values=list(BUILTINS)+list(self.custom))
        self.profile_box.grid(row=1,column=0,sticky="ew",padx=(0,8))
        self.profile_box.bind("<<ComboboxSelected>>", lambda _:self.load_profile())
        for col, label, var, values, width in [
            (1,"Codec",self.codec,list(CODECS),18),
            (2,"Mode",self.mode,["Lossless","CRF"],11),
            (4,"Encoder speed",self.speed,SPEEDS,12)]:
            ttk.Label(config,text=label).grid(row=0,column=col,sticky="w")
            box=ttk.Combobox(config,textvariable=var,state="readonly",values=values,width=width)
            box.grid(row=1,column=col,sticky="ew",padx=(0,8))
            box.bind("<<ComboboxSelected>>",lambda _:self.quality_changed())
        ttk.Label(config,text="CRF (0–51)").grid(row=0,column=3,sticky="w")
        self.crf_spin = ttk.Spinbox(config, from_=0,to=51,textvariable=self.crf,width=8,command=self.quality_changed)
        self.crf_spin.grid(row=1,column=3,padx=(0,8))
        ttk.Button(config,text="Save preset",command=self.save_preset).grid(row=1,column=5,sticky="ew",padx=(0,5))
        ttk.Button(config,text="Delete preset",command=self.delete_preset).grid(row=1,column=6,sticky="ew")
        config.columnconfigure(0,weight=1)
        self.hint = ttk.Label(config,style="Muted.TLabel")
        self.hint.grid(row=2,column=0,columnspan=7,sticky="w",pady=(8,0))
        tools = ttk.Frame(outer)
        tools.pack(fill="x",pady=10)
        for text, command in [("Add files",self.add_files),("Apply settings to selected",self.apply_profile),
                              ("Move up",lambda:self.move(-1)),("Move down",lambda:self.move(1)),
                              ("Remove",self.remove),("Retry failed",self.retry)]:
            ttk.Button(tools,text=text,command=command).pack(side="left",padx=(0,5))
        ttk.Button(tools,text="Settings…",command=self.settings).pack(side="right")
        table = ttk.Frame(outer)
        table.pack(fill="both",expand=True)
        cols = ("file","profile","status","progress","speed")
        self.tree = ttk.Treeview(table, columns=cols,show="headings",selectmode="extended")
        for col,title,width in zip(cols,("File","Quality settings","Status","Progress","Speed"),(310,280,110,88,88)):
            self.tree.heading(col,text=title)
            self.tree.column(col,width=width,minwidth=70,stretch=col in ("file","profile"))
        sb = ttk.Scrollbar(table,orient="vertical",command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left",fill="both",expand=True)
        sb.pack(side="right",fill="y")
        self.tree.bind("<Double-1>",lambda _:self.details())
        ttk.Label(outer,textvariable=self.active_text,style="Muted.TLabel").pack(anchor="w",pady=(12,4))
        ttk.Progressbar(outer,variable=self.progress,maximum=100).pack(fill="x")
        actions = ttk.Frame(outer)
        actions.pack(fill="x",pady=8)
        ttk.Button(actions,text="▶ Start / resume queue",style="Accent.TButton",command=self.start).pack(side="left")
        ttk.Button(actions,text="Pause after current",command=self.pause).pack(side="left",padx=5)
        ttk.Button(actions,text="Cancel active",command=self.stop).pack(side="left")
        ttk.Label(actions,textvariable=self.message,style="Muted.TLabel").pack(side="right")
        self.log = tk.Text(outer,height=6,background=panel,foreground=fg,insertbackground=fg,wrap="word",font=("TkFixedFont",9),state="disabled",relief="flat")
        self.log.pack(fill="x")

    def current(self):
        return Profile(self.codec.get(),self.mode.get(),self.crf.get(),self.speed.get())

    def load_profile(self):
        profile = (BUILTINS | self.custom).get(self.profile_name.get(),Profile())
        self.codec.set(profile.codec)
        self.mode.set(profile.mode)
        self.crf.set(profile.crf)
        self.speed.set(profile.speed)
        self.quality_changed()

    def quality_changed(self):
        lossless = self.mode.get() == "Lossless"
        copy = self.codec.get() == "Copy / remux"
        self.crf_spin.configure(state="disabled" if lossless or copy else "normal")
        self.hint.configure(text=("Stream copy — keeps the original compressed video, audio and subtitles." if copy else
            "Mathematically lossless decoded frames • may be much larger than the remux; HDR metadata is not guaranteed." if lossless else
            "Lower CRF means higher quality and larger files. CRF is lossy; encoder speed affects compression."))

    def persist(self):
        try:
            save_settings(self.settings_path,self.custom,self.binary.get(),self.folder.get())
            return True
        except OSError as e:
            messagebox.showerror("Settings couldn't be saved",str(e))
            return False

    def save_preset(self):
        try:
            profile=self.current()
        except (ValueError,tk.TclError) as e:
            messagebox.showerror("Invalid quality settings",str(e)); return
        name=simpledialog.askstring("Save quality profile","Profile name:",parent=self.root)
        if not name or not name.strip(): return
        name=name.strip()
        if name in BUILTINS:
            messagebox.showerror("Reserved name","Choose a different name."); return
        if name in self.custom and not messagebox.askyesno("Replace preset?",f"Replace {name}?"): return
        self.custom[name]=profile
        self.persist()
        self.profile_box.configure(values=list(BUILTINS)+list(self.custom))
        self.profile_name.set(name)

    def delete_preset(self):
        name=self.profile_name.get()
        if name in self.custom and messagebox.askyesno("Delete profile?",f"Delete {name}? Existing queue jobs are unchanged."):
            del self.custom[name]
            self.persist()
            self.profile_box.configure(values=list(BUILTINS)+list(self.custom))
            self.profile_name.set(next(iter(BUILTINS)))
            self.load_profile()

    def settings(self):
        w=tk.Toplevel(self.root); w.title("Settings"); w.transient(self.root)
        w.columnconfigure(0,weight=1)
        ttk.Label(w,text="FFmpeg executable (blank = PATH)").grid(row=0,column=0,sticky="w",padx=12,pady=(12,0))
        ttk.Entry(w,textvariable=self.binary,width=60).grid(row=1,column=0,padx=12,pady=4)
        def pick_binary():
            name=filedialog.askopenfilename(parent=w,title="Select FFmpeg executable")
            if name:self.binary.set(name)
        ttk.Button(w,text="Browse…",command=pick_binary).grid(row=1,column=1,padx=12)
        ttk.Label(w,text="Default output folder (blank = alongside input)").grid(row=2,column=0,sticky="w",padx=12)
        ttk.Entry(w,textvariable=self.folder,width=60).grid(row=3,column=0,padx=12,pady=4)
        def pick_folder():
            name=filedialog.askdirectory(parent=w)
            if name:self.folder.set(name)
        ttk.Button(w,text="Browse…",command=pick_folder).grid(row=3,column=1,padx=12)
        def verify():
            try: messagebox.showinfo("FFmpeg found","\n".join(find_tools(self.binary.get())),parent=w)
            except OSError as e:messagebox.showerror("FFmpeg unavailable",str(e),parent=w)
        ttk.Button(w,text="Check FFmpeg",command=verify).grid(row=4,column=0,sticky="w",padx=12,pady=12)
        ttk.Button(w,text="Save & close",command=lambda:w.destroy() if self.persist() else None).grid(row=4,column=1,padx=12)
        w.grab_set()

    def add_files(self):
        try:profile=self.current()
        except (ValueError,tk.TclError) as e:
            messagebox.showerror("Invalid settings",str(e));return
        files=filedialog.askopenfilenames(title="Add video files",filetypes=[("Video","*.mkv *.mp4 *.mov *.avi *.m2ts *.webm *.ts"),("All files","*")])
        for file in files: self.add_job(Path(file),profile)

    def add_job(self,source,profile):
        target=output_path(source,profile,self.folder.get() or None)
        if any(j.target==target and j.status not in ("Failed","Cancelled") for j in self.jobs.values()):
            self.log_line("Skipped duplicate output: "+str(target)); return
        self.next_id+=1
        ident=str(self.next_id)
        self.jobs[ident]=Job(source,profile,target)
        self.tree.insert("","end",iid=ident)
        self.refresh(ident)
        return ident

    def refresh(self,ident):
        j=self.jobs[ident]
        p=j.profile
        quality="Copy" if p.codec=="Copy / remux" else f"{p.codec.split('/')[-1].strip()} • {p.mode if p.mode=='Lossless' else 'CRF '+str(p.crf)} • {p.speed}"
        self.tree.item(ident,values=(j.source.name,quality,j.status,f"{j.progress:.1f}%",j.speed))

    def apply_profile(self):
        try:profile=self.current()
        except (ValueError,tk.TclError) as e:
            messagebox.showerror("Invalid settings",str(e));return
        for ident in self.tree.selection():
            j=self.jobs[ident]
            if j.status=="Queued":
                target=output_path(j.source,profile,self.folder.get() or None)
                if any(i!=ident and x.target==target and x.status not in ("Failed","Cancelled") for i,x in self.jobs.items()):
                    self.log_line("Skipped duplicate output: "+str(target));continue
                j.profile,j.target=profile,target
                self.refresh(ident)

    def move(self,offset):
        selected=list(self.tree.selection())
        if offset>0:selected.reverse()
        for ident in selected:
            if self.jobs[ident].status=="Queued":
                self.tree.move(ident,"",max(0,self.tree.index(ident)+offset))

    def remove(self):
        for ident in self.tree.selection():
            if ident!=self.active:
                self.tree.delete(ident);del self.jobs[ident]

    def retry(self):
        for ident in self.tree.selection():
            j=self.jobs[ident]
            if j.status in ("Cancelled","Failed"):
                j.status,j.progress,j.speed="Queued",0,"";self.refresh(ident)

    def details(self):
        selection=self.tree.selection()
        if selection:
            j=self.jobs[selection[0]]
            messagebox.showinfo("Queue item",f"Input:\n{j.source}\n\nOutput:\n{j.target}\n\n{j.profile}")

    def log_line(self,line):
        self.log.configure(state="normal")
        self.log.insert("end",line+"\n")
        if int(self.log.index("end-1c").split(".")[0])>700:self.log.delete("1.0","101.0")
        self.log.see("end");self.log.configure(state="disabled")

    def start(self):
        if self.closing:return
        try:find_tools(self.binary.get())
        except OSError as e:
            messagebox.showerror("FFmpeg missing",str(e));return
        self.running=True
        self.run_next()

    def pause(self):
        self.running=False
        self.message.set("Queue paused after active job" if self.active else "Queue paused")

    def stop(self):
        self.running=False
        if self.active:
            self.cancel.set()
            self.message.set("Cancelling active job…")

    def run_next(self):
        if not self.running or self.active or self.closing:return
        ident=next((i for i in self.tree.get_children() if self.jobs[i].status=="Queued"),None)
        if ident is None:
            self.running=False;self.message.set("Queue finished")
            return
        try:ffmpeg,probe=find_tools(self.binary.get())
        except OSError as e:
            self.running=False;self.message.set(str(e));return
        j=self.jobs[ident];self.active=ident;self.cancel=threading.Event()
        j.status,j.progress,j.speed="Encoding",0,""
        self.refresh(ident);self.progress.set(0);self.active_text.set(j.source.name)
        self.message.set("Encoding…");self.log_line(f"Encoding {j.source} → {j.target}")
        def worker():
            try:
                ok=convert(ffmpeg,probe,j.source,j.target,j.profile,self.cancel,
                    lambda p,s:self.events.put(("progress",ident,p,s)),
                    lambda line:self.events.put(("log",ident,line)))
                self.events.put(("done",ident,"Complete" if ok else "Cancelled",""))
            except Exception as e:
                self.events.put(("done",ident,"Failed",str(e)))
        threading.Thread(target=worker,daemon=True).start()

    def poll(self):
        for _ in range(200):
            try:event=self.events.get_nowait()
            except queue.Empty:break
            kind,ident,*data=event
            if kind=="log":self.log_line(data[0]);continue
            j=self.jobs.get(ident)
            if j is None:continue
            if kind=="progress":
                j.progress,j.speed=data;self.progress.set(j.progress);self.refresh(ident)
            else:
                j.status,error=data
                if j.status=="Complete":j.progress=100
                self.refresh(ident);self.active=None
                self.message.set(j.status)
                self.active_text.set("No active job")
                if error:self.log_line(error)
                if self.closing:self.root.destroy();return
                self.run_next()
        self.root.after(100,self.poll)

    def close(self):
        if self.active:
            if not messagebox.askyesno("Cancel conversion?","Cancel the active conversion and close? The original file stays unchanged."):return
            self.closing=True;self.stop();return
        self.root.destroy()

def main():
    root=tk.Tk()
    App(root)
    if "--smoke-test" in sys.argv:
        root.update_idletasks()
        root.destroy()
        return
    root.mainloop()
if __name__=="__main__":
    main()
