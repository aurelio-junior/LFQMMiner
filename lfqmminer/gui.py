"""Janela do LFQMMiner (desktop, tkinter — já vem com o Python no Windows).

Três abas, poucos botões:
  Extrair        adicionar PDFs -> Extrair dados -> Abrir Excel / Abrir pasta
  Revisão        item por item: Está certo / Corrigir / Descartar / Ver no PDF
  Configurações  chaves da IA grátis, Crossref, pasta de saída
"""

from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import config
from .controller import Controller, open_path

NAVY = "#1f3a5f"
NAVY2 = "#2b4c78"
GREEN = "#2e7d5b"
GREEN_DARK = "#256a4c"
GREEN_SOFT = "#e8f5ee"
AMBER = "#b26a00"
AMBER_SOFT = "#fff4e5"
BG = "#f6f8fb"
INK = "#1c2430"
MUTED = "#5f6b7a"
LINE = "#e3e8ef"
FONT = "Segoe UI" if sys.platform.startswith("win") else "Helvetica"

FIELDS = [
    ("compound_id", "ID do composto"), ("compound_name", "Nome do composto"), ("isolation", "Isolamento"),
    ("activity", "Atividade"), ("target", "Alvo / modelo"), ("measure", "Tipo de medida"),
    ("operator", "Operador"), ("value", "Valor"), ("error", "Erro (±)"), ("unit", "Unidade"),
    ("categorical", "Resultado categórico"), ("concentration", "Concentração"), ("conditions", "Condições"),
]
ISOLATION_OPTIONS = ["isolado", "padrão/controle", "derivado sintético", "identificado sem isolamento",
                     "apenas citado", "incerto"]


def _dpi_awareness() -> None:
    if sys.platform.startswith("win"):
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


