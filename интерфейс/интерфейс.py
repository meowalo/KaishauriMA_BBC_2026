import sqlite3
import tkinter as tk
from tkinter import ttk, messagebox
from datetime import datetime
from pathlib import Path

DB_FILE = "converter.db"

# Курсы по умолчанию — используются при первом создании БД
DEFAULT_RATES = {
    "RUB": 1.0,
    "USD": 92.5,
    "EUR": 100.3,
    "CNY": 12.8,
    "KZT": 0.20,
}


# ============================================================
#  СЛОЙ БАЗЫ ДАННЫХ
# ============================================================
class DatabaseManager:
    def __init__(self, path: str = DB_FILE):
        self.path = path
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row          # доступ по имени колонки
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._create_schema()
        self._seed_rates()

    # ---------- схема ----------
    def _create_schema(self):
        with self.conn:
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS rates (
                    code   TEXT PRIMARY KEY,
                    rate   REAL NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS history (
                    id        INTEGER PRIMARY KEY AUTOINCREMENT,
                    from_code TEXT    NOT NULL,
                    to_code   TEXT    NOT NULL,
                    amount    REAL    NOT NULL,
                    result    REAL    NOT NULL,
                    rate      REAL    NOT NULL,
                    created_at TEXT   NOT NULL
                )
            """)
            self.conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_history_created
                ON history (created_at DESC)
            """)

    def _seed_rates(self):
        """Заполняем курсы при первом запуске (если таблица пуста)."""
        cur = self.conn.execute("SELECT COUNT(*) AS n FROM rates")
        if cur.fetchone()["n"] > 0:
            return
        now = datetime.now().isoformat(timespec="seconds")
        with self.conn:
            self.conn.executemany(
                "INSERT INTO rates(code, rate, updated_at) VALUES (?, ?, ?)",
                [(code, rate, now) for code, rate in DEFAULT_RATES.items()]
            )

    # ---------- курсы ----------
    def get_rates(self) -> dict:
        rows = self.conn.execute("SELECT code, rate FROM rates").fetchall()
        return {row["code"]: row["rate"] for row in rows}

    def update_rate(self, code: str, rate: float):
        with self.conn:
            self.conn.execute(
                "UPDATE rates SET rate = ?, updated_at = ? WHERE code = ?",
                (rate, datetime.now().isoformat(timespec="seconds"), code)
            )

    # ---------- история ----------
    def add_history(self, from_code, to_code, amount, result, rate):
        with self.conn:
            self.conn.execute(
                """INSERT INTO history
                   (from_code, to_code, amount, result, rate, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (from_code, to_code, amount, result, rate,
                 datetime.now().isoformat(timespec="seconds"))
            )

    def get_history(self, limit: int = 100):
        return self.conn.execute(
            """SELECT * FROM history
               ORDER BY id DESC LIMIT ?""", (limit,)
        ).fetchall()

    def clear_history(self):
        with self.conn:
            self.conn.execute("DELETE FROM history")

    def stats(self):
        row = self.conn.execute(
            "SELECT COUNT(*) AS cnt FROM history"
        ).fetchone()
        return row["cnt"]

    def close(self):
        self.conn.close()


# ============================================================
#  ГРАФИЧЕСКИЙ ИНТЕРФЕЙС
# ============================================================
class CurrencyConverter:
    def __init__(self, root, db: DatabaseManager):
        self.root = root
        self.db = db
        self.rates = db.get_rates()          # курсы грузим из БД

        self.root.title("Конвертер валют (SQLite)")
        self.root.geometry("560x580")
        self.root.minsize(520, 540)
        self.root.configure(padx=15, pady=15)
        self.root.columnconfigure(0, weight=1)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        # --- Заголовок ---
        ttk.Label(self.root, text="💱 Конвертер валют",
                  font=("Arial", 18, "bold")).grid(row=0, column=0, sticky="w")
        self.db_info_var = tk.StringVar()
        ttk.Label(self.root, textvariable=self.db_info_var,
                  foreground="#777").grid(row=1, column=0, sticky="w", pady=(0, 12))
        self.refresh_db_info()

        # --- Сумма ---
        frame_sum = ttk.LabelFrame(self.root, text="Сумма", padding=10)
        frame_sum.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        frame_sum.columnconfigure(1, weight=1)
        ttk.Label(frame_sum, text="Сумма:").grid(row=0, column=0, padx=(0, 8))
        self.amount_var = tk.StringVar(value="100")
        self.entry_amount = ttk.Entry(frame_sum, textvariable=self.amount_var)
        self.entry_amount.grid(row=0, column=1, sticky="ew")
        self.entry_amount.bind("<Return>", lambda e: self.convert())
        self.entry_amount.bind("<KeyRelease>", lambda e: self.live_preview())

        # --- Валюты ---
        frame_cur = ttk.LabelFrame(self.root, text="Валюты", padding=10)
        frame_cur.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        frame_cur.columnconfigure(1, weight=1)
        frame_cur.columnconfigure(3, weight=1)

        codes = list(self.rates.keys())
        ttk.Label(frame_cur, text="Из:").grid(row=0, column=0, sticky="w")
        self.from_var = tk.StringVar(value="USD")
        ttk.Combobox(frame_cur, textvariable=self.from_var, values=codes,
                     state="readonly", width=8
                     ).grid(row=0, column=1, sticky="w")

        ttk.Label(frame_cur, text="→").grid(row=0, column=2, padx=6)
        ttk.Label(frame_cur, text="В:").grid(row=0, column=3, sticky="w")
        self.to_var = tk.StringVar(value="RUB")
        ttk.Combobox(frame_cur, textvariable=self.to_var, values=codes,
                     state="readonly", width=8
                     ).grid(row=0, column=4, sticky="w")

        self.round_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(frame_cur, text="Округлять до 2 знаков",
                        variable=self.round_var, command=self.live_preview
                        ).grid(row=1, column=0, columnspan=5, sticky="w", pady=(8, 0))

        # --- Кнопки ---
        frame_btn = ttk.Frame(self.root)
        frame_btn.grid(row=4, column=0, sticky="ew", pady=(0, 10))
        for i in range(3):
            frame_btn.columnconfigure(i, weight=1)

        ttk.Button(frame_btn, text="Конвертировать",
                   command=self.convert).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        ttk.Button(frame_btn, text="История",
                   command=self.show_history).grid(row=0, column=1, sticky="ew", padx=4)
        ttk.Button(frame_btn, text="Курсы",
                   command=self.show_rates).grid(row=0, column=2, sticky="ew", padx=(4, 0))

        # --- Результат ---
        frame_res = ttk.LabelFrame(self.root, text="Результат", padding=10)
        frame_res.grid(row=5, column=0, sticky="nsew", pady=(0, 10))
        frame_res.columnconfigure(0, weight=1)
        self.root.rowconfigure(5, weight=1)

        self.result_var = tk.StringVar(value="—")
        ttk.Label(frame_res, textvariable=self.result_var,
                  font=("Arial", 20, "bold"), foreground="#1565c0"
                  ).grid(row=0, column=0, sticky="w")

        self.detail_var = tk.StringVar(value="Введите сумму и нажмите «Конвертировать»")
        ttk.Label(frame_res, textvariable=self.detail_var, foreground="#666",
                  wraplength=480, justify="left"
                  ).grid(row=1, column=0, sticky="w", pady=(6, 0))

        # --- Статус ---
        self.status_var = tk.StringVar(value="Готово")
        ttk.Label(self.root, textvariable=self.status_var, relief="sunken",
                  anchor="w", padding=4).grid(row=6, column=0, sticky="ew")

    # ---------- служебное ----------
    def refresh_db_info(self):
        n = self.db.stats()
        self.db_info_var.set(
            f"База данных: {Path(self.db.path).resolve()} · записей в истории: {n}"
        )

    def _validate(self):
        raw = self.amount_var.get().strip().replace(",", ".")
        if not raw:
            return None, "Поле суммы пустое"
        try:
            value = float(raw)
        except ValueError:
            return None, f"«{raw}» — не число"
        if value <= 0:
            return None, "Сумма должна быть больше нуля"
        if value > 1_000_000_000:
            return None, "Слишком большая сумма (макс. 1 млрд)"
        if self.from_var.get() == self.to_var.get():
            return None, "Валюты «из» и «в» совпадают"
        return value, None

    def _compute(self, amount):
        rate_from = self.rates[self.from_var.get()]
        rate_to   = self.rates[self.to_var.get()]
        rate      = rate_from / rate_to
        result    = amount * rate
        if self.round_var.get():
            result = round(result, 2)
        return result, rate

    # ---------- живой пересчёт ----------
    def live_preview(self):
        value, err = self._validate()
        if err:
            self.result_var.set("—")
            self.detail_var.set(err)
            return
        result, rate = self._compute(value)
        self.result_var.set(f"{result:,.2f} {self.to_var.get()}")
        self.detail_var.set(
            f"1 {self.from_var.get()} = {rate:.4f} {self.to_var.get()}"
        )

    # ---------- конвертация + запись в БД ----------
    def convert(self):
        value, err = self._validate()
        if err:
            self.status_var.set(f"Ошибка: {err}")
            messagebox.showwarning("Проверьте ввод", err)
            self.entry_amount.focus_set()
            return

        result, rate = self._compute(value)
        self.result_var.set(f"{result:,.2f} {self.to_var.get()}")
        self.detail_var.set(
            f"{value:,.2f} {self.from_var.get()} → {result:,.2f} {self.to_var.get()} "
            f"(курс {rate:.4f})"
        )

        try:
            self.db.add_history(self.from_var.get(), self.to_var.get(),
                                value, result, rate)
            self.status_var.set("Конвертация выполнена и сохранена в БД")
            self.refresh_db_info()
        except sqlite3.Error as e:
            self.status_var.set("Ошибка записи в БД")
            messagebox.showerror("База данных", f"Не удалось сохранить запись:\n{e}")

    # ---------- окно истории из БД ----------
    def show_history(self):
        win = tk.Toplevel(self.root)
        win.title("История операций")
        win.geometry("560x360")
        win.transient(self.root)
        win.grab_set()

        ttk.Label(win, text="История конвертаций",
                  font=("Arial", 13, "bold")).pack(anchor="w", padx=10, pady=8)

        # Таблица (Treeview) вместо текста — удобнее с БД
        cols = ("date", "from", "to", "amount", "result", "rate")
        tree = ttk.Treeview(win, columns=cols, show="headings", height=10)
        headers = {
            "date":   ("Дата", 140),
            "from":   ("Из", 50),
            "to":     ("В", 50),
            "amount": ("Сумма", 80),
            "result": ("Результат", 90),
            "rate":   ("Курс", 80),
        }
        for c, (title, w) in headers.items():
            tree.heading(c, text=title)
            tree.column(c, width=w, anchor="center")

        vsb = ttk.Scrollbar(win, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side="left", fill="both", expand=True, padx=(10, 0), pady=(0, 10))
        vsb.pack(side="right", fill="y", padx=(0, 10), pady=(0, 10))

        def reload():
            for item in tree.get_children():
                tree.delete(item)
            for row in self.db.get_history(limit=200):
                tree.insert("", "end", values=(
                    row["created_at"].replace("T", " "),
                    row["from_code"],
                    row["to_code"],
                    f'{row["amount"]:,.2f}',
                    f'{row["result"]:,.2f}',
                    f'{row["rate"]:.4f}',
                ))

        reload()

        def clear():
            if messagebox.askyesno("Очистка", "Удалить всю историю из базы?",
                                   parent=win):
                self.db.clear_history()
                reload()
                self.refresh_db_info()
                self.status_var.set("История очищена")

        bar = ttk.Frame(win)
        bar.pack(side="bottom", fill="x", padx=10, pady=(0, 10))
        ttk.Button(bar, text="Обновить", command=reload).pack(side="left")
        ttk.Button(bar, text="Очистить", command=clear).pack(side="left", padx=6)
        ttk.Button(bar, text="Закрыть", command=win.destroy).pack(side="right")

    # ---------- окно курсов (редактируем БД) ----------
    def show_rates(self):
        win = tk.Toplevel(self.root)
        win.title("Курсы валют")
        win.geometry("360x320")
        win.transient(self.root)
        win.grab_set()

        ttk.Label(win, text="Курсы к RUB (можно менять)",
                  font=("Arial", 12, "bold")).pack(anchor="w", padx=10, pady=8)

        frame = ttk.Frame(win)
        frame.pack(fill="both", expand=True, padx=10)

        entries = {}
        for i, (code, rate) in enumerate(self.rates.items()):
            ttk.Label(frame, text=code, width=6).grid(row=i, column=0, sticky="w", pady=3)
            var = tk.StringVar(value=str(rate))
            ttk.Entry(frame, textvariable=var, width=14
                      ).grid(row=i, column=1, sticky="w", pady=3)
            ttk.Label(frame, text="RUB").grid(row=i, column=2, sticky="w", padx=4)
            entries[code] = var

        def save():
            changed = {}
            for code, var in entries.items():
                raw = var.get().strip().replace(",", ".")
                try:
                    new_rate = float(raw)
                except ValueError:
                    messagebox.showerror("Ошибка", f"{code}: «{raw}» — не число",
                                         parent=win)
                    return
                if new_rate <= 0:
                    messagebox.showerror("Ошибка", f"{code}: курс должен быть > 0",
                                         parent=win)
                    return
                if new_rate != self.rates[code]:
                    changed[code] = new_rate

            if not changed:
                win.destroy()
                return

            try:
                for code, rate in changed.items():
                    self.db.update_rate(code, rate)
                self.rates = self.db.get_rates()
                self.refresh_db_info()
                self.status_var.set(f"Курсы обновлены: {', '.join(changed)}")
                self.live_preview()
            except sqlite3.Error as e:
                messagebox.showerror("База данных",
                                     f"Не удалось обновить курсы:\n{e}", parent=win)
                return
            win.destroy()

        bar = ttk.Frame(win)
        bar.pack(fill="x", padx=10, pady=10)
        ttk.Button(bar, text="Сохранить", command=save).pack(side="left")
        ttk.Button(bar, text="Отмена", command=win.destroy).pack(side="right")

    # ---------- закрытие ----------
    def on_close(self):
        self.db.close()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    try:
        ttk.Style().theme_use("clam")
    except tk.TclError:
        pass

    try:
        db = DatabaseManager(DB_FILE)
    except sqlite3.Error as e:
        messagebox.showerror("База данных", f"Не удалось открыть БД:\n{e}")
        raise SystemExit(1)

    app = CurrencyConverter(root, db)
    root.mainloop()