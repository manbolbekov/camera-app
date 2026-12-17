import json
import os
import queue
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

try:
    import cv2
    from PIL import Image, ImageTk
except ImportError as import_error:
    cv2 = None
    Image = None
    ImageTk = None
    DEPENDENCY_ERROR = import_error
else:
    DEPENDENCY_ERROR = None


APP_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "KuzatuvKameralari"
CONFIG_FILE = APP_DIR / "cameras.json"
RECORDINGS_DIR = APP_DIR / "recordings"


class CameraSession:
    def __init__(self, camera, events):
        self.camera = camera
        self.events = events
        self.stop_event = threading.Event()
        self.manual_record = threading.Event()
        self.motion_enabled = threading.Event()
        self.motion_enabled.set()
        self.frame_lock = threading.Lock()
        self.latest_frame = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.thread.join(timeout=2)

    def _emit(self, event, value):
        self.events.put((event, self.camera["id"], value))

    def _run(self):
        capture = None
        writer = None
        recording_path = None
        previous_gray = None
        last_motion = 0.0
        last_status = None

        def set_status(status):
            nonlocal last_status
            if status != last_status:
                self._emit("status", status)
                last_status = status

        def finish_recording():
            nonlocal writer, recording_path
            if writer is not None:
                writer.release()
                writer = None
                self._emit("recording", False)
                self._emit("recording_saved", recording_path)
                recording_path = None

        try:
            while not self.stop_event.is_set():
                if capture is None:
                    set_status("Ulanmoqda...")
                    try:
                        capture = cv2.VideoCapture(
                            self.camera["url"],
                            cv2.CAP_FFMPEG,
                            [
                                cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000,
                                cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000,
                            ],
                        )
                    except (TypeError, cv2.error):
                        capture = cv2.VideoCapture(self.camera["url"])
                    if not capture.isOpened():
                        capture.release()
                        capture = None
                        set_status("Ulanishda xato")
                        self.stop_event.wait(3)
                        continue
                    previous_gray = None

                ok, frame = capture.read()
                if not ok or frame is None:
                    finish_recording()
                    capture.release()
                    capture = None
                    set_status("Aloqa uzildi, qayta ulanmoqda...")
                    self.stop_event.wait(2)
                    continue

                set_status("Jonli")
                with self.frame_lock:
                    self.latest_frame = frame.copy()

                now = time.monotonic()
                moving = False
                if self.motion_enabled.is_set():
                    small = cv2.resize(frame, (320, 180))
                    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
                    gray = cv2.GaussianBlur(gray, (21, 21), 0)
                    if previous_gray is not None:
                        delta = cv2.absdiff(previous_gray, gray)
                        _, mask = cv2.threshold(delta, 25, 255, cv2.THRESH_BINARY)
                        moving = cv2.countNonZero(mask) > 320 * 180 * 0.025
                        if moving:
                            last_motion = now
                            if now - getattr(self, "_last_alert", 0) > 5:
                                self._emit("motion", datetime.now().strftime("%H:%M:%S"))
                                self._last_alert = now
                    previous_gray = gray
                else:
                    previous_gray = None
                    last_motion = 0.0

                should_record = self.manual_record.is_set() or (
                    self.motion_enabled.is_set() and now - last_motion < 8
                )
                if should_record and writer is None:
                    RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
                    safe_name = "".join(
                        char if char.isalnum() or char in "-_" else "_"
                        for char in self.camera["name"]
                    ).strip("_") or "camera"
                    recording_path = RECORDINGS_DIR / (
                        f"{datetime.now():%Y%m%d_%H%M%S}_{safe_name}.mp4"
                    )
                    fps = capture.get(cv2.CAP_PROP_FPS)
                    if not fps or fps < 1 or fps > 60:
                        fps = 20.0
                    height, width = frame.shape[:2]
                    writer = cv2.VideoWriter(
                        str(recording_path),
                        cv2.VideoWriter_fourcc(*"mp4v"),
                        fps,
                        (width, height),
                    )
                    if not writer.isOpened():
                        writer.release()
                        writer = None
                        self._emit("error", "Video yozuv faylini yaratib bo‘lmadi.")
                    else:
                        self._emit("recording", True)

                if writer is not None:
                    writer.write(frame)

            set_status("To‘xtatildi")
        except Exception as error:
            self._emit("error", f"{self.camera['name']}: {error}")
            set_status("Xatolik")
        finally:
            finish_recording()
            if capture is not None:
                capture.release()


class CameraApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Kuzatuv Kameralari")
        self.root.geometry("1250x850")
        self.root.minsize(1000, 700)
        self.root.configure(bg="#111827")
        self.events = queue.Queue()
        self.sessions = {}
        self.cards = {}
        self.recording_files = []
        self.closing = False
        self._style()
        self._build_ui()
        self._load_cameras()
        self._refresh_recordings()
        self.root.after(40, self._update_ui)
        self.root.protocol("WM_DELETE_WINDOW", self._close)

    def _style(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#111827")
        style.configure("Card.TFrame", background="#1f2937")
        style.configure("TLabel", background="#111827", foreground="#e5e7eb", font=("Segoe UI", 10))
        style.configure("Card.TLabel", background="#1f2937", foreground="#e5e7eb", font=("Segoe UI", 10))
        style.configure("Title.TLabel", background="#111827", foreground="#f9fafb", font=("Segoe UI Semibold", 22))
        style.configure("Sub.TLabel", background="#111827", foreground="#9ca3af", font=("Segoe UI", 10))
        style.configure("TButton", font=("Segoe UI", 9), padding=(10, 6))
        style.configure("Treeview", background="#1f2937", fieldbackground="#1f2937", foreground="#e5e7eb")
        style.configure("Treeview.Heading", background="#374151", foreground="#f9fafb")

    def _build_ui(self):
        header = ttk.Frame(self.root, padding=(22, 18))
        header.pack(fill="x")
        title_box = ttk.Frame(header)
        title_box.pack(side="left", fill="x", expand=True)
        ttk.Label(title_box, text="Kuzatuv Kameralari", style="Title.TLabel").pack(anchor="w")
        ttk.Label(title_box, text="RTSP kameralarni kuzatish, yozib olish va hodisalarni ko‘rish", style="Sub.TLabel").pack(anchor="w", pady=(3, 0))
        ttk.Button(header, text="+ Kamera qo‘shish", command=self._add_camera).pack(side="right", padx=(8, 0))
        ttk.Button(header, text="Yozuvlar papkasi", command=self._open_recordings_folder).pack(side="right")

        self.camera_area = ttk.Frame(self.root, padding=(18, 0, 18, 10))
        self.camera_area.pack(fill="both", expand=True)
        self.empty_label = ttk.Label(
            self.camera_area,
            text="Hozircha kamera qo‘shilmagan. Boshlash uchun “+ Kamera qo‘shish” tugmasini bosing.",
            style="Sub.TLabel",
        )
        self.empty_label.pack(pady=60)

        panels = ttk.Panedwindow(self.root, orient="horizontal")
        panels.pack(fill="x", padx=18, pady=(0, 16))
        recordings = ttk.LabelFrame(panels, text="Oxirgi yozuvlar", padding=8)
        alerts = ttk.LabelFrame(panels, text="Harakat hodisalari", padding=8)
        panels.add(recordings, weight=3)
        panels.add(alerts, weight=2)

        self.recordings_tree = ttk.Treeview(recordings, columns=("camera", "date"), show="headings", height=5)
        self.recordings_tree.heading("camera", text="Kamera / fayl")
        self.recordings_tree.heading("date", text="Sana")
        self.recordings_tree.column("camera", width=420)
        self.recordings_tree.column("date", width=170)
        self.recordings_tree.pack(fill="both", expand=True)
        self.recordings_tree.bind("<Double-1>", self._play_selected)
        recording_buttons = ttk.Frame(recordings)
        recording_buttons.pack(fill="x", pady=(6, 0))
        ttk.Button(recording_buttons, text="Tanlangan yozuvni ijro etish", command=self._play_selected).pack(side="left")

        self.alerts_list = tk.Listbox(
            alerts, height=6, bg="#1f2937", fg="#e5e7eb",
            selectbackground="#2563eb", relief="flat", font=("Segoe UI", 9),
        )
        self.alerts_list.pack(fill="both", expand=True)
        self.status_var = tk.StringVar(value="Tayyor")
        ttk.Label(self.root, textvariable=self.status_var, anchor="w", padding=(18, 7), style="Sub.TLabel").pack(fill="x")

    def _load_cameras(self):
        if not CONFIG_FILE.exists():
            return
        try:
            cameras = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if not isinstance(cameras, list):
                raise ValueError("Kamera sozlamalari ro‘yxat bo‘lishi kerak.")
        except (OSError, json.JSONDecodeError, ValueError) as error:
            messagebox.showerror("Sozlamalarni o‘qib bo‘lmadi", str(error), parent=self.root)
            return
        for camera in cameras:
            if not isinstance(camera, dict) or any(
                not isinstance(camera.get(key), str) or not camera[key].strip()
                for key in ("id", "name", "url")
            ):
                messagebox.showerror("Noto‘g‘ri sozlama", "Kamera sozlamalaridan biri yaroqsiz.", parent=self.root)
                continue
            if camera["id"] in self.sessions:
                messagebox.showerror("Noto‘g‘ri sozlama", "Kamera identifikatori takrorlangan.", parent=self.root)
                continue
            self._create_camera(camera)

    def _save_cameras(self):
        APP_DIR.mkdir(parents=True, exist_ok=True)
        data = [session.camera for session in self.sessions.values()]
        temporary = CONFIG_FILE.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(CONFIG_FILE)

    def _add_camera(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("Kamera qo‘shish")
        dialog.configure(bg="#111827")
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()
        body = ttk.Frame(dialog, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Kamera nomi").grid(row=0, column=0, sticky="w", pady=(0, 4))
        name_entry = ttk.Entry(body, width=52)
        name_entry.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(body, text="RTSP manzili").grid(row=2, column=0, sticky="w", pady=(0, 4))
        url_entry = ttk.Entry(body, width=52)
        url_entry.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(
            body,
            text="Masalan: rtsp://foydalanuvchi:parol@192.168.1.20:554/stream1\nManzil va parol faqat shu Windows foydalanuvchisining lokal sozlamalarida saqlanadi.",
            style="Sub.TLabel",
            justify="left",
        ).grid(row=4, column=0, sticky="w", pady=(0, 14))

        def save():
            name = name_entry.get().strip()
            url = url_entry.get().strip()
            if not name or not url:
                messagebox.showwarning("Ma’lumot yetishmaydi", "Kamera nomi va RTSP manzilini kiriting.", parent=dialog)
                return
            if not url.lower().startswith(("rtsp://", "rtsps://")):
                messagebox.showwarning("Manzil noto‘g‘ri", "Manzil rtsp:// yoki rtsps:// bilan boshlanishi kerak.", parent=dialog)
                return
            camera = {"id": str(uuid.uuid4()), "name": name, "url": url}
            self._create_camera(camera)
            try:
                self._save_cameras()
            except OSError as error:
                self._remove_camera(camera["id"], confirm=False, save=False)
                messagebox.showerror("Saqlab bo‘lmadi", str(error), parent=dialog)
                return
            dialog.destroy()

        buttons = ttk.Frame(body)
        buttons.grid(row=5, column=0, sticky="e")
        ttk.Button(buttons, text="Bekor qilish", command=dialog.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text="Qo‘shish", command=save).pack(side="right")
        name_entry.focus_set()
        dialog.bind("<Return>", lambda _event: save())

    def _create_camera(self, camera):
        self.empty_label.pack_forget()
        index = len(self.sessions)
        card = ttk.Frame(self.camera_area, style="Card.TFrame", padding=10)
        card.grid(row=index // 2, column=index % 2, sticky="nsew", padx=7, pady=7)
        self.camera_area.grid_columnconfigure(index % 2, weight=1)
        self.camera_area.grid_rowconfigure(index // 2, weight=1)

        top = ttk.Frame(card, style="Card.TFrame")
        top.pack(fill="x", pady=(0, 7))
        ttk.Label(top, text=camera["name"], style="Card.TLabel", font=("Segoe UI Semibold", 12)).pack(side="left")
        status = ttk.Label(top, text="Kutilmoqda", style="Card.TLabel")
        status.pack(side="right")
        image_label = tk.Label(card, text="Kamera ulanmoqda...", bg="#030712", fg="#9ca3af", width=68, height=16)
        image_label.pack(fill="both", expand=True)
        controls = ttk.Frame(card, style="Card.TFrame")
        controls.pack(fill="x", pady=(8, 0))
        motion_button = ttk.Button(controls, text="Harakat: Yoq", command=lambda cid=camera["id"]: self._toggle_motion(cid))
        motion_button.pack(side="left")
        record_button = ttk.Button(controls, text="● Yozishni boshlash", command=lambda cid=camera["id"]: self._toggle_record(cid))
        record_button.pack(side="left", padx=6)
        ttk.Button(controls, text="O‘chirish", command=lambda cid=camera["id"]: self._remove_camera(cid)).pack(side="right")

        session = CameraSession(camera, self.events)
        self.sessions[camera["id"]] = session
        self.cards[camera["id"]] = {
            "frame": card,
            "status": status,
            "image": image_label,
            "motion": motion_button,
            "record": record_button,
        }
        session.start()

    def _toggle_motion(self, camera_id):
        session = self.sessions[camera_id]
        card = self.cards[camera_id]
        if session.motion_enabled.is_set():
            session.motion_enabled.clear()
            card["motion"].configure(text="Harakat: O‘chiq")
        else:
            session.motion_enabled.set()
            card["motion"].configure(text="Harakat: Yoq")

    def _toggle_record(self, camera_id):
        session = self.sessions[camera_id]
        card = self.cards[camera_id]
        if session.manual_record.is_set():
            session.manual_record.clear()
            card["record"].configure(text="● Yozishni boshlash")
        else:
            session.manual_record.set()
            card["record"].configure(text="■ Yozishni to‘xtatish")

    def _remove_camera(self, camera_id, confirm=True, save=True):
        if camera_id not in self.sessions:
            return
        camera = self.sessions[camera_id].camera
        if confirm and not messagebox.askyesno("Kamerani o‘chirish", f"“{camera['name']}” kamerasini o‘chirasizmi?", parent=self.root):
            return
        self.sessions.pop(camera_id).stop()
        self.cards.pop(camera_id)["frame"].destroy()
        for index, remaining in enumerate(self.sessions.values()):
            card = self.cards[remaining.camera["id"]]["frame"]
            card.grid_configure(row=index // 2, column=index % 2)
        if not self.sessions:
            self.empty_label.pack(pady=60)
        if save:
            try:
                self._save_cameras()
            except OSError as error:
                messagebox.showerror("Sozlamalarni saqlab bo‘lmadi", str(error), parent=self.root)

    def _update_ui(self):
        if self.closing:
            return
        while True:
            try:
                event, camera_id, value = self.events.get_nowait()
            except queue.Empty:
                break
            card = self.cards.get(camera_id)
            if event == "recording_saved":
                self._refresh_recordings()
                self.status_var.set(f"Yozuv saqlandi: {Path(value).name}")
            elif event == "motion":
                camera_name = self.sessions.get(camera_id)
                name = camera_name.camera["name"] if camera_name else "Kamera"
                self.alerts_list.insert(0, f"{value} — {name}: harakat aniqlandi")
                if self.alerts_list.size() > 100:
                    self.alerts_list.delete(100, tk.END)
                self.status_var.set(f"{name} kamerasida harakat aniqlandi")
            elif event == "error":
                self.alerts_list.insert(0, f"XATO — {value}")
                self.status_var.set(f"Xatolik: {value}")
            elif card and event == "status":
                card["status"].configure(text=value)
            elif card and event == "recording":
                if value:
                    card["record"].configure(text="■ Yozishni to‘xtatish")
                elif not self.sessions[camera_id].manual_record.is_set():
                    card["record"].configure(text="● Yozishni boshlash")

        for camera_id, session in list(self.sessions.items()):
            with session.frame_lock:
                frame = session.latest_frame
            if frame is None:
                continue
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            image = Image.fromarray(rgb)
            image.thumbnail((600, 338))
            photo = ImageTk.PhotoImage(image=image)
            self.cards[camera_id]["image"].configure(image=photo, text="")
            self.cards[camera_id]["image"].image = photo

        self.root.after(40, self._update_ui)

    def _refresh_recordings(self):
        self.recordings_tree.delete(*self.recordings_tree.get_children())
        self.recording_files = sorted(RECORDINGS_DIR.glob("*.mp4"), key=lambda path: path.stat().st_mtime, reverse=True)[:50] if RECORDINGS_DIR.exists() else []
        for index, path in enumerate(self.recording_files):
            modified = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
            self.recordings_tree.insert("", "end", iid=str(index), values=(path.name, modified))

    def _play_selected(self, _event=None):
        selection = self.recordings_tree.selection()
        if not selection:
            messagebox.showinfo("Yozuv tanlanmagan", "Avval yozuvlar ro‘yxatidan fayl tanlang.", parent=self.root)
            return
        path = self.recording_files[int(selection[0])]
        try:
            os.startfile(path)
        except OSError as error:
            messagebox.showerror("Yozuvni ochib bo‘lmadi", str(error), parent=self.root)

    def _open_recordings_folder(self):
        RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(RECORDINGS_DIR)
        except OSError as error:
            messagebox.showerror("Papkani ochib bo‘lmadi", str(error), parent=self.root)

    def _close(self):
        self.closing = True
        for session in list(self.sessions.values()):
            session.stop()
        self.root.destroy()


def main():
    if DEPENDENCY_ERROR is not None:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(
            "Kutubxonalar o‘rnatilmagan",
            "Ilovani ishga tushirish uchun terminalda quyidagini bajaring:\n\n"
            "    .venv\\Scripts\\python.exe -m pip install -r requirements.txt\n\n"
            f"Tafsilot: {DEPENDENCY_ERROR}",
            parent=root,
        )
        root.destroy()
        return 1
    root = tk.Tk()
    CameraApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