class App:
    def __init__(self) -> None:
        _dpi_awareness()
        self.ctl = Controller()
        self.root = self._make_root()
        self.root.title("LFQMMiner")
        self.root.geometry("1180x800")
        self.root.minsize(900, 620)
        self.root.configure(bg=BG)
        self._style()
        self._header()
        self.nb = ttk.Notebook(self.root, style="Main.TNotebook")
        self.nb.pack(fill="both", expand=True, padx=18, pady=(10, 16))
        self.tab_ext = ttk.Frame(self.nb, style="Bg.TFrame", padding=18)
        self.tab_rev = ttk.Frame(self.nb, style="Bg.TFrame", padding=18)
        self.tab_cfg = ttk.Frame(self.nb, style="Bg.TFrame", padding=18)
        self.nb.add(self.tab_ext, text="  Extrair  ")
        self.nb.add(self.tab_rev, text="  Revisão  ")
        self.nb.add(self.tab_cfg, text="  Configurações  ")
        self.nb.bind("<<NotebookTabChanged>>", self._on_tab)
        self._build_extract()
        self._build_review()
        self._build_settings()
        self.review_items: list[dict] = []
        self._refresh_files()
        self._show_summary()
        self._update_badge()
        self.root.after(300, self._poll)

    # ------------------------------------------------------------------ base
    def _make_root(self):
        try:
            from tkinterdnd2 import TkinterDnD  # arrastar-e-soltar (opcional)

            root = TkinterDnD.Tk()
            self.dnd = True
            return root
        except Exception:
            self.dnd = False
            return tk.Tk()

    def _style(self) -> None:
        s = ttk.Style(self.root)
        try:
            s.theme_use("clam")
        except tk.TclError:
            pass
        self.root.option_add("*Font", (FONT, 10))
        s.configure(".", background=BG, foreground=INK, font=(FONT, 10))
        s.configure("Bg.TFrame", background=BG)
        s.configure("Card.TFrame", background="white", relief="solid", borderwidth=1)
        s.configure("Card.TLabel", background="white")
        s.configure("Muted.TLabel", background=BG, foreground=MUTED)
        s.configure("CardMuted.TLabel", background="white", foreground=MUTED)
        s.configure("H2.TLabel", background=BG, font=(FONT, 15, "bold"), foreground=INK)
        s.configure("H3.TLabel", background="white", font=(FONT, 12, "bold"), foreground=INK)
        s.configure("Stat.TLabel", background=GREEN_SOFT, font=(FONT, 20, "bold"), foreground=NAVY, anchor="center")
        s.configure("StatCap.TLabel", background=GREEN_SOFT, foreground=MUTED, anchor="center")
        s.configure("StatW.TLabel", background=AMBER_SOFT, font=(FONT, 20, "bold"), foreground=AMBER, anchor="center")
        s.configure("StatWCap.TLabel", background=AMBER_SOFT, foreground=MUTED, anchor="center")
        s.configure("Main.TNotebook", background=BG, borderwidth=0)
        s.configure("Main.TNotebook.Tab", font=(FONT, 11), padding=(14, 7), background="#e9eef5", foreground=NAVY)
        s.map("Main.TNotebook.Tab", background=[("selected", "white")], foreground=[("selected", NAVY)])
        s.configure("Primary.TButton", background=GREEN, foreground="white", font=(FONT, 11, "bold"),
                    padding=(18, 9), borderwidth=0)
        s.map("Primary.TButton", background=[("disabled", "#a9c9b8"), ("active", GREEN_DARK)])
        s.configure("Big.TButton", background=GREEN, foreground="white", font=(FONT, 13, "bold"),
                    padding=(34, 12), borderwidth=0)
        s.map("Big.TButton", background=[("disabled", "#a9c9b8"), ("active", GREEN_DARK)])
        s.configure("Secondary.TButton", background="white", foreground=NAVY, padding=(14, 7), bordercolor="#c9d3e0")
        s.map("Secondary.TButton", background=[("active", "#eef3f9")])
        s.configure("Warn.TButton", background=AMBER, foreground="white", padding=(14, 7), borderwidth=0)
        s.map("Warn.TButton", background=[("active", "#965900")])
        s.configure("Ghost.TButton", background=BG, foreground=MUTED, padding=(12, 7))
        s.configure("green.Horizontal.TProgressbar", troughcolor="#e9eef5", background=GREEN, thickness=12)
        s.configure("Treeview", rowheight=28, font=(FONT, 10))
        s.configure("Treeview.Heading", font=(FONT, 10, "bold"))
        s.configure("TCheckbutton", background="white")

    def _header(self) -> None:
        bar = tk.Frame(self.root, bg=NAVY, height=64)
        bar.pack(fill="x")
        logo = tk.Canvas(bar, width=40, height=40, bg=NAVY, highlightthickness=0)
        logo.create_rectangle(2, 2, 38, 38, fill=GREEN, outline=GREEN)
        logo.create_polygon(14, 9, 26, 9, 26, 12, 24, 12, 24, 18, 31, 31, 9, 31, 16, 18, 16, 12, 14, 12,
                            fill="", outline="white", width=2)
        logo.pack(side="left", padx=(20, 10), pady=12)
        txt = tk.Frame(bar, bg=NAVY)
        txt.pack(side="left")
        tk.Label(txt, text="LFQMMiner", bg=NAVY, fg="white", font=(FONT, 16, "bold")).pack(anchor="w")
        tk.Label(txt, text="Compostos isolados e atividades, direto dos artigos", bg=NAVY, fg="#cfdbea",
                 font=(FONT, 9)).pack(anchor="w")

    def _card(self, parent, **pack) -> ttk.Frame:
        f = ttk.Frame(parent, style="Card.TFrame", padding=16)
        f.pack(fill=pack.pop("fill", "x"), expand=pack.pop("expand", False), pady=pack.pop("pady", (0, 12)), **pack)
        return f

    # ------------------------------------------------------------------ Extrair
    def _build_extract(self) -> None:
        t = self.tab_ext
        self.ai_banner = tk.Frame(t, bg=AMBER_SOFT, highlightbackground="#f6d7a7", highlightthickness=1)
        tk.Label(self.ai_banner, text="A IA ainda não está configurada: a extração funciona só com as regras e "
                                      "mais itens vão para a Revisão.", bg=AMBER_SOFT, fg="#6b4300").pack(
            side="left", padx=12, pady=8)
        ttk.Button(self.ai_banner, text="Configurar IA grátis", style="Secondary.TButton",
                   command=lambda: self.nb.select(self.tab_cfg)).pack(side="right", padx=8, pady=6)

        drop = tk.Frame(t, bg="white", highlightbackground="#b7c4d6", highlightthickness=2)
        drop.pack(fill="x", pady=(0, 10))
        self.drop = drop
        tk.Label(drop, text="📄", bg="white", font=(FONT, 26)).pack(pady=(18, 0))
        hint = "Arraste aqui os PDFs dos artigos e dos suplementos" if self.dnd else \
            "Adicione os PDFs dos artigos e dos suplementos"
        tk.Label(drop, text=hint, bg="white", fg=NAVY2, font=(FONT, 13, "bold")).pack()
        tk.Label(drop, text="(pode misturar artigos e suplementos, de qualquer revista ou idioma)", bg="white",
                 fg=MUTED).pack(pady=(2, 8))
        btns = tk.Frame(drop, bg="white")
        btns.pack(pady=(0, 18))
        ttk.Button(btns, text="Adicionar PDFs", style="Primary.TButton", command=self._pick).pack(side="left", padx=4)
        ttk.Button(btns, text="Adicionar pasta", style="Secondary.TButton", command=self._pick_dir).pack(side="left",
                                                                                                         padx=4)
        if self.dnd:
            from tkinterdnd2 import DND_FILES

            drop.drop_target_register(DND_FILES)
            drop.dnd_bind("<<Drop>>", self._on_drop)

        lst = ttk.Frame(t, style="Bg.TFrame")
        lst.pack(fill="x")
        self.files_box = tk.Listbox(lst, height=6, activestyle="none", relief="flat", highlightthickness=1,
                                    highlightbackground=LINE, selectbackground="#dbe7f5", selectforeground=INK,
                                    font=(FONT, 10))
        self.files_box.pack(side="left", fill="x", expand=True)
        side = ttk.Frame(lst, style="Bg.TFrame")
        side.pack(side="left", padx=(8, 0), anchor="n")
        ttk.Button(side, text="Remover", style="Ghost.TButton", command=self._remove).pack(fill="x")
        ttk.Button(side, text="Limpar", style="Ghost.TButton", command=self._clear).pack(fill="x", pady=(4, 0))

        self.btn_start = ttk.Button(t, text="Extrair dados", style="Big.TButton", command=self._start)
        self.btn_start.pack(pady=14)

        self.prog_frame = ttk.Frame(t, style="Bg.TFrame")
        self.prog = ttk.Progressbar(self.prog_frame, style="green.Horizontal.TProgressbar", maximum=100)
        self.prog.pack(fill="x")
        self.prog_msg = ttk.Label(self.prog_frame, text="", style="Muted.TLabel")
        self.prog_msg.pack(anchor="w", pady=(4, 0))
        self.log_box = tk.Text(self.prog_frame, height=6, font=("Consolas", 9), relief="flat", bg="#f0f3f7",
                               fg=MUTED, wrap="word")
        self.log_box.pack(fill="x", pady=(6, 0))

        self.done = ttk.Frame(t, style="Card.TFrame", padding=16)
        ttk.Label(self.done, text="Pronto!", style="H3.TLabel").pack(anchor="w")
        stats = tk.Frame(self.done, bg="white")
        stats.pack(fill="x", pady=10)
        self.stat_vars = {}
        for i, (k, cap, warn) in enumerate([("artigos", "artigos", False), ("isolados", "compostos isolados", False),
                                            ("ok", "linhas na planilha", False), ("revisar", "para revisar", True)]):
            cell = tk.Frame(stats, bg=AMBER_SOFT if warn else GREEN_SOFT)
            cell.grid(row=0, column=i, sticky="nsew", padx=5)
            stats.columnconfigure(i, weight=1)
            v = tk.StringVar(value="0")
            self.stat_vars[k] = v
            ttk.Label(cell, textvariable=v, style="StatW.TLabel" if warn else "Stat.TLabel").pack(fill="x", pady=(8, 0))
            ttk.Label(cell, text=cap, style="StatWCap.TLabel" if warn else "StatCap.TLabel").pack(fill="x", pady=(0, 8))
        acts = tk.Frame(self.done, bg="white")
        acts.pack(fill="x")
        ttk.Button(acts, text="Abrir Excel", style="Primary.TButton", command=self._open_excel).pack(side="left")
        ttk.Button(acts, text="Abrir pasta (Excel + CSV)", style="Secondary.TButton",
                   command=self._open_folder).pack(side="left", padx=8)
        self.btn_go_review = ttk.Button(acts, text="Revisar agora", style="Warn.TButton",
                                        command=lambda: self.nb.select(self.tab_rev))
        self.articles_txt = tk.Text(self.done, height=8, relief="flat", bg="white", wrap="word", font=(FONT, 10))
        self.articles_txt.pack(fill="both", expand=True, pady=(12, 0))
        self.articles_txt.tag_configure("t", font=(FONT, 10, "bold"))
        self.articles_txt.tag_configure("m", foreground=MUTED)
        self.articles_txt.tag_configure("w", foreground=AMBER)

    def _pick(self) -> None:
        paths = filedialog.askopenfilenames(title="Escolha os PDFs", filetypes=[("PDF", "*.pdf"), ("Todos", "*.*")])
        self._add(list(paths))

    def _pick_dir(self) -> None:
        d = filedialog.askdirectory(title="Escolha uma pasta com PDFs")
        if d:
            self._add([d])

    def _on_drop(self, event) -> None:
        self._add(list(self.root.tk.splitlist(event.data)))

    def _add(self, paths: list[str]) -> None:
        if not paths:
            return
        problems = self.ctl.add_files(paths)
        self._refresh_files()
        if problems:
            messagebox.showwarning("Alguns arquivos não foram adicionados", "\n".join(problems[:15]))

    def _remove(self) -> None:
        sel = self.files_box.curselection()
        if sel:
            self.ctl.remove_file(sel[0])
            self._refresh_files()

    def _clear(self) -> None:
        self.ctl.clear_files()
        self._refresh_files()

    def _refresh_files(self) -> None:
        self.files_box.delete(0, "end")
        for p in self.ctl.files:
            try:
                size = p.stat().st_size
                s = f"{size / 1048576:.1f} MB" if size > 1048576 else f"{max(1, size // 1024)} KB"
            except OSError:
                s = "?"
            self.files_box.insert("end", f"  {p.name}    ({s})")
        n = len(self.ctl.files)
        self.btn_start.configure(text=f"Extrair dados ({n} PDF{'s' if n != 1 else ''})" if n else "Extrair dados",
                                 state="normal" if n and not self.ctl.running else "disabled")
        if self.ctl.ai_configured():
            self.ai_banner.pack_forget()
        else:
            self.ai_banner.pack(fill="x", pady=(0, 10), before=self.drop)

    def _start(self) -> None:
        err = self.ctl.start()
        if err:
            messagebox.showinfo("LFQMMiner", err)
            return
        self.done.pack_forget()
        self.prog["value"] = 1
        self.prog_msg.configure(text="Começando...")
        self.log_box.delete("1.0", "end")
        self.prog_frame.pack(fill="x", pady=(0, 10))
        self.btn_start.configure(state="disabled")

    def _poll(self) -> None:
        try:
            while True:
                ev = self.ctl.events.get_nowait()
                if "teste_provedor" in ev:
                    r = ev["resultado"]
                    st = self.key_status.get(ev["teste_provedor"])
                    if st is not None and st.winfo_exists():
                        msg = f"✓ {r['msg']} — modelo: {r.get('model', '')}" if r.get("ok") else f"✗ {r.get('msg')}"
                        st.configure(text=msg, fg=GREEN if r.get("ok") else "#b42318")
                    continue
                if "pct" in ev:
                    self.prog["value"] = max(float(self.prog["value"]), float(ev["pct"]))
                if ev.get("msg"):
                    self.prog_msg.configure(text=ev["msg"])
                    self.log_box.insert("end", ev["msg"] + "\n")
                    self.log_box.see("end")
                if ev.get("done"):
                    if ev.get("error"):
                        messagebox.showerror("Não foi possível concluir",
                                             f"{ev['error']}\n\nO registro foi salvo na pasta de resultados.")
                    else:
                        self.prog_frame.pack_forget()
                        self._show_summary()
                        self._update_badge()
                    self._refresh_files()
        except queue.Empty:
            pass
        self.root.after(300, self._poll)

    def _show_summary(self) -> None:
        s = self.ctl.summary()
        if not s["artigos"]:
            return
        for k, v in self.stat_vars.items():
            v.set(str(s["total"].get(k, 0)))
        if s["total"]["revisar"]:
            self.btn_go_review.pack(side="left")
        else:
            self.btn_go_review.pack_forget()
        tx = self.articles_txt
        tx.configure(state="normal")
        tx.delete("1.0", "end")
        for a in s["artigos"]:
            tx.insert("end", (a["titulo"] or a["key"]) + "\n", "t")
            tx.insert("end", f"{a['doi'] or 'sem DOI'} · {a['doi_status']} · {a['tipo']}\n"
                             f"{a['isolados']} isolados · {a['ok']} na planilha · {a['revisar']} para revisar · "
                             f"{a['outros']} outros compostos · {a['segundos']} s\n", "m")
            for w in a["avisos"]:
                tx.insert("end", "⚠ " + w + "\n", "w")
            tx.insert("end", "\n")
        tx.configure(state="disabled")
        self.done.pack(fill="both", expand=True)

    def _open_excel(self) -> None:
        p = self.ctl.paths.get("excel")
        if p and Path(p).exists():
            open_path(p)
        else:
            messagebox.showinfo("LFQMMiner", "Planilha não encontrada.")

    def _open_folder(self) -> None:
        if self.ctl.out_dir and self.ctl.out_dir.exists():
            open_path(self.ctl.out_dir)
        else:
            open_path(self.ctl.settings.out)

    # ------------------------------------------------------------------ Revisão
    def _build_review(self) -> None:
        t = self.tab_rev
        top = ttk.Frame(t, style="Bg.TFrame")
        top.pack(fill="x")
        ttk.Label(top, text="Revisão", style="H2.TLabel").pack(side="left")
        ttk.Button(top, text="Abrir outra extração...", style="Ghost.TButton",
                   command=self._open_other).pack(side="right")
        ttk.Label(t, text="Confira cada item no artigo. “Está certo” manda para a planilha; “Corrigir” deixa "
                          "ajustar antes; “Descartar” tira da planilha. A planilha é atualizada na hora.",
                  style="Muted.TLabel", wraplength=1000).pack(anchor="w", pady=(2, 10))

        pane = ttk.PanedWindow(t, orient="vertical")
        pane.pack(fill="both", expand=True)
        lf = ttk.Frame(pane, style="Bg.TFrame")
        cols = ("composto", "info", "onde", "motivo")
        self.tree = ttk.Treeview(lf, columns=cols, show="tree headings", selectmode="browse", height=9)
        self.tree.heading("#0", text="Artigo")
        self.tree.heading("composto", text="Composto")
        self.tree.heading("info", text="Informação extraída")
        self.tree.heading("onde", text="Onde")
        self.tree.heading("motivo", text="Por que revisar")
        self.tree.column("#0", width=170, stretch=False)
        self.tree.column("composto", width=200)
        self.tree.column("info", width=260)
        self.tree.column("onde", width=170)
        self.tree.column("motivo", width=330)
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._show_item())
        pane.add(lf, weight=3)

        det = ttk.Frame(pane, style="Card.TFrame", padding=14)
        self.det_title = ttk.Label(det, text="Selecione um item acima", style="H3.TLabel")
        self.det_title.pack(anchor="w")
        self.det_sub = ttk.Label(det, text="", style="CardMuted.TLabel")
        self.det_sub.pack(anchor="w")
        self.det_info = ttk.Label(det, text="", style="Card.TLabel", font=(FONT, 12, "bold"), foreground=NAVY)
        self.det_info.pack(anchor="w", pady=(8, 0))
        self.det_where = ttk.Label(det, text="", style="CardMuted.TLabel", wraplength=1050)
        self.det_where.pack(anchor="w", pady=(4, 0))
        self.det_snip = tk.Text(det, height=4, relief="flat", bg="#f7f9fc", wrap="word", font=(FONT, 10),
                                padx=10, pady=8)
        self.det_snip.pack(fill="x", pady=8)
        self.det_why = ttk.Label(det, text="", style="Card.TLabel", foreground=AMBER, wraplength=1050)
        self.det_why.pack(anchor="w")
        acts = tk.Frame(det, bg="white")
        acts.pack(fill="x", pady=(10, 0))
        self.btn_ok = ttk.Button(acts, text="✓  Está certo", style="Primary.TButton",
                                 command=lambda: self._decide("confirmar"))
        self.btn_fix = ttk.Button(acts, text="Corrigir...", style="Secondary.TButton", command=self._fix)
        self.btn_drop = ttk.Button(acts, text="Descartar", style="Ghost.TButton",
                                   command=lambda: self._decide("descartar"))
        self.btn_view = ttk.Button(acts, text="Ver no PDF", style="Secondary.TButton", command=self._view)
        for b in (self.btn_ok, self.btn_fix, self.btn_drop):
            b.pack(side="left", padx=(0, 8))
        self.btn_view.pack(side="right")
        self._set_actions(False)
        pane.add(det, weight=2)
        self.review_empty = ttk.Label(t, text="Nada para revisar. 👍", style="Muted.TLabel", font=(FONT, 13))

    def _on_tab(self, _e=None) -> None:
        if self.nb.select() == str(self.tab_rev):
            self._load_review()
        elif self.nb.select() == str(self.tab_cfg):
            self._load_settings()
        elif self.nb.select() == str(self.tab_ext):
            self._refresh_files()

    def _update_badge(self) -> None:
        n = len(self.ctl.review_items())
        self.nb.tab(self.tab_rev, text=f"  Revisão ({n})  " if n else "  Revisão  ")

    def _load_review(self) -> None:
        self.review_items = self.ctl.review_items()
        self.tree.delete(*self.tree.get_children())
        parents: dict[str, str] = {}
        for i, it in enumerate(self.review_items):
            art = it["artigo"]
            if art not in parents:
                parents[art] = self.tree.insert("", "end", text=art[:40], open=True)
            name = " ".join(x for x in [it["composto"], f"({it['id']})" if it["id"] else ""] if x) or "—"
            where = f"p. {it['pagina']}" + (f", l. {it['linha']}" if it["linha"] else "") + \
                    (f", {it['tabela']}" if it["tabela"] else "")
            info = " · ".join(x for x in [it["info"], it["alvo"]] if x) or it["atividade"]
            self.tree.insert(parents[art], "end", iid=f"it{i}", text="",
                             values=(name, info, where, "; ".join(it["motivos"])))
        self._update_badge()
        if self.review_items:
            self.review_empty.pack_forget()
            first = f"it0"
            self.tree.selection_set(first)
            self.tree.see(first)
        else:
            self.review_empty.pack(pady=20)
            self._show_item()

    def _current(self) -> dict | None:
        sel = self.tree.selection()
        if not sel or not sel[0].startswith("it"):
            return None
        i = int(sel[0][2:])
        return self.review_items[i] if i < len(self.review_items) else None

    def _set_actions(self, on: bool) -> None:
        for b in (self.btn_ok, self.btn_fix, self.btn_drop, self.btn_view):
            b.configure(state="normal" if on else "disabled")

    def _show_item(self) -> None:
        it = self._current()
        self.det_snip.configure(state="normal")
        self.det_snip.delete("1.0", "end")
        if not it:
            self.det_title.configure(text="Selecione um item acima")
            for w in (self.det_sub, self.det_info, self.det_where, self.det_why):
                w.configure(text="")
            self.det_snip.configure(state="disabled")
            self._set_actions(False)
            return
        name = " ".join(x for x in [it["composto"], f"({it['id']})" if it["id"] else ""] if x) or \
            "Composto não identificado"
        self.det_title.configure(text=name)
        self.det_sub.configure(text=f"Isolamento: {it['isolamento']}" if it["isolamento"] else "")
        info = " · ".join(x for x in [it["info"], it["alvo"], it["atividade"]] if x)
        self.det_info.configure(text=info or "(sem valor)")
        where = [it["arquivo"]]
        if it["pagina"]:
            where.append(f"página {it['pagina']}" + (f" (impressa {it['pagina_impressa']})"
                                                     if it["pagina_impressa"] else ""))
        if it["linha"]:
            where.append(f"linha {it['linha']}" + (f"–{it['linha_fim']}" if it["linha_fim"] and
                                                    it["linha_fim"] != it["linha"] else ""))
        if it["tabela"]:
            where.append(it["tabela"] + (f', coluna "{it["coluna"]}"' if it["coluna"] else ""))
        self.det_where.configure(text="Extraído de: " + " · ".join(where) + f"   ·   por {it['metodo'] or 'regra'}")
        self.det_snip.insert("1.0", it["trecho"] or it["trecho_isolamento"] or "(sem trecho)")
        self.det_snip.configure(state="disabled")
        self.det_why.configure(text="Por que revisar: " + ("; ".join(it["motivos"]) or "confira"))
        self._set_actions(True)
        self.btn_view.configure(state="normal" if it["pagina"] else "disabled")

    def _decide(self, decision: str, fields: dict | None = None) -> None:
        it = self._current()
        if not it:
            return
        sel = self.tree.selection()[0]
        nxt = self.tree.next(sel) or self.tree.prev(sel)
        warn = self.ctl.decide(it["key"], decision, fields)
        if warn:
            messagebox.showwarning("LFQMMiner", warn)
        # remove da lista sem recarregar tudo
        parent = self.tree.parent(sel)
        self.tree.delete(sel)
        if parent and not self.tree.get_children(parent):
            self.tree.delete(parent)
            nxt = self.tree.get_children()[0] if self.tree.get_children() else ""
            if nxt:
                kids = self.tree.get_children(nxt)
                nxt = kids[0] if kids else ""
        n_left = sum(len(self.tree.get_children(p)) for p in self.tree.get_children())
        self.nb.tab(self.tab_rev, text=f"  Revisão ({n_left})  " if n_left else "  Revisão  ")
        if nxt and self.tree.exists(nxt):
            self.tree.selection_set(nxt)
            self.tree.see(nxt)
        else:
            self._show_item()
            if not n_left:
                self.review_empty.pack(pady=20)
        self._show_summary()

    def _fix(self) -> None:
        it = self._current()
        if not it:
            return
        win = tk.Toplevel(self.root)
        win.title("Corrigir item")
        win.configure(bg="white")
        win.transient(self.root)
        frm = tk.Frame(win, bg="white", padx=18, pady=14)
        frm.pack(fill="both", expand=True)
        tk.Label(frm, text="Corrija o que estiver errado e clique em Salvar.", bg="white", fg=MUTED).grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 8))
        entries: dict[str, tk.Variable] = {}
        for i, (k, label) in enumerate(FIELDS):
            r, c = 1 + i // 2, (i % 2) * 2
            tk.Label(frm, text=label, bg="white", fg=MUTED).grid(row=r, column=c, sticky="e", padx=(0, 6), pady=3)
            v = tk.StringVar(value=str(it["campos"].get(k) or ""))
            if k == "isolation":
                w = ttk.Combobox(frm, textvariable=v, values=ISOLATION_OPTIONS, width=34)
            else:
                w = ttk.Entry(frm, textvariable=v, width=36)
            w.grid(row=r, column=c + 1, sticky="w", pady=3, padx=(0, 14))
            entries[k] = v
        tk.Label(frm, text="Trecho do artigo:", bg="white", fg=MUTED).grid(row=9, column=0, sticky="ne", pady=(10, 0))
        sn = tk.Text(frm, height=4, width=90, wrap="word", bg="#f7f9fc", relief="flat")
        sn.insert("1.0", it["trecho"] or "")
        sn.configure(state="disabled")
        sn.grid(row=9, column=1, columnspan=3, sticky="w", pady=(10, 0))
        bt = tk.Frame(frm, bg="white")
        bt.grid(row=10, column=0, columnspan=4, sticky="e", pady=(14, 0))

        def save() -> None:
            fields = {k: v.get() for k, v in entries.items()}
            win.destroy()
            self._decide("corrigir", fields)

        ttk.Button(bt, text="Ver no PDF", style="Secondary.TButton", command=self._view).pack(side="left", padx=4)
        ttk.Button(bt, text="Cancelar", style="Ghost.TButton", command=win.destroy).pack(side="left", padx=4)
        ttk.Button(bt, text="Salvar correção", style="Primary.TButton", command=save).pack(side="left", padx=4)

    def _view(self) -> None:
        it = self._current()
        if not it or not it["pagina"]:
            return
        try:
            img, top = self.ctl.page_image(it["arquivo"], int(it["pagina"]), int(it["linha"] or 0),
                                           int(it["linha_fim"] or 0))
        except Exception as e:
            messagebox.showerror("LFQMMiner", f"Não foi possível mostrar a página: {e}")
            return
        from PIL import ImageTk

        win = tk.Toplevel(self.root)
        win.title(f"{it['arquivo']} — página {it['pagina']}, linha {it['linha'] or '?'}")
        win.geometry(f"{min(img.size[0] + 40, 1100)}x{min(img.size[1] + 40, 900)}")
        cv = tk.Canvas(win, bg="#eef1f5", highlightthickness=0)
        vs = ttk.Scrollbar(win, orient="vertical", command=cv.yview)
        hs = ttk.Scrollbar(win, orient="horizontal", command=cv.xview)
        cv.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        vs.pack(side="right", fill="y")
        hs.pack(side="bottom", fill="x")
        cv.pack(fill="both", expand=True)
        photo = ImageTk.PhotoImage(img)
        cv.create_image(10, 10, image=photo, anchor="nw")
        cv.image = photo  # mantém a referência
        cv.configure(scrollregion=(0, 0, img.size[0] + 20, img.size[1] + 20))
        if top:
            win.update_idletasks()
            cv.yview_moveto(max(0.0, (top - 150) / (img.size[1] + 20)))
        win.bind("<MouseWheel>", lambda e: cv.yview_scroll(int(-e.delta / 120), "units"))
        win.bind("<Escape>", lambda e: win.destroy())

    def _open_other(self) -> None:
        d = filedialog.askdirectory(title="Escolha a pasta de uma extração (extracao_...)",
                                    initialdir=str(self.ctl.settings.out))
        if not d:
            return
        if self.ctl.open_folder(d):
            self._load_review()
            self._show_summary()
        else:
            messagebox.showwarning("LFQMMiner", "Essa pasta não tem uma extração do LFQMMiner (extracao.json).")

    # ------------------------------------------------------------------ Configurações
    def _build_settings(self) -> None:
        t = self.tab_cfg
        ttk.Label(t, text="Configurações", style="H2.TLabel").pack(anchor="w", pady=(0, 10))
        c1 = self._card(t)
        ttk.Label(c1, text="IA grátis (modelos open source na nuvem)", style="H3.TLabel").pack(anchor="w")
        ttk.Label(c1, text="Cole a chave de pelo menos um serviço. Com mais de um, o programa passa sozinho para o "
                           "próximo quando um chegar ao limite do dia. As chaves ficam cifradas neste computador.",
                  style="CardMuted.TLabel", wraplength=1000).pack(anchor="w", pady=(2, 8))
        self.prov_frame = tk.Frame(c1, bg="white")
        self.prov_frame.pack(fill="x")
        ttk.Label(c1, text="Mistral (modo grátis): os pedidos podem ser usados para treinar modelos, a menos que você "
                           "desligue isso no painel da Mistral. Só trechos dos artigos são enviados, nunca o PDF inteiro.",
                  style="CardMuted.TLabel", wraplength=1000).pack(anchor="w", pady=(8, 0))

        c2 = self._card(t)
        ttk.Label(c2, text="Outras opções", style="H3.TLabel").pack(anchor="w", pady=(0, 6))
        self.var_crossref = tk.BooleanVar(value=self.ctl.settings.crossref)
        self.var_ai = tk.BooleanVar(value=self.ctl.settings.use_ai)
        self.var_ocr = tk.BooleanVar(value=self.ctl.settings.ocr_scanned_pages)
        ttk.Checkbutton(c2, text="Conferir o DOI no Crossref (grátis, precisa de internet)",
                        variable=self.var_crossref).pack(anchor="w", pady=2)
        ttk.Checkbutton(c2, text="Usar IA na extração e na revisão", variable=self.var_ai).pack(anchor="w", pady=2)
        ttk.Checkbutton(c2, text="Ler páginas escaneadas (sem texto) com IA de visão — vão sempre para a Revisão",
                        variable=self.var_ocr).pack(anchor="w", pady=2)
        row = tk.Frame(c2, bg="white")
        row.pack(fill="x", pady=(10, 0))
        tk.Label(row, text="Pasta dos resultados:", bg="white", fg=MUTED).pack(side="left")
        self.var_out = tk.StringVar(value=str(self.ctl.settings.out))
        ttk.Entry(row, textvariable=self.var_out, width=70).pack(side="left", padx=8)
        ttk.Button(row, text="Escolher...", style="Secondary.TButton", command=self._pick_out).pack(side="left")
        bt = tk.Frame(c2, bg="white")
        bt.pack(fill="x", pady=(14, 0))
        ttk.Button(bt, text="Salvar", style="Primary.TButton", command=self._save_settings).pack(side="left")
        self.cfg_msg = tk.Label(bt, text="", bg="white", fg=GREEN)
        self.cfg_msg.pack(side="left", padx=10)
        ttk.Label(t, text=f"LFQMMiner {config.VERSION} — LFQMM/Unifal", style="Muted.TLabel").pack(anchor="w")
        self.key_vars: dict[str, tk.StringVar] = {}
        self.key_status: dict[str, tk.Label] = {}

    def _load_settings(self) -> None:
        for w in self.prov_frame.winfo_children():
            w.destroy()
        self.key_vars, self.key_status = {}, {}
        for i, p in enumerate(self.ctl.providers()):
            r = i * 2
            name = tk.Frame(self.prov_frame, bg="white")
            name.grid(row=r, column=0, sticky="w", pady=(8, 0))
            tk.Label(name, text=p["nome"], bg="white", font=(FONT, 10, "bold")).pack(anchor="w")
            link = tk.Label(name, text="criar chave grátis ↗", bg="white", fg=NAVY2, cursor="hand2",
                            font=(FONT, 9, "underline"))
            link.pack(anchor="w")
            link.bind("<Button-1>", lambda e, url=p["site"]: webbrowser.open(url))
            v = tk.StringVar()
            self.key_vars[p["id"]] = v
            ent = ttk.Entry(self.prov_frame, textvariable=v, show="•", width=58)
            ent.grid(row=r, column=1, padx=10, pady=(8, 0), sticky="we")
            ttk.Button(self.prov_frame, text="Testar", style="Secondary.TButton",
                       command=lambda pid=p["id"]: self._test(pid)).grid(row=r, column=2, pady=(8, 0))
            ttk.Button(self.prov_frame, text="Apagar chave", style="Ghost.TButton",
                       command=lambda pid=p["id"]: self._del_key(pid)).grid(row=r, column=3, padx=6, pady=(8, 0))
            st = tk.Label(self.prov_frame, bg="white", fg=MUTED, font=(FONT, 9),
                          text=f"chave salva ({p['mascara']}) — cole outra para trocar" if p["tem_chave"] else
                          f"sem chave (formato: {p['dica']})")
            st.grid(row=r + 1, column=1, columnspan=3, sticky="w", padx=10)
            self.key_status[p["id"]] = st
        self.prov_frame.columnconfigure(1, weight=1)

    def _save_keys(self) -> None:
        self.ctl.save_keys({k: v.get() for k, v in self.key_vars.items()})
        for v in self.key_vars.values():
            v.set("")

    def _test(self, pid: str) -> None:
        self._save_keys()
        st = self.key_status[pid]
        st.configure(text="testando...", fg=MUTED)

        def work() -> None:
            try:
                r = self.ctl.test_provider(pid)
            except Exception as e:
                r = {"ok": False, "msg": str(e)}
            # a tela só é mexida pela thread principal (via fila lida em _poll)
            self.ctl.events.put({"teste_provedor": pid, "resultado": r})

        threading.Thread(target=work, daemon=True).start()

    def _del_key(self, pid: str) -> None:
        if messagebox.askyesno("LFQMMiner", "Apagar a chave salva deste serviço?"):
            self.ctl.remove_key(pid)
            self._load_settings()
            self._refresh_files()

    def _pick_out(self) -> None:
        d = filedialog.askdirectory(title="Pasta dos resultados", initialdir=self.var_out.get())
        if d:
            self.var_out.set(d)

    def _save_settings(self) -> None:
        self._save_keys()
        s = self.ctl.settings
        s.crossref = bool(self.var_crossref.get())
        s.use_ai = bool(self.var_ai.get())
        s.ocr_scanned_pages = bool(self.var_ocr.get())
        s.output_dir = self.var_out.get().strip()
        try:
            _ = s.out
        except OSError as e:
            messagebox.showerror("LFQMMiner", f"Não foi possível usar essa pasta: {e}")
            return
        self.ctl.save_settings()
        self.cfg_msg.configure(text="Salvo ✓")
        self.root.after(2500, lambda: self.cfg_msg.configure(text=""))
        self._load_settings()
        self._refresh_files()

    # ------------------------------------------------------------------
    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    App().run()
