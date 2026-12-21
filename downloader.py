import os
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import yt_dlp


# ---------- تاكيد مكتبة ffmpeg ----------
def find_ffmpeg_dir():
    """Look for ffmpeg.exe inside the packaged app, or next to the script/exe.
    If not found, return None and yt-dlp will try the system PATH."""
    candidates = []
    if hasattr(sys, "_MEIPASS"):  # inside a PyInstaller app
        candidates.append(sys._MEIPASS)
    candidates.append(os.path.dirname(os.path.abspath(sys.argv[0])))
    for folder in candidates:
        if os.path.exists(os.path.join(folder, "ffmpeg.exe")) or os.path.exists(
            os.path.join(folder, "ffmpeg")
        ):
            return folder
    return None


# ---------- اختيار الجودة ----------
QUALITIES = {
    "Best quality": None,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
    "360p": 360,
}


def build_format(max_height):
    h = f"[height<={max_height}]" if max_height else ""
    # video + audio merged into one file (prefers mp4-friendly streams)
    return f"bv*{h}[ext=mp4]+ba[ext=m4a]/bv*{h}+ba/b{h}"


# ---------- silent logger (needed when running without a console) ----------
class QuietLogger:
    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        pass


# ---------- the app ----------
class App:
    def __init__(self, root):
        self.root = root
        self.root.title("Video Downloader")
        self.root.geometry("520x330")
        self.root.resizable(False, False)

        self.events = queue.Queue()  # messages from the download thread
        self.mode = tk.StringVar(value="video")
        self.quality = tk.StringVar(value="Best quality")
        self.folder = tk.StringVar(value=os.path.join(os.path.expanduser("~"), "Downloads"))

        pad = {"padx": 12, "pady": 6}

        ttk.Label(root, text="Video URL:").grid(row=0, column=0, sticky="w", **pad)
        self.url_entry = ttk.Entry(root, width=48)
        self.url_entry.grid(row=0, column=1, columnspan=2, sticky="we", **pad)

        ttk.Label(root, text="Type:").grid(row=1, column=0, sticky="w", **pad)
        type_frame = ttk.Frame(root)
        type_frame.grid(row=1, column=1, columnspan=2, sticky="w", **pad)
        ttk.Radiobutton(
            type_frame, text="Video + Audio", variable=self.mode, value="video",
            command=self.on_mode_change,
        ).pack(side="left", padx=(0, 12))
        ttk.Radiobutton(
            type_frame, text="Audio only (MP3)", variable=self.mode, value="audio",
            command=self.on_mode_change,
        ).pack(side="left")

        ttk.Label(root, text="Quality:").grid(row=2, column=0, sticky="w", **pad)
        self.quality_box = ttk.Combobox(
            root, textvariable=self.quality, values=list(QUALITIES), state="readonly", width=20
        )
        self.quality_box.grid(row=2, column=1, sticky="w", **pad)

        ttk.Label(root, text="Save to:").grid(row=3, column=0, sticky="w", **pad)
        ttk.Entry(root, textvariable=self.folder, width=36, state="readonly").grid(
            row=3, column=1, sticky="we", **pad
        )
        ttk.Button(root, text="Browse", command=self.choose_folder).grid(row=3, column=2, **pad)

        self.button = ttk.Button(root, text="Download", command=self.start_download)
        self.button.grid(row=4, column=0, columnspan=3, pady=14)

        self.progress = ttk.Progressbar(root, length=480, maximum=100)
        self.progress.grid(row=5, column=0, columnspan=3, padx=12)

        self.status = ttk.Label(root, text="Ready")
        self.status.grid(row=6, column=0, columnspan=3, pady=8)

        self.root.after(100, self.process_events)

    # --- UI helpers ---
    def on_mode_change(self):
        state = "disabled" if self.mode.get() == "audio" else "readonly"
        self.quality_box.config(state=state)

    def choose_folder(self):
        folder = filedialog.askdirectory(initialdir=self.folder.get())
        if folder:
            self.folder.set(folder)

    # --- download ---
    def start_download(self):
        url = self.url_entry.get().strip()
        if not url:
            messagebox.showwarning("Missing URL", "Please paste a video URL first.")
            return
        self.button.config(state="disabled")
        self.progress["value"] = 0
        self.status.config(text="Starting...")
        thread = threading.Thread(
            target=self.download,
            args=(url, self.mode.get(), QUALITIES[self.quality.get()], self.folder.get()),
            daemon=True,
        )
        thread.start()

    def download(self, url, mode, max_height, folder):
        def hook(d):
            if d["status"] == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate")
                if total:
                    self.events.put(("progress", d["downloaded_bytes"] / total * 100))
            elif d["status"] == "finished":
                self.events.put(("status", "Processing (merging / converting)..."))

        opts = {
            "outtmpl": os.path.join(folder, "%(title)s.%(ext)s"),
            "noplaylist": True,
            "progress_hooks": [hook],
            "logger": QuietLogger(),
            "quiet": True,
            "no_warnings": True,
        }

        ffmpeg_dir = find_ffmpeg_dir()
        if ffmpeg_dir:
            opts["ffmpeg_location"] = ffmpeg_dir

        if mode == "audio":
            opts["format"] = "bestaudio/best"
            opts["postprocessors"] = [
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}
            ]
        else:
            opts["format"] = build_format(max_height)
            opts["merge_output_format"] = "mp4"

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
            self.events.put(("done", "Done! Saved to: " + folder))
        except Exception as e:
            self.events.put(("error", str(e)))

    # --- receive messages from the thread (safe way to update the UI) ---
    def process_events(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "progress":
                    self.progress["value"] = value
                    self.status.config(text=f"Downloading... {value:.0f}%")
                elif kind == "status":
                    self.status.config(text=value)
                elif kind == "done":
                    self.progress["value"] = 100
                    self.status.config(text=value)
                    self.button.config(state="normal")
                elif kind == "error":
                    self.status.config(text="Failed")
                    self.button.config(state="normal")
                    messagebox.showerror("Error", value)
        except queue.Empty:
            pass
        self.root.after(100, self.process_events)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
