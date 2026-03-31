"""BridgeApp - CustomTkinter GUI for LMU Bridge V4"""

from __future__ import annotations

import threading

import customtkinter as ctk

from bridge.bridge_core import BridgeCore

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("dark-blue")

COLORS = {
    "bg": "#0B0F19",
    "card": "#151B2B",
    "accent": "#6366F1",
    "accent_hover": "#4F46E5",
    "success": "#10B981",
    "danger": "#EF4444",
    "warning": "#F59E0B",
    "debug": "#A855F7",
    "text": "#F8FAFC",
    "text_dim": "#64748B",
}


class BridgeApp(ctk.CTk):
    """CustomTkinter GUI wrapping BridgeCore.

    All bridge logic is delegated to BridgeCore.
    The GUI handles only input collection, threading auth/start calls,
    and displaying log messages + status updates.
    """

    def __init__(self, config: dict) -> None:
        super().__init__()
        self.config = config
        self.configure(fg_color=COLORS["bg"])
        self.title("LMU Bridge V4")
        self.geometry("450x700")
        self.resizable(False, False)

        self.logic = BridgeCore(
            config,
            log_callback=self._log_message,
            status_callback=self._set_status_text,
        )

        self._build_ui()

        # Pre-fill fields from config
        if config.get("lineup_name"):
            self.ent_lineup.insert(0, config["lineup_name"])
        if config.get("driver_pseudo"):
            self.ent_pseudo.insert(0, config["driver_pseudo"])

    # ──────────────────────────────────────────────
    # UI Construction
    # ──────────────────────────────────────────────

    def _build_ui(self) -> None:
        # Header
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(pady=(30, 20))
        ctk.CTkLabel(header, text="FBT RACING",
                     font=("Montserrat", 32, "bold"),
                     text_color=COLORS["text"]).pack()
        ctk.CTkLabel(header, text="SECURE TELEMETRY BRIDGE",
                     font=("Roboto", 12, "bold"),
                     text_color=COLORS["accent"]).pack(pady=(0, 10))

        # Main card
        card = ctk.CTkFrame(self, fg_color=COLORS["card"], corner_radius=15)
        card.pack(fill="both", expand=True, padx=20, pady=(0, 20))

        # Inputs
        self.ent_lineup = ctk.CTkEntry(
            card, placeholder_text="ID LineUp (Nom Team)",
            height=45, border_width=0, fg_color=COLORS["bg"])
        self.ent_lineup.pack(fill="x", padx=20, pady=(20, 10))

        self.ent_pseudo = ctk.CTkEntry(
            card, placeholder_text="Votre Pseudo (Compte)",
            height=45, border_width=0, fg_color=COLORS["bg"])
        self.ent_pseudo.pack(fill="x", padx=20, pady=(0, 10))

        self.ent_password = ctk.CTkEntry(
            card, placeholder_text="Mot de passe Compte",
            height=45, border_width=0, fg_color=COLORS["bg"], show="*")
        self.ent_password.pack(fill="x", padx=20, pady=(0, 20))

        # Toggles
        self.sw_analysis = ctk.CTkSwitch(
            card, text="ENREGISTRER POUR ANALYSE",
            progress_color=COLORS["success"])
        self.sw_analysis.pack(pady=5)
        if self.config.get("enable_analysis"):
            self.sw_analysis.select()

        self.sw_debug = ctk.CTkSwitch(
            card, text="MODE DEBUG (LOGS)",
            progress_color=COLORS["debug"],
            command=self._toggle_debug)
        self.sw_debug.pack(pady=5)

        # Connect button (visible by default)
        self.btn_start = ctk.CTkButton(
            card, text="CONNEXION & START", height=50,
            font=("Segoe UI", 14, "bold"),
            fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"],
            command=self._on_start)
        self.btn_start.pack(fill="x", padx=20, pady=(20, 10))

        # Disconnect button (hidden by default)
        self.btn_stop = ctk.CTkButton(
            card, text="DECONNEXION", height=40,
            font=("Segoe UI", 12, "bold"),
            fg_color=COLORS["danger"], hover_color="#DC2626",
            command=self._on_stop)

        # Log textbox
        self.log_textbox = ctk.CTkTextbox(
            card, height=150, fg_color="#000000",
            text_color="#4ADE80", font=("Consolas", 10))
        self.log_textbox.pack(fill="both", expand=True, padx=20, pady=(10, 20))
        self.log_textbox.configure(state="disabled")

        # Status label at bottom
        self.lbl_status = ctk.CTkLabel(
            self, text="LOGIN REQUIRED",
            font=("Consolas", 12, "bold"),
            text_color=COLORS["text_dim"])
        self.lbl_status.pack(side="bottom", pady=10)

    # ──────────────────────────────────────────────
    # Event handlers
    # ──────────────────────────────────────────────

    def _toggle_debug(self) -> None:
        import logging
        level = logging.DEBUG if self.sw_debug.get() == 1 else logging.INFO
        logging.getLogger().setLevel(level)
        self._log_message(f"Mode Debug: {'ACTIVE' if self.sw_debug.get() == 1 else 'DESACTIVE'}")

    def _on_start(self) -> None:
        lineup = self.ent_lineup.get().strip()
        pseudo = self.ent_pseudo.get().strip()
        pwd = self.ent_password.get().strip()

        if not lineup or not pseudo or not pwd:
            self.lbl_status.configure(
                text="CHAMPS REQUIS (ID, Pseudo, MDP) !",
                text_color=COLORS["warning"])
            return

        self.btn_start.pack_forget()
        self.btn_stop.pack(fill="x", padx=20, pady=(20, 10))
        self.ent_lineup.configure(state="disabled")
        self.ent_pseudo.configure(state="disabled")
        self.ent_password.configure(state="disabled")

        threading.Thread(
            target=self._auth_and_start,
            args=(lineup, pseudo, pwd, self.sw_analysis.get() == 1),
            daemon=True,
        ).start()

    def _auth_and_start(self, lineup: str, pseudo: str, pwd: str, analysis: bool) -> None:
        self._log_message("Authentification...")
        if self.logic.authenticate(pseudo, pwd):
            self._log_message("IDENTIFICATION OK")
            self.logic.start(lineup, pseudo, analysis)
        else:
            self._log_message("ECHEC AUTHENTIFICATION")
            self.after(0, self._reset_ui)

    def _on_stop(self) -> None:
        self.btn_stop.configure(text="ARRET EN COURS...", state="disabled")
        threading.Thread(target=self._async_stop, daemon=True).start()

    def _async_stop(self) -> None:
        self.logic.stop()
        self.after(0, self._reset_ui)

    def _reset_ui(self) -> None:
        self.btn_stop.pack_forget()
        self.btn_stop.configure(text="DECONNEXION", state="normal")
        self.btn_start.pack(fill="x", padx=20, pady=(20, 10))
        self.ent_lineup.configure(state="normal")
        self.ent_pseudo.configure(state="normal")
        self.ent_password.configure(state="normal")
        self._log_message("--- SESSION TERMINEE ---")

    # ──────────────────────────────────────────────
    # Callbacks (called from bridge thread → must use after())
    # ──────────────────────────────────────────────

    def _log_message(self, msg: str) -> None:
        self.after(0, lambda: self._log_safe(msg))

    def _log_safe(self, msg: str) -> None:
        self.log_textbox.configure(state="normal")
        self.log_textbox.insert("end", f"> {msg}\n")
        self.log_textbox.see("end")
        self.log_textbox.configure(state="disabled")

    def _set_status_text(self, text: str, color: str) -> None:
        self.after(0, lambda: self.lbl_status.configure(text=text, text_color=color))
