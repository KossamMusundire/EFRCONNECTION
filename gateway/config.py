"""Configuration loaded from environment / .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    gateway_host: str
    gateway_port: int
    api_key: str
    esocket_host: str
    esocket_port: int
    terminal_id: str
    currency_code: str
    interface_version: str
    namespace: str
    purchase_timeout_seconds: float
    connect_timeout_seconds: float
    amount_minor_units: int
    mock: bool
    sqlite_path: Path


def load_settings() -> Settings:
    sqlite = Path(os.getenv("SQLITE_PATH", "data/verifone.db"))
    if not sqlite.is_absolute():
        sqlite = ROOT / sqlite
    return Settings(
        gateway_host=os.getenv("GATEWAY_HOST", "0.0.0.0"),
        gateway_port=int(os.getenv("GATEWAY_PORT", "5000")),
        api_key=os.getenv("GATEWAY_API_KEY", ""),
        esocket_host=os.getenv("ESOCKET_HOST", "192.168.1.50"),
        esocket_port=int(os.getenv("ESOCKET_PORT", "15000")),
        terminal_id=os.getenv("ESOCKET_TERMINAL_ID", "CTPTST01"),
        currency_code=os.getenv("ESOCKET_CURRENCY_CODE", "840"),
        interface_version=os.getenv("ESOCKET_INTERFACE_VERSION", "1"),
        namespace=os.getenv(
            "ESOCKET_NAMESPACE",
            "http://www.mosaicsoftware.com/Postilion/eSocket.POS/",
        ),
        purchase_timeout_seconds=float(os.getenv("PURCHASE_TIMEOUT_SECONDS", "120")),
        connect_timeout_seconds=float(os.getenv("CONNECT_TIMEOUT_SECONDS", "10")),
        amount_minor_units=int(os.getenv("AMOUNT_MINOR_UNITS", "100")),
        mock=_bool("ESOCKET_MOCK", False),
        sqlite_path=sqlite,
    )
