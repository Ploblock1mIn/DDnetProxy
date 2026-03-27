"""
DDnet Proxy Launcher
====================
Запускает несколько экземпляров DDnet-клиента через разные Shadowsocks-прокси.
Каждый прокси используется для 4 подключений к одному DDnet-серверу.

Требования (Windows 11):
  - Python 3.10+      https://python.org/downloads/
  - sslocal.exe       из shadowsocks-rust (Windows .zip): 
                      https://github.com/shadowsocks/shadowsocks-rust/releases
  - DDNet.exe         официальный клиент DDnet: https://ddnet.org/downloads/
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import subprocess
import threading
import time
import json
import os
import sys
import socket
import signal

SETTINGS_FILE = "ddnet_proxy_settings.json"

# ─────────────────────────────────────────────────────────────────
#  Вспомогательные функции
# ─────────────────────────────────────────────────────────────────

def find_free_port(start=10800):
    """Ищет свободный TCP-порт начиная с start."""
    for port in range(start, start + 500):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("Нет свободных портов в диапазоне!")


def load_settings():
    if os.path.exists(SETTINGS_FILE):
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_settings(data):
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ─────────────────────────────────────────────────────────────────
#  Логика запуска
# ─────────────────────────────────────────────────────────────────

class ProxySession:
    """Один Shadowsocks-прокси + N экземпляров DDnet."""

    def __init__(self, proxy_cfg, local_port, ddnet_server, ddnet_port,
                 nicknames, ddnet_exe, ss_exe, log_func):
        self.proxy_cfg = proxy_cfg      # dict: server, port, password, method
        self.local_port = local_port    # локальный SOCKS5-порт ss-local
        self.ddnet_server = ddnet_server
        self.ddnet_port = ddnet_port
        self.nicknames = nicknames      # список никнеймов (до 4)
        self.ddnet_exe = ddnet_exe
        self.ss_exe = ss_exe
        self.log = log_func
        self.ss_proc = None
        self.ddnet_procs = []

    def start(self):
        """Запускает ss-local, затем DDnet-клиентов."""
        self._start_ss()
        time.sleep(1.5)  # ждём пока ss-local поднимется
        self._start_ddnet_clients()

    def _start_ss(self):
        cfg = self.proxy_cfg
        # shadowsocks-rust (sslocal.exe) использует формат:
        #   sslocal -s IP:PORT -k ПАРОЛЬ -m МЕТОД -b 127.0.0.1:ЛОКАЛЬНЫЙ_ПОРТ
        cmd = [
            self.ss_exe,
            "-s", f"{cfg['server']}:{cfg['port']}",
            "-k", cfg["password"],
            "-m", cfg["method"],
            "-b", f"127.0.0.1:{self.local_port}",
        ]
        self.log(f"[SS] Запуск прокси: {cfg['server']}:{cfg['port']} "
                 f"→ 127.0.0.1:{self.local_port}")
        self.ss_proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        )

    def _start_ddnet_clients(self):
        for i, nick in enumerate(self.nicknames):
            # DDnet поддерживает переменные окружения для SOCKS5:
            # cl_net_socks5 и cl_net_socks5_address
            env = os.environ.copy()
            env["SDL_VIDEODRIVER"] = "windows"  # на всякий случай

            # Конфиг передаём через аргументы командной строки DDnet
            # +connect <host>:<port>  — подключиться к серверу
            # +name <nick>            — никнейм
            # +socks5 host:port       — SOCKS5-прокси (поддерживается в DDnet)
            cmd = [
                self.ddnet_exe,
                "+name", nick,
                "+socks5", f"127.0.0.1:{self.local_port}",
                "+connect", f"{self.ddnet_server}:{self.ddnet_port}",
            ]
            self.log(f"[DDnet] Запуск клиента #{i+1} nick={nick} "
                     f"через прокси 127.0.0.1:{self.local_port}")
            proc = subprocess.Popen(
                cmd,
                env=env,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            )
            self.ddnet_procs.append(proc)
            time.sleep(0.5)

    def stop(self):
        for p in self.ddnet_procs:
            try:
                p.terminate()
            except Exception:
                pass
        if self.ss_proc:
            try:
                self.ss_proc.terminate()
            except Exception:
                pass
        self.ddnet_procs.clear()
        self.ss_proc = None
        self.log(f"[Стоп] Прокси {self.proxy_cfg['server']}:{self.proxy_cfg['port']} остановлен.")


# ─────────────────────────────────────────────────────────────────
#  GUI
# ─────────────────────────────────────────────────────────────────

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("DDnet Proxy Launcher")
        self.resizable(True, True)
        self.geometry("820x700")
        self.configure(bg="#1e1e2e")

        self.sessions: list[ProxySession] = []
        self.proxy_rows: list[dict] = []   # хранит виджеты строк прокси
        self.running = False

        settings = load_settings()

        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TFrame", background="#1e1e2e")
        style.configure("TLabel", background="#1e1e2e", foreground="#cdd6f4")
        style.configure("TEntry", fieldbackground="#313244", foreground="#cdd6f4",
                        insertcolor="#cdd6f4")
        style.configure("TButton", background="#89b4fa", foreground="#1e1e2e", padding=6)
        style.map("TButton", background=[("active", "#74c7ec")])
        style.configure("Accent.TButton", background="#a6e3a1", foreground="#1e1e2e")
        style.map("Accent.TButton", background=[("active", "#94e2d5")])
        style.configure("Stop.TButton", background="#f38ba8", foreground="#1e1e2e")
        style.map("Stop.TButton", background=[("active", "#eba0ac")])

        self._build_ui(settings)

    # ── Построение интерфейса ──────────────────────────────────────

    def _build_ui(self, settings):
        pad = {"padx": 8, "pady": 4}

        # Заголовок
        tk.Label(self, text="DDnet Proxy Launcher",
                 font=("Segoe UI", 16, "bold"),
                 bg="#1e1e2e", fg="#89b4fa").pack(**pad, pady=(12, 4))

        # ── Пути к exe ────────────────────────────────────────────
        exe_frame = ttk.Frame(self)
        exe_frame.pack(fill="x", **pad)

        ttk.Label(exe_frame, text="Путь к DDnet.exe:").grid(row=0, column=0, sticky="w", **pad)
        self.ddnet_path = tk.StringVar(value=settings.get("ddnet_exe", ""))
        ttk.Entry(exe_frame, textvariable=self.ddnet_path, width=55).grid(row=0, column=1, **pad)
        ttk.Button(exe_frame, text="Обзор…",
                   command=lambda: self._browse(self.ddnet_path, "DDNet.exe")).grid(row=0, column=2, **pad)

        ttk.Label(exe_frame, text="Путь к ss-local.exe:").grid(row=1, column=0, sticky="w", **pad)
        self.ss_path = tk.StringVar(value=settings.get("ss_exe", "ss-local.exe"))
        ttk.Entry(exe_frame, textvariable=self.ss_path, width=55).grid(row=1, column=1, **pad)
        ttk.Button(exe_frame, text="Обзор…",
                   command=lambda: self._browse(self.ss_path, "ss-local.exe")).grid(row=1, column=2, **pad)

        # ── DDnet-сервер ──────────────────────────────────────────
        srv_frame = ttk.Frame(self)
        srv_frame.pack(fill="x", **pad)

        ttk.Label(srv_frame, text="DDnet-сервер (IP):").grid(row=0, column=0, sticky="w", **pad)
        self.ddnet_server = tk.StringVar(value=settings.get("ddnet_server", ""))
        ttk.Entry(srv_frame, textvariable=self.ddnet_server, width=35).grid(row=0, column=1, **pad)

        ttk.Label(srv_frame, text="Порт:").grid(row=0, column=2, sticky="w", **pad)
        self.ddnet_port = tk.StringVar(value=settings.get("ddnet_port", "8303"))
        ttk.Entry(srv_frame, textvariable=self.ddnet_port, width=8).grid(row=0, column=3, **pad)

        ttk.Label(srv_frame, text="Никнеймы (через запятую, до 4):").grid(row=1, column=0, sticky="w", **pad)
        self.nicknames_var = tk.StringVar(value=settings.get("nicknames", "player1,player2,player3,player4"))
        ttk.Entry(srv_frame, textvariable=self.nicknames_var, width=50).grid(
            row=1, column=1, columnspan=3, sticky="ew", **pad)

        # ── Прокси ───────────────────────────────────────────────
        tk.Label(self, text="Shadowsocks-прокси:",
                 font=("Segoe UI", 11, "bold"),
                 bg="#1e1e2e", fg="#a6e3a1").pack(anchor="w", padx=8, pady=(8, 0))

        header = ttk.Frame(self)
        header.pack(fill="x", padx=8)
        for col, (txt, w) in enumerate([
            ("Сервер (IP)", 18), ("Порт", 7), ("Пароль", 18),
            ("Метод шифрования", 20), ("", 8)
        ]):
            ttk.Label(header, text=txt, width=w, anchor="w").grid(row=0, column=col)

        # Прокручиваемая область для строк прокси
        self.proxy_canvas = tk.Canvas(self, bg="#1e1e2e", highlightthickness=0, height=180)
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.proxy_canvas.yview)
        self.proxy_canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y", padx=(0, 4))
        self.proxy_canvas.pack(fill="x", padx=8, pady=2)

        self.proxy_inner = ttk.Frame(self.proxy_canvas)
        self.proxy_canvas_window = self.proxy_canvas.create_window(
            (0, 0), window=self.proxy_inner, anchor="nw")
        self.proxy_inner.bind("<Configure>",
            lambda e: self.proxy_canvas.configure(
                scrollregion=self.proxy_canvas.bbox("all")))

        # Восстановить сохранённые прокси
        for p in settings.get("proxies", []):
            self._add_proxy_row(p)
        if not self.proxy_rows:
            self._add_proxy_row()

        btn_row = ttk.Frame(self)
        btn_row.pack(fill="x", padx=8, pady=4)
        ttk.Button(btn_row, text="+ Добавить прокси",
                   command=self._add_proxy_row).pack(side="left", padx=4)

        # ── Кнопки старт/стоп ────────────────────────────────────
        ctrl = ttk.Frame(self)
        ctrl.pack(fill="x", padx=8, pady=6)

        self.start_btn = ttk.Button(ctrl, text="▶  Запустить всё",
                                    style="Accent.TButton",
                                    command=self._on_start)
        self.start_btn.pack(side="left", padx=4)

        self.stop_btn = ttk.Button(ctrl, text="■  Остановить всё",
                                   style="Stop.TButton",
                                   command=self._on_stop, state="disabled")
        self.stop_btn.pack(side="left", padx=4)

        ttk.Button(ctrl, text="Сохранить настройки",
                   command=self._save).pack(side="right", padx=4)

        # ── Лог ──────────────────────────────────────────────────
        tk.Label(self, text="Лог:", bg="#1e1e2e", fg="#a6e3a1",
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=8)

        self.log_box = scrolledtext.ScrolledText(
            self, height=10, bg="#181825", fg="#cdd6f4",
            font=("Consolas", 9), state="disabled", wrap="word")
        self.log_box.pack(fill="both", expand=True, padx=8, pady=(2, 8))

    # ── Строка прокси ─────────────────────────────────────────────

    def _add_proxy_row(self, data=None):
        data = data or {}
        row_idx = len(self.proxy_rows)
        row = {}

        f = ttk.Frame(self.proxy_inner)
        f.grid(row=row_idx, column=0, sticky="w", pady=1)

        for key, default, width in [
            ("server", "", 18),
            ("port", "443", 7),
            ("password", "", 18),
            ("method", "chacha20-ietf-poly1305", 20),
        ]:
            var = tk.StringVar(value=data.get(key, default))
            entry = ttk.Entry(f, textvariable=var, width=width,
                              show="*" if key == "password" else "")
            entry.pack(side="left", padx=2)
            row[key] = var

        def remove():
            f.destroy()
            self.proxy_rows.remove(row)

        ttk.Button(f, text="✕", width=3, command=remove).pack(side="left", padx=2)
        self.proxy_rows.append(row)

    # ── Обзор файла ───────────────────────────────────────────────

    def _browse(self, var: tk.StringVar, title):
        path = filedialog.askopenfilename(
            title=f"Выберите {title}",
            filetypes=[("Исполняемые файлы", "*.exe"), ("Все файлы", "*.*")]
        )
        if path:
            var.set(path)

    # ── Логирование ───────────────────────────────────────────────

    def _log(self, msg):
        def _append():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.after(0, _append)

    # ── Сохранение ───────────────────────────────────────────────

    def _save(self):
        proxies = []
        for row in self.proxy_rows:
            proxies.append({k: v.get() for k, v in row.items()})
        save_settings({
            "ddnet_exe": self.ddnet_path.get(),
            "ss_exe": self.ss_path.get(),
            "ddnet_server": self.ddnet_server.get(),
            "ddnet_port": self.ddnet_port.get(),
            "nicknames": self.nicknames_var.get(),
            "proxies": proxies,
        })
        self._log("[Настройки сохранены]")

    # ── Старт ────────────────────────────────────────────────────

    def _on_start(self):
        # Валидация
        if not self.ddnet_path.get() or not os.path.isfile(self.ddnet_path.get()):
            messagebox.showerror("Ошибка", "Укажи правильный путь к DDNet.exe")
            return
        if not self.ss_path.get():
            messagebox.showerror("Ошибка", "Укажи путь к ss-local.exe")
            return
        if not self.ddnet_server.get():
            messagebox.showerror("Ошибка", "Укажи IP DDnet-сервера")
            return
        if not self.proxy_rows:
            messagebox.showerror("Ошибка", "Добавь хотя бы один прокси")
            return

        nicks_raw = [n.strip() for n in self.nicknames_var.get().split(",") if n.strip()]
        if len(nicks_raw) < 4:
            nicks_raw += [f"player{i+1}" for i in range(len(nicks_raw), 4)]
        nicks_raw = nicks_raw[:4]

        self.running = True
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self._log("═" * 50)
        self._log(f"Запуск: {len(self.proxy_rows)} прокси × 4 клиента DDnet")

        def worker():
            used_port = find_free_port(10800)
            for i, row in enumerate(self.proxy_rows):
                if not self.running:
                    break
                proxy_cfg = {k: v.get() for k, v in row.items()}
                if not proxy_cfg["server"]:
                    self._log(f"[Прокси #{i+1}] Пропущен (нет IP)")
                    continue

                local_port = used_port + i * 10
                session = ProxySession(
                    proxy_cfg=proxy_cfg,
                    local_port=local_port,
                    ddnet_server=self.ddnet_server.get(),
                    ddnet_port=int(self.ddnet_port.get() or 8303),
                    nicknames=nicks_raw,
                    ddnet_exe=self.ddnet_path.get(),
                    ss_exe=self.ss_path.get(),
                    log_func=self._log,
                )
                try:
                    session.start()
                    self.sessions.append(session)
                except Exception as e:
                    self._log(f"[Ошибка] Прокси #{i+1}: {e}")

            self._log("Все сессии запущены. Нажми «Остановить всё» чтобы закрыть.")

        threading.Thread(target=worker, daemon=True).start()

    # ── Стоп ──────────────────────────────────────────────────────

    def _on_stop(self):
        self.running = False
        self._log("Остановка всех сессий…")
        for s in self.sessions:
            s.stop()
        self.sessions.clear()
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self._log("Все сессии остановлены.")

    def on_close(self):
        self._on_stop()
        self.destroy()


# ─────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app = App()
    app.protocol("WM_DELETE_WINDOW", app.on_close)
    app.mainloop()
