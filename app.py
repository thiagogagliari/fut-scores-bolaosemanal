from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import ipaddress
import smtplib
import ssl
from email.message import EmailMessage
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from html import escape as escape_html
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Generator
from urllib.parse import parse_qs, urlencode, urlparse, urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "futscores.sqlite3"
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
SESSION_SECONDS = 60 * 60 * 24 * 14
PASSWORD_ITERATIONS = 240_000
PIX_QR_MAX_BYTES = 512_000
ADMIN_FEE_PERCENT = 10
LONG_COMPETITION_FEE_PERCENT = 15
DB_INTEGRITY_ERRORS: tuple[type[Exception], ...] = (sqlite3.IntegrityError,)
BRAZIL_TIMEZONE = ZoneInfo("America/Sao_Paulo")
LEGACY_SCORING_VERSION = 1
CURRENT_SCORING_VERSION = 2
AGE_DECLARATION_VERSION = "2026-12-23"

TEAMS = [
    "Alemanha", "América/MG", "Arsenal", "Atalanta", "Athletic Club",
    "Athletico/PR", "Atlético Mineiro", "Atlético/GO", "Auxerre", "Avaí",
    "Bahia", "Barcelona", "Botafogo", "Botafogo/PB", "Botafogo/SP", "Brasil",
    "Brusque", "Bétis", "CRB", "Cagliari", "Ceará", "Chapecoense", "Chelsea",
    "Chéquia", "Como", "Corinthians", "Coritiba", "Criciúma", "Cruzeiro",
    "Crystal Palace", "Cuiabá", "Dinamarca", "Escócia", "Eslovênia",
    "Espanha", "Ferroviária/SP", "Flamengo", "Fluminense", "Fortaleza",
    "Goiás", "Grécia", "Grêmio", "Holanda", "Internacional", "Juventude/RS",
    "Juventus", "Liverpool", "Londrina", "Manchester City", "Manchester Utd",
    "Marseille", "Milan", "Mirassol", "Monaco", "Náutico/PE", "Noruega",
    "Nottingham Forest", "Palmeiras", "Paysandu/PA", "Portugal", "PSG",
    "RB Bragantino", "Real Madrid", "Santos", "Sevilla", "Sport/PE",
    "São Paulo/SP", "Vasco da Gama", "Vila Nova/GO", "Vitória/BA",
]

DEMO_MEMBERS = [
    ("Antonio", "Flamengo"),
    ("Bruno Silva", "Ceará"),
    ("Carlos Eduardo", "Corinthians"),
    ("Diego Sales", "Flamengo"),
    ("Ednei", "Ceará"),
    ("GUILHERME", "Flamengo"),
    ("Helber Marques", "Fluminense"),
    ("Kayki wendel", "Ceará"),
    ("Lelê", "Ceará"),
    ("Marcelo", "Flamengo"),
    ("Paulo eduardo", "Ceará"),
    ("Rafa Torcedor", "Palmeiras"),
    ("Samuel Santos", "Fortaleza"),
    ("Thiago Gagliari", "Ceará"),
]

WEEK_TWO_MATCHES = [
    ("2026-10-17T11:00:00-03:00", "Ceará", "Corinthians"),
    ("2026-10-17T16:00:00-03:00", "Flamengo", "Palmeiras"),
    ("2026-10-17T18:30:00-03:00", "Bahia", "Internacional"),
    ("2026-10-17T21:00:00-03:00", "Santos", "Fluminense"),
    ("2026-10-18T11:00:00-03:00", "Botafogo", "Vasco da Gama"),
    ("2026-10-18T16:00:00-03:00", "São Paulo/SP", "Fortaleza"),
    ("2026-10-18T16:00:00-03:00", "Grêmio", "Cruzeiro"),
    ("2026-10-18T16:00:00-03:00", "Vitória/BA", "Mirassol"),
    ("2026-10-18T18:30:00-03:00", "Atlético Mineiro", "RB Bragantino"),
    ("2026-10-18T18:30:00-03:00", "Juventude/RS", "Ceará"),
    ("2026-10-18T20:00:00-03:00", "Arsenal", "Liverpool"),
    ("2026-10-18T20:00:00-03:00", "Barcelona", "Real Madrid"),
    ("2026-10-18T20:00:00-03:00", "Milan", "Juventus"),
    ("2026-10-18T20:00:00-03:00", "Manchester City", "Chelsea"),
]

WEEK_ONE_MATCHES = [
    ("2026-10-10T11:00:00-03:00", "Palmeiras", "Ceará", 2, 0),
    ("2026-10-10T16:00:00-03:00", "Corinthians", "Santos", 1, 1),
    ("2026-10-10T18:30:00-03:00", "Flamengo", "Bahia", 3, 1),
    ("2026-10-10T21:00:00-03:00", "Fluminense", "Botafogo", 0, 1),
    ("2026-10-11T11:00:00-03:00", "Internacional", "Grêmio", 1, 0),
    ("2026-10-11T16:00:00-03:00", "Cruzeiro", "Vasco da Gama", 2, 2),
    ("2026-10-11T16:00:00-03:00", "Fortaleza", "São Paulo/SP", 0, 2),
    ("2026-10-11T18:30:00-03:00", "Atlético Mineiro", "Vitória/BA", 2, 1),
    ("2026-10-11T18:30:00-03:00", "RB Bragantino", "Juventude/RS", 1, 0),
    ("2026-10-11T20:00:00-03:00", "Liverpool", "Arsenal", 1, 1),
    ("2026-10-11T20:00:00-03:00", "Real Madrid", "Barcelona", 2, 1),
    ("2026-10-11T20:00:00-03:00", "Juventus", "Milan", 0, 0),
    ("2026-10-11T20:00:00-03:00", "Chelsea", "Manchester City", 1, 2),
    ("2026-10-11T20:00:00-03:00", "Mirassol", "Botafogo", 1, 1),
]


class PostgresRow(dict[str, object]):
    def __getitem__(self, key: str | int) -> object:
        if isinstance(key, int):
            return tuple(self.values())[key]
        return super().__getitem__(key)


def postgres_row_factory(cursor: Any) -> Any:
    if cursor.description is None:
        return lambda values: values
    columns = [column.name for column in cursor.description]
    return lambda values: PostgresRow(zip(columns, values))


class PostgresConnection:
    def __init__(self, connection: Any) -> None:
        self.connection = connection

    @staticmethod
    def _translate_sql(sql: str) -> str:
        ignore_conflicts = bool(re.match(r"\s*INSERT\s+OR\s+IGNORE\s+INTO\b", sql, re.I))
        sql = re.sub(
            r"\bINSERT\s+OR\s+IGNORE\s+INTO\b",
            "INSERT INTO",
            sql,
            flags=re.I,
        )
        sql = re.sub(
            r"\b([A-Za-z_][\w.]*)\s+COLLATE\s+NOCASE\b",
            r"LOWER(\1)",
            sql,
            flags=re.I,
        )
        sql = re.sub(
            r"julianday\(([^()]*)\)",
            r"CAST(\1 AS TIMESTAMPTZ)",
            sql,
            flags=re.I,
        )
        sql = sql.replace("?", "%s")
        if ignore_conflicts:
            sql = sql.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
        return sql

    def execute(self, sql: str, parameters: object = ()) -> Any:
        return self.connection.execute(self._translate_sql(sql), parameters)

    def executemany(self, sql: str, parameters: object) -> Any:
        cursor = self.connection.cursor()
        cursor.executemany(self._translate_sql(sql), parameters)
        return cursor


@contextmanager
def connect_db() -> Generator[Any, None, None]:
    if os.environ.get("VERCEL") == "1" and not DATABASE_URL:
        raise RuntimeError("Configure DATABASE_URL para usar PostgreSQL na Vercel.")
    if DATABASE_URL:
        try:
            import psycopg
        except ImportError as exc:
            raise RuntimeError(
                "Instale as dependências de requirements.txt para usar PostgreSQL."
            ) from exc

        global DB_INTEGRITY_ERRORS
        DB_INTEGRITY_ERRORS = (sqlite3.IntegrityError, psycopg.IntegrityError)
        with psycopg.connect(DATABASE_URL, row_factory=postgres_row_factory) as connection:
            yield PostgresConnection(connection)
        return

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
    )
    return f"{salt.hex()}:{digest.hex()}"


def password_matches(password: str, stored_hash: str) -> bool:
    try:
        salt_hex, expected = stored_hash.split(":", 1)
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex),
            PASSWORD_ITERATIONS,
        ).hex()
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def outcome(home: int, away: int) -> int:
    return (home > away) - (home < away)


def score_points(
    prediction: tuple[int, int],
    result: tuple[int, int],
    scoring_version: int = CURRENT_SCORING_VERSION,
    underdog_bonus: bool = False,
) -> int:
    return sum(
        points
        for _, points in score_breakdown(
            prediction, result, scoring_version, underdog_bonus
        )
    )


def score_breakdown(
    prediction: tuple[int, int],
    result: tuple[int, int],
    scoring_version: int = CURRENT_SCORING_VERSION,
    underdog_bonus: bool = False,
) -> list[tuple[str, int]]:
    predicted_home, predicted_away = prediction
    actual_home, actual_away = result
    breakdown = []
    if outcome(predicted_home, predicted_away) == outcome(actual_home, actual_away):
        breakdown.append(("Resultado correto", 3))
    if predicted_home == actual_home:
        breakdown.append(
            ("Gols do mandante", 1 if scoring_version == LEGACY_SCORING_VERSION else 2)
        )
    if predicted_away == actual_away:
        breakdown.append(
            ("Gols do visitante", 1 if scoring_version == LEGACY_SCORING_VERSION else 2)
        )
    if predicted_home - predicted_away == actual_home - actual_away:
        breakdown.append(
            ("Diferença de gols", 1 if scoring_version == LEGACY_SCORING_VERSION else 3)
        )
    if scoring_version == LEGACY_SCORING_VERSION:
        if (predicted_home, predicted_away) == (actual_home, actual_away):
            return [("Placar exato", 10)]
    elif underdog_bonus:
        breakdown.append(("Bônus do azarão", 5))
    return breakdown


def qualifies_for_underdog_bonus(
    prediction: tuple[int, int],
    result: tuple[int, int],
    other_predictions: list[tuple[int, int]],
) -> bool:
    if not other_predictions or outcome(*prediction) != outcome(*result):
        return False
    predicted_result_count = sum(
        outcome(*other_prediction) == outcome(*result)
        for other_prediction in other_predictions
    )
    return predicted_result_count * 100 < len(other_predictions) * 10


POSTGRES_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS users (
        id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
        name TEXT NOT NULL,
        email TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        team TEXT NOT NULL,
        phone TEXT,
        pix_key TEXT,
        role TEXT NOT NULL DEFAULT 'player' CHECK(role IN ('player', 'admin')),
        is_blocked INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP::text)
    )""",
    """CREATE TABLE IF NOT EXISTS sessions (
        token TEXT PRIMARY KEY,
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        expires_at BIGINT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS competitions (
        id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
        name TEXT NOT NULL,
        season TEXT NOT NULL,
        round_count INTEGER NOT NULL CHECK(round_count BETWEEN 1 AND 100),
        status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'finished')),
        prize_pool_cents BIGINT NOT NULL CHECK(prize_pool_cents >= 0),
        entry_fee_cents BIGINT NOT NULL DEFAULT 5000 CHECK(entry_fee_cents >= 0),
        payout_percentages TEXT NOT NULL DEFAULT '[100]',
        logo_data_url TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS competition_participants (
        competition_id BIGINT NOT NULL REFERENCES competitions(id) ON DELETE CASCADE,
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        requested_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP::text),
        paid INTEGER NOT NULL DEFAULT 0 CHECK(paid IN (0, 1)),
        paid_at TEXT,
        PRIMARY KEY (competition_id, user_id)
    )""",
    """CREATE TABLE IF NOT EXISTS rounds (
        id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
        name TEXT NOT NULL,
        date_range TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('active', 'finished')),
        prize_cents BIGINT NOT NULL DEFAULT 500,
        scoring_version INTEGER NOT NULL DEFAULT 2,
        competition_id BIGINT REFERENCES competitions(id) ON DELETE SET NULL,
        competition_round_number INTEGER,
        admin_fee_percent INTEGER NOT NULL DEFAULT 0,
        payout_percentages TEXT NOT NULL DEFAULT '[100]'
    )""",
    """CREATE TABLE IF NOT EXISTS tournaments (
        id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
        name TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS matches (
        id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
        round_id BIGINT NOT NULL REFERENCES rounds(id) ON DELETE CASCADE,
        tournament_id BIGINT REFERENCES tournaments(id) ON DELETE SET NULL,
        starts_at TEXT NOT NULL,
        home_team TEXT NOT NULL,
        away_team TEXT NOT NULL,
        home_result INTEGER,
        away_result INTEGER,
        result_updated_at TEXT,
        cancelled BOOLEAN NOT NULL DEFAULT FALSE,
        is_final BOOLEAN NOT NULL DEFAULT FALSE,
        sofascore_id TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS picks (
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        match_id BIGINT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
        home_score INTEGER NOT NULL CHECK(home_score BETWEEN 0 AND 20),
        away_score INTEGER NOT NULL CHECK(away_score BETWEEN 0 AND 20),
        PRIMARY KEY (user_id, match_id)
    )""",
    """CREATE TABLE IF NOT EXISTS round_boosters (
        round_id BIGINT NOT NULL REFERENCES rounds(id) ON DELETE CASCADE,
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        match_id BIGINT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
        PRIMARY KEY (round_id, user_id)
    )""",
    """CREATE TABLE IF NOT EXISTS payments (
        round_id BIGINT NOT NULL REFERENCES rounds(id) ON DELETE CASCADE,
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        paid INTEGER NOT NULL DEFAULT 0 CHECK(paid IN (0, 1)),
        paid_at TEXT,
        PRIMARY KEY (round_id, user_id)
    )""",
    """CREATE TABLE IF NOT EXISTS winner_verifications (
        round_id BIGINT NOT NULL REFERENCES rounds(id) ON DELETE CASCADE,
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        code TEXT NOT NULL UNIQUE,
        PRIMARY KEY (round_id, user_id)
    )""",
    """CREATE TABLE IF NOT EXISTS prize_payouts (
        round_id BIGINT NOT NULL REFERENCES rounds(id) ON DELETE CASCADE,
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        amount_cents BIGINT NOT NULL CHECK(amount_cents >= 0),
        paid_at TEXT NOT NULL,
        PRIMARY KEY (round_id, user_id)
    )""",
    """CREATE TABLE IF NOT EXISTS teams (
        id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
        name TEXT NOT NULL,
        crest_url TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS app_settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS admin_audit_log (
        id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
        actor_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
        actor_name TEXT NOT NULL,
        action TEXT NOT NULL,
        entity_type TEXT NOT NULL,
        entity_id TEXT NOT NULL,
        details TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP::text)
    )""",
    """CREATE TABLE IF NOT EXISTS wallet_deposits (
        id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        amount_cents BIGINT NOT NULL CHECK(amount_cents BETWEEN 100 AND 100000000),
        method TEXT NOT NULL CHECK(method IN ('pix', 'manual')),
        payment_reference TEXT,
        status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'approved', 'rejected')),
        created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP::text),
        reviewed_at TEXT,
        reviewed_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
        admin_note TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS wallet_transactions (
        id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        amount_cents BIGINT NOT NULL CHECK(amount_cents <> 0),
        kind TEXT NOT NULL CHECK(kind IN ('deposit', 'manual_credit', 'prize', 'entry', 'adjustment')),
        description TEXT NOT NULL,
        deposit_id BIGINT UNIQUE REFERENCES wallet_deposits(id) ON DELETE SET NULL,
        reference_key TEXT UNIQUE,
        created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP::text),
        created_by BIGINT REFERENCES users(id) ON DELETE SET NULL
    )""",
    """CREATE TABLE IF NOT EXISTS wallet_withdrawals (
        id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
        amount_cents BIGINT NOT NULL CHECK(amount_cents BETWEEN 100 AND 100000000),
        pix_key TEXT NOT NULL,
        request_key TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'processing', 'approved', 'rejected')),
        created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP::text),
        claimed_at TEXT,
        reviewed_at TEXT,
        reviewed_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
        admin_note TEXT,
        payment_reference TEXT UNIQUE,
        UNIQUE(user_id, request_key)
    )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS wallet_withdrawals_one_open ON wallet_withdrawals(user_id) WHERE status IN ('pending', 'processing')",
    "CREATE UNIQUE INDEX IF NOT EXISTS users_email_lower_unique ON users (LOWER(email))",
    "CREATE UNIQUE INDEX IF NOT EXISTS teams_name_lower_unique ON teams (LOWER(name))",
    "CREATE UNIQUE INDEX IF NOT EXISTS tournaments_name_lower_unique ON tournaments (LOWER(name))",
    "CREATE UNIQUE INDEX IF NOT EXISTS competition_name_season_unique "
    "ON competitions (LOWER(name), LOWER(season))",
)


def create_postgres_schema(db: PostgresConnection) -> None:
    db.execute("SELECT pg_advisory_xact_lock(?)", (894_271_630,))
    for statement in POSTGRES_SCHEMA:
        db.execute(statement)
    db.execute("ALTER TABLE wallet_transactions ADD COLUMN IF NOT EXISTS reference_key TEXT")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS wallet_transactions_reference_unique ON wallet_transactions(reference_key) WHERE reference_key IS NOT NULL")
    db.execute(
        """
        ALTER TABLE matches ADD COLUMN IF NOT EXISTS tournament_id BIGINT
        REFERENCES tournaments(id) ON DELETE SET NULL
        """
    )
    db.execute(
        "ALTER TABLE matches ADD COLUMN IF NOT EXISTS cancelled BOOLEAN NOT NULL DEFAULT FALSE"
    )
    db.execute(
        "ALTER TABLE rounds ADD COLUMN IF NOT EXISTS scoring_version "
        "INTEGER NOT NULL DEFAULT 1"
    )
    db.execute(
        "ALTER TABLE rounds ADD COLUMN IF NOT EXISTS competition_id BIGINT "
        "REFERENCES competitions(id) ON DELETE SET NULL"
    )
    db.execute(
        "ALTER TABLE rounds ADD COLUMN IF NOT EXISTS competition_round_number INTEGER"
    )
    db.execute(
        "ALTER TABLE rounds ADD COLUMN IF NOT EXISTS admin_fee_percent "
        "INTEGER NOT NULL DEFAULT 0"
    )
    db.execute(
        "ALTER TABLE rounds ADD COLUMN IF NOT EXISTS payout_percentages "
        "TEXT NOT NULL DEFAULT '[100]'"
    )
    db.execute(
        "ALTER TABLE matches ADD COLUMN IF NOT EXISTS is_final "
        "BOOLEAN NOT NULL DEFAULT FALSE"
    )
    db.execute(
        "ALTER TABLE matches ADD COLUMN IF NOT EXISTS result_updated_at TEXT"
    )
    db.execute(
        "ALTER TABLE matches ADD COLUMN IF NOT EXISTS sofascore_id TEXT"
    )
    db.execute(
        "ALTER TABLE competitions ADD COLUMN IF NOT EXISTS entry_fee_cents "
        "BIGINT NOT NULL DEFAULT 5000"
    )
    db.execute("ALTER TABLE competitions ADD COLUMN IF NOT EXISTS logo_data_url TEXT")
    db.execute("ALTER TABLE rounds ADD COLUMN IF NOT EXISTS logo_data_url TEXT")
    db.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS one_final_match_per_round "
        "ON matches (round_id) WHERE is_final = TRUE"
    )
    db.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS competition_round_number_unique "
        "ON rounds (competition_id, competition_round_number) "
        "WHERE competition_id IS NOT NULL AND competition_round_number IS NOT NULL"
    )
    db.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS phone TEXT")
    db.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS pix_key TEXT")


def create_sqlite_schema(db: sqlite3.Connection) -> None:
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            team TEXT NOT NULL,
            phone TEXT,
            pix_key TEXT,
            role TEXT NOT NULL DEFAULT 'player' CHECK(role IN ('player', 'admin')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS competitions (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            season TEXT NOT NULL,
            round_count INTEGER NOT NULL CHECK(round_count BETWEEN 1 AND 100),
            status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'finished')),
            prize_pool_cents INTEGER NOT NULL CHECK(prize_pool_cents >= 0),
            entry_fee_cents INTEGER NOT NULL DEFAULT 5000 CHECK(entry_fee_cents >= 0),
            payout_percentages TEXT NOT NULL DEFAULT '[100]',
            logo_data_url TEXT,
            UNIQUE(name COLLATE NOCASE, season COLLATE NOCASE)
        );
        CREATE TABLE IF NOT EXISTS competition_participants (
            competition_id INTEGER NOT NULL REFERENCES competitions(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            requested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            paid INTEGER NOT NULL DEFAULT 0 CHECK(paid IN (0, 1)),
            paid_at TEXT,
            PRIMARY KEY (competition_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS rounds (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            date_range TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('active', 'finished')),
            prize_cents INTEGER NOT NULL DEFAULT 500,
            scoring_version INTEGER NOT NULL DEFAULT 2,
            competition_id INTEGER REFERENCES competitions(id) ON DELETE SET NULL,
            competition_round_number INTEGER,
            admin_fee_percent INTEGER NOT NULL DEFAULT 0,
            payout_percentages TEXT NOT NULL DEFAULT '[100]',
            logo_data_url TEXT
        );
        CREATE TABLE IF NOT EXISTS tournaments (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE
        );
        CREATE TABLE IF NOT EXISTS matches (
            id INTEGER PRIMARY KEY,
            round_id INTEGER NOT NULL REFERENCES rounds(id) ON DELETE CASCADE,
            tournament_id INTEGER REFERENCES tournaments(id) ON DELETE SET NULL,
            starts_at TEXT NOT NULL,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            home_result INTEGER,
            away_result INTEGER,
            result_updated_at TEXT,
            cancelled INTEGER NOT NULL DEFAULT 0,
            is_final INTEGER NOT NULL DEFAULT 0,
            sofascore_id TEXT
        );
        CREATE TABLE IF NOT EXISTS picks (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
            home_score INTEGER NOT NULL CHECK(home_score BETWEEN 0 AND 20),
            away_score INTEGER NOT NULL CHECK(away_score BETWEEN 0 AND 20),
            PRIMARY KEY (user_id, match_id)
        );
        CREATE TABLE IF NOT EXISTS round_boosters (
            round_id INTEGER NOT NULL REFERENCES rounds(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
            PRIMARY KEY (round_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS payments (
            round_id INTEGER NOT NULL REFERENCES rounds(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            paid INTEGER NOT NULL DEFAULT 0 CHECK(paid IN (0, 1)),
            paid_at TEXT,
            PRIMARY KEY (round_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS winner_verifications (
            round_id INTEGER NOT NULL REFERENCES rounds(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            code TEXT NOT NULL UNIQUE,
            PRIMARY KEY (round_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS prize_payouts (
            round_id INTEGER NOT NULL REFERENCES rounds(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            amount_cents INTEGER NOT NULL CHECK(amount_cents >= 0),
            paid_at TEXT NOT NULL,
            PRIMARY KEY (round_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS teams (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            crest_url TEXT
        );
        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS admin_audit_log (
            id INTEGER PRIMARY KEY,
            actor_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            actor_name TEXT NOT NULL,
            action TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            details TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS wallet_deposits (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            amount_cents INTEGER NOT NULL CHECK(amount_cents BETWEEN 100 AND 100000000),
            method TEXT NOT NULL CHECK(method IN ('pix', 'manual')),
            payment_reference TEXT,
            status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'approved', 'rejected')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            reviewed_at TEXT,
            reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            admin_note TEXT
        );
        CREATE TABLE IF NOT EXISTS wallet_withdrawals (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
        amount_cents INTEGER NOT NULL CHECK(amount_cents BETWEEN 100 AND 100000000),
        pix_key TEXT NOT NULL,
        request_key TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'processing', 'approved', 'rejected')),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        claimed_at TEXT,
        reviewed_at TEXT,
        reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
        admin_note TEXT,
        payment_reference TEXT UNIQUE,
        UNIQUE(user_id, request_key)
    );
        CREATE UNIQUE INDEX IF NOT EXISTS wallet_withdrawals_one_open
            ON wallet_withdrawals(user_id) WHERE status IN ('pending', 'processing');
        CREATE TABLE IF NOT EXISTS wallet_transactions (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            amount_cents INTEGER NOT NULL CHECK(amount_cents <> 0),
            kind TEXT NOT NULL CHECK(kind IN ('deposit', 'manual_credit', 'prize', 'entry', 'adjustment')),
            description TEXT NOT NULL,
            deposit_id INTEGER UNIQUE REFERENCES wallet_deposits(id) ON DELETE SET NULL,
            reference_key TEXT UNIQUE,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL
        );
        """
    )
    wallet_transaction_columns = {
        row["name"] for row in db.execute("PRAGMA table_info(wallet_transactions)")
    }
    if "reference_key" not in wallet_transaction_columns:
        db.execute("ALTER TABLE wallet_transactions ADD COLUMN reference_key TEXT")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS wallet_transactions_reference_unique ON wallet_transactions(reference_key) WHERE reference_key IS NOT NULL")
    competition_columns = {
        row["name"] for row in db.execute("PRAGMA table_info(competitions)")
    }
    if "entry_fee_cents" not in competition_columns:
        db.execute(
            "ALTER TABLE competitions ADD COLUMN entry_fee_cents "
            "INTEGER NOT NULL DEFAULT 5000"
        )
    match_columns = {row["name"] for row in db.execute("PRAGMA table_info(matches)")}
    if "tournament_id" not in match_columns:
        db.execute(
            """
            ALTER TABLE matches ADD COLUMN tournament_id INTEGER
            REFERENCES tournaments(id) ON DELETE SET NULL
            """
        )
    if "cancelled" not in match_columns:
        db.execute(
            "ALTER TABLE matches ADD COLUMN cancelled INTEGER NOT NULL DEFAULT 0"
        )
    if "sofascore_id" not in match_columns:
        db.execute("ALTER TABLE matches ADD COLUMN sofascore_id TEXT")
    columns = {row["name"] for row in db.execute("PRAGMA table_info(users)")}
    if "role" not in columns:
        db.execute(
            "ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'player'"
        )
    if "is_blocked" not in columns:
        db.execute(
            "ALTER TABLE users ADD COLUMN is_blocked INTEGER NOT NULL DEFAULT 0"
        )
    if "phone" not in columns:
        db.execute("ALTER TABLE users ADD COLUMN phone TEXT")
    if "pix_key" not in columns:
        db.execute("ALTER TABLE users ADD COLUMN pix_key TEXT")
    payment_columns = {
        row["name"] for row in db.execute("PRAGMA table_info(payments)")
    }
    if "paid_at" not in payment_columns:
        db.execute("ALTER TABLE payments ADD COLUMN paid_at TEXT")
    competition_columns = {row["name"] for row in db.execute("PRAGMA table_info(competitions)")}
    if "logo_data_url" not in competition_columns:
        db.execute("ALTER TABLE competitions ADD COLUMN logo_data_url TEXT")
    round_columns = {row["name"] for row in db.execute("PRAGMA table_info(rounds)")}
    if "scoring_version" not in round_columns:
        db.execute(
            "ALTER TABLE rounds ADD COLUMN scoring_version INTEGER NOT NULL DEFAULT 1"
        )
    if "competition_id" not in round_columns:
        db.execute(
            "ALTER TABLE rounds ADD COLUMN competition_id INTEGER "
            "REFERENCES competitions(id) ON DELETE SET NULL"
        )
    if "competition_round_number" not in round_columns:
        db.execute(
            "ALTER TABLE rounds ADD COLUMN competition_round_number INTEGER"
        )
    if "admin_fee_percent" not in round_columns:
        db.execute(
            "ALTER TABLE rounds ADD COLUMN admin_fee_percent INTEGER NOT NULL DEFAULT 0"
        )
    if "payout_percentages" not in round_columns:
        db.execute(
            "ALTER TABLE rounds ADD COLUMN payout_percentages TEXT NOT NULL DEFAULT '[100]'"
        )
    if "logo_data_url" not in round_columns:
        db.execute("ALTER TABLE rounds ADD COLUMN logo_data_url TEXT")
    match_columns = {row["name"] for row in db.execute("PRAGMA table_info(matches)")}
    if "is_final" not in match_columns:
        db.execute("ALTER TABLE matches ADD COLUMN is_final INTEGER NOT NULL DEFAULT 0")
    if "result_updated_at" not in match_columns:
        db.execute("ALTER TABLE matches ADD COLUMN result_updated_at TEXT")
    db.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS one_final_match_per_round "
        "ON matches (round_id) WHERE is_final = 1"
    )
    db.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS competition_round_number_unique "
        "ON rounds (competition_id, competition_round_number) "
        "WHERE competition_id IS NOT NULL AND competition_round_number IS NOT NULL"
    )
    db.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS competition_name_season_unique "
        "ON competitions (LOWER(name), LOWER(season))"
    )


def normalize_pool_logo_data_url(value: object) -> str | None:
    """Validate optional pool logo uploads (PNG/JPEG/WebP, max 512 KB)."""
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ValueError("Selecione uma logo PNG, JPG ou WebP válida.")
    header, separator, encoded = value.partition(",")
    match = re.fullmatch(r"data:(image/(?:png|jpeg|webp));base64", header, re.IGNORECASE)
    if not separator or match is None:
        raise ValueError("A logo deve estar no formato PNG, JPG ou WebP.")
    try:
        image_bytes = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("A imagem da logo está inválida.") from exc
    if len(image_bytes) > 512_000:
        raise ValueError("A logo deve ter no máximo 500 KB.")
    mime = match.group(1).lower()
    valid = ((mime == "image/png" and image_bytes.startswith(b"\x89PNG\r\n\x1a\n")) or
             (mime == "image/jpeg" and image_bytes.startswith(b"\xff\xd8\xff")) or
             (mime == "image/webp" and len(image_bytes) >= 12 and image_bytes[:4] == b"RIFF" and image_bytes[8:12] == b"WEBP"))
    if not valid:
        raise ValueError("O conteúdo do arquivo não corresponde ao formato da imagem.")
    return f"data:{mime};base64,{base64.b64encode(image_bytes).decode('ascii')}"


def normalize_pix_qr_data_url(value: object) -> str | None:
    if value == "":
        return None
    if not isinstance(value, str):
        raise ValueError("Selecione uma imagem PNG, JPG ou WebP para o QR Code.")
    header, separator, encoded = value.partition(",")
    match = re.fullmatch(
        r"data:(image/(?:png|jpeg|webp));base64",
        header,
        re.IGNORECASE,
    )
    if not separator or match is None:
        raise ValueError("O QR Code deve ser uma imagem PNG, JPG ou WebP válida.")
    try:
        image_bytes = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("A imagem do QR Code está inválida.") from exc
    if len(image_bytes) > PIX_QR_MAX_BYTES:
        raise ValueError("A imagem do QR Code deve ter no máximo 512 KB.")
    mime_type = match.group(1).lower()
    valid_signature = (
        mime_type == "image/png" and image_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    ) or (
        mime_type == "image/jpeg" and image_bytes.startswith(b"\xff\xd8\xff")
    ) or (
        mime_type == "image/webp"
        and len(image_bytes) >= 12
        and image_bytes[:4] == b"RIFF"
        and image_bytes[8:12] == b"WEBP"
    )
    if not valid_signature:
        raise ValueError("O formato do arquivo não corresponde à imagem enviada.")
    return f"data:{mime_type};base64,{base64.b64encode(image_bytes).decode('ascii')}"


def get_pix_payment_settings(db: Any) -> dict[str, str | None]:
    settings = {
        row["key"]: row["value"]
        for row in db.execute(
            """
            SELECT key, value FROM app_settings
            WHERE key IN ('pix_payment_key', 'pix_payment_qr')
            """
        )
    }
    return {
        "pixKey": settings.get("pix_payment_key") or None,
        "qrImageData": settings.get("pix_payment_qr") or None,
    }


def wallet_balance_cents(db: Any, user_id: int) -> int:
    row = db.execute(
        "SELECT COALESCE(SUM(amount_cents), 0) AS balance FROM wallet_transactions WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    return int(row["balance"] if row else 0)


def lock_wallet(db: Any, user_id: int) -> None:
    """Serialize all balance reductions and withdrawal transitions per account."""
    if isinstance(db, PostgresConnection):
        db.execute("SELECT id FROM users WHERE id = ? FOR UPDATE", (user_id,)).fetchone()
    elif not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")


def lock_pool(db: Any, round_id: int | None = None, competition_id: int | None = None) -> None:
    if isinstance(db, PostgresConnection):
        if competition_id is None and round_id is not None:
            row=db.execute("SELECT competition_id FROM rounds WHERE id=?", (round_id,)).fetchone()
            competition_id=row["competition_id"] if row else None
        key=f"futscores:competition:{competition_id}" if competition_id is not None else f"futscores:round:{round_id}"
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(?,0))", (key,)).fetchone()
    elif not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")


class SettlementError(ValueError):
    """A financially ambiguous closure must roll back, never issue partial credit."""


def install_settlement_guards(db: Any) -> None:
    # One immutable receipt per weekly pool or whole season. No historical backfill.
    db.execute("""CREATE TABLE IF NOT EXISTS pool_settlements (
        round_id BIGINT PRIMARY KEY NOT NULL REFERENCES rounds(id) ON DELETE RESTRICT,
        competition_id BIGINT UNIQUE REFERENCES competitions(id) ON DELETE RESTRICT,
        admin_id BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
        gross_cents BIGINT NOT NULL CHECK(gross_cents >= 0),
        commission_cents BIGINT NOT NULL CHECK(commission_cents >= 0),
        prize_cents BIGINT NOT NULL CHECK(prize_cents >= 0),
        eligible_ids TEXT NOT NULL,
        settled_at TEXT NOT NULL,
        CHECK(gross_cents = commission_cents + prize_cents)
    )""")

    # Protect settled financial and scoring inputs even for ordinary direct SQL.
    # The database owner can still disable triggers; keep DB credentials private.
    def round_guard(alias, field):
        return f"""EXISTS (SELECT 1 FROM pool_settlements s JOIN rounds r ON r.id={alias}.{field}
                    WHERE s.round_id=r.id OR s.competition_id=r.competition_id)"""
    def competition_guard(alias, field):
        return f"EXISTS (SELECT 1 FROM pool_settlements s WHERE s.competition_id={alias}.{field})"
    def ledger_guard(alias):
        ref = f"{alias}.reference_key"
        def has_prefix(prefix):
            # No literal % markers in SQL sent via psycopg's parameter adapter.
            return f"substr({ref},1,length({prefix}))=({prefix})"
        return f"""EXISTS (SELECT 1 FROM pool_settlements s WHERE
            {ref}='commission:round:'||s.round_id
            OR {ref}='commission:competition:'||s.competition_id
            OR {has_prefix("'prize:'||s.round_id||':'")}
            OR (s.competition_id IS NULL AND {has_prefix("'entry:round:'||s.round_id||':'")})
            OR {has_prefix("'entry:competition:'||s.competition_id||':'")})"""
    def changed(columns):
        return "(" + " OR ".join(f"OLD.{c} IS DISTINCT FROM NEW.{c}" for c in columns.split()) + ")"
    restrictions = [
        ("pool_settlements", "UPDATE", "TRUE"),
        ("pool_settlements", "DELETE", "TRUE"),
        ("admin_audit_log", "UPDATE", "OLD.action='pool_settled' OR NEW.action='pool_settled'"),
        ("admin_audit_log", "DELETE", "OLD.action='pool_settled'"),
        ("rounds", "UPDATE", f"({round_guard('OLD','id')} OR {competition_guard('NEW','competition_id')}) AND " +
         changed("id status prize_cents scoring_version competition_id competition_round_number admin_fee_percent payout_percentages")),
        ("rounds", "INSERT", competition_guard("NEW","competition_id")),
        ("rounds", "DELETE", round_guard("OLD","id")),
        ("competitions", "UPDATE", competition_guard("OLD","id") + " AND " +
         changed("id status round_count prize_pool_cents entry_fee_cents payout_percentages")),
        ("competitions", "DELETE", competition_guard("OLD","id")),
        ("matches", "UPDATE", f"({round_guard('OLD','round_id')} OR {round_guard('NEW','round_id')}) AND " +
         changed("id round_id starts_at home_result away_result cancelled is_final")),
    ]
    for table, guard in [
        ("matches", lambda a: round_guard(a,"round_id")),
        ("picks", lambda a: f"EXISTS (SELECT 1 FROM matches mm JOIN rounds r ON r.id=mm.round_id JOIN pool_settlements s ON s.round_id=r.id OR s.competition_id=r.competition_id WHERE mm.id={a}.match_id)"),
        ("round_boosters", lambda a: round_guard(a,"round_id")),
        ("payments", lambda a: round_guard(a,"round_id")),
        ("competition_participants", lambda a: competition_guard(a,"competition_id")),
        ("prize_payouts", lambda a: round_guard(a,"round_id")),
        ("wallet_transactions", ledger_guard),
    ]:
        restrictions.extend([(table, "INSERT", guard("NEW")), (table, "DELETE", guard("OLD"))])
        if table != "matches":
            if table == "payments":
                condition = changed("round_id user_id paid paid_at")
            elif table == "competition_participants":
                condition = changed("competition_id user_id paid paid_at")
            else:
                condition = "TRUE"
            restrictions.append((table, "UPDATE", f"({guard('OLD')} OR {guard('NEW')}) AND {condition}"))
    postgres = isinstance(db, PostgresConnection)
    if postgres:
        # Direct SQL writers must also serialize with the application's pool lock.
        # This closes the interval between reading a final result and committing
        # its settlement receipt. SQLite already serializes writers.
        db.execute("""CREATE OR REPLACE FUNCTION fs_lock_settlement_scope(rid BIGINT, cid BIGINT)
            RETURNS void LANGUAGE plpgsql AS $$
            BEGIN
              IF cid IS NULL AND rid IS NOT NULL THEN
                SELECT competition_id INTO cid FROM rounds WHERE id=rid;
              END IF;
              IF cid IS NOT NULL THEN
                PERFORM pg_advisory_xact_lock(hashtextextended('futscores:competition:'||cid,0));
              ELSIF rid IS NOT NULL THEN
                PERFORM pg_advisory_xact_lock(hashtextextended('futscores:round:'||rid,0));
              END IF;
            END; $$""")
        db.execute("""CREATE OR REPLACE FUNCTION fs_lock_settlement_reference(ref TEXT)
            RETURNS void LANGUAGE plpgsql AS $$
            DECLARE rid BIGINT; cid BIGINT;
            BEGIN
              IF ref ~ '^entry:round:[0-9]{1,18}:' OR ref ~ '^commission:round:[0-9]{1,18}$' THEN
                rid := split_part(ref,':',3)::BIGINT;
              ELSIF ref ~ '^entry:competition:[0-9]{1,18}:' OR ref ~ '^commission:competition:[0-9]{1,18}$' THEN
                cid := split_part(ref,':',3)::BIGINT;
              ELSIF ref ~ '^prize:[0-9]{1,18}:' THEN
                rid := split_part(ref,':',2)::BIGINT;
              END IF;
              PERFORM fs_lock_settlement_scope(rid,cid);
            END; $$""")

    def lock_statement(table, alias):
        if table == "rounds":
            return f"PERFORM fs_lock_settlement_scope({alias}.id,{alias}.competition_id);"
        if table == "competitions":
            return f"PERFORM fs_lock_settlement_scope(NULL,{alias}.id);"
        if table == "competition_participants":
            return f"PERFORM fs_lock_settlement_scope(NULL,{alias}.competition_id);"
        if table in ("matches","payments","prize_payouts","round_boosters"):
            return f"PERFORM fs_lock_settlement_scope({alias}.round_id,NULL);"
        if table == "picks":
            return f"PERFORM fs_lock_settlement_scope((SELECT round_id FROM matches WHERE id={alias}.match_id),NULL);"
        if table == "wallet_transactions":
            return f"PERFORM fs_lock_settlement_reference({alias}.reference_key);"
        return ""

    for table, event, condition in restrictions:
        name = f"fs_settled_{table}_{event.lower()}"
        if postgres:
            # PostgreSQL's || operator requires a text operand; the literals above
            # supply that operand. Each trigger only refers to the valid row images.
            ret = "OLD" if event == "DELETE" else "NEW"
            locks = " ".join(lock_statement(table,a) for a in
                             (("OLD","NEW") if event == "UPDATE" else (ret,)))
            db.execute(f"""CREATE OR REPLACE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN {locks} IF {condition} THEN
                    RAISE EXCEPTION 'FUTSCORES_SETTLEMENT_LOCKED' USING ERRCODE='23514';
                END IF; RETURN {ret}; END; $$""")
            db.execute(f"DROP TRIGGER IF EXISTS {name} ON {table}")
            db.execute(f"CREATE TRIGGER {name} BEFORE {event} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()")
        else:
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS {name} BEFORE {event} ON {table}
                WHEN {condition} BEGIN SELECT RAISE(ABORT,'FUTSCORES_SETTLEMENT_LOCKED'); END""")


def get_pool_settlement(db: Any, round_id: int | None = None, competition_id: int | None = None) -> Any:
    if competition_id is not None:
        return db.execute("SELECT * FROM pool_settlements WHERE competition_id=?", (competition_id,)).fetchone()
    return db.execute("""SELECT s.* FROM pool_settlements s JOIN rounds r ON r.id=?
        WHERE s.round_id=r.id OR s.competition_id=r.competition_id""", (round_id,)).fetchone()


def apply_settled_weekly_payouts(db: Any, round_id: int, standings: list) -> None:
    settled = get_pool_settlement(db, round_id=round_id)
    if not settled:
        return
    amounts = {r["user_id"]: int(r["amount_cents"]) for r in db.execute(
        "SELECT user_id,amount_cents FROM prize_payouts WHERE round_id=?", (round_id,))}
    for entry in standings:
        entry["payoutCents"] = amounts.get(entry["id"], 0)


def settlement_info(row: Any) -> dict[str, object] | None:
    if row is None:
        return None
    return {"settledAt": row["settled_at"], "grossCents": int(row["gross_cents"]),
            "commissionCents": int(row["commission_cents"]), "prizeCents": int(row["prize_cents"])}


def require_pool_results(db: Any, round_id: int, competition_id: int | None = None) -> None:
    where, value = ("r.competition_id=?", competition_id) if competition_id is not None else ("r.id=?", round_id)
    matches = db.execute(f"""SELECT m.starts_at,m.home_result,m.away_result
            FROM matches m JOIN rounds r ON r.id=m.round_id
            WHERE {where} AND m.cancelled=FALSE""", (value,)).fetchall()
    if not matches:
        raise SettlementError("Não é possível liquidar um bolão sem partidas válidas.")
    if any(not match_has_started(m["starts_at"]) or m["home_result"] is None or m["away_result"] is None for m in matches):
        raise SettlementError("Confira todos os resultados oficiais antes de encerrar e distribuir os valores.")


def archive_unfunded_other_weeklies(db: Any, except_round_id: int | None = None) -> None:
    # Serialize weekly activation/creation and lock each affected pool before checking it.
    if isinstance(db, PostgresConnection):
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended('futscores:weekly-catalog',0))").fetchone()
    elif not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    for r in db.execute("SELECT id,name FROM rounds WHERE status='active' AND competition_id IS NULL ORDER BY id").fetchall():
        rid = r["id"]
        if rid == except_round_id:
            continue
        lock_pool(db, round_id=rid)
        current = db.execute("SELECT status FROM rounds WHERE id=?", (rid,)).fetchone()
        if not current or current["status"] != "active":
            continue
        if db.execute("SELECT 1 FROM payments WHERE round_id=? AND paid=1 LIMIT 1", (rid,)).fetchone() or db.execute(
            "SELECT 1 FROM wallet_transactions WHERE kind='entry' AND reference_key LIKE ? LIMIT 1", (f"entry:round:{rid}:%",)
        ).fetchone():
            # Keep paid pools visible until their administrator explicitly closes them.
            continue
        db.execute("UPDATE rounds SET status='finished' WHERE id=? AND status='active'", (rid,))


def settle_pool(db: Any, round_id: int, competition_id: int | None, actor: tuple[int, str]) -> tuple[dict[str, object], list[int]]:
    """Call only in the explicit close transaction, after acquiring the pool lock.
    Any exception aborts closure, credits, receipt and audit together."""
    existing = get_pool_settlement(db, round_id, competition_id)
    if existing:
        return settlement_info(existing), []
    rr = db.execute("SELECT * FROM rounds WHERE id=?", (round_id,)).fetchone()
    if rr is None or rr["status"] != "finished":
        raise SettlementError("A rodada precisa estar encerrada para liquidar.")
    require_pool_results(db, round_id, competition_id)
    if competition_id is not None:
        comp = db.execute("SELECT * FROM competitions WHERE id=?", (competition_id,)).fetchone()
        fee = int(comp["entry_fee_cents"])
        prefix = f"entry:competition:{competition_id}:"
        scope = f"competition:{competition_id}"
        pay_table, pay_column, pay_id = "competition_participants", "competition_id", competition_id
    else:
        fee = int(rr["prize_cents"])
        prefix = f"entry:round:{round_id}:"
        scope = f"round:{round_id}"
        pay_table, pay_column, pay_id = "payments", "round_id", round_id
    # Stable ordering also avoids deadlocks between simultaneous pool settlements.
    pay_ids = {int(r["user_id"]) for r in db.execute(
        f"SELECT user_id FROM {pay_table} WHERE {pay_column}=? AND paid=1", (pay_id,)
    )}
    for uid in sorted(pay_ids):
        if isinstance(db, PostgresConnection):
            db.execute("SELECT id FROM users WHERE id=? FOR NO KEY UPDATE", (uid,)).fetchone()
        else:
            lock_wallet(db, uid)
    eligible_ids = eligible_round_user_ids(db, round_id)
    # Reconcile actual debited fees, not a client-supplied total or old paid flag.
    expected = {f"{prefix}{uid}": (uid, -fee) for uid in eligible_ids if fee > 0}
    actual = {r["reference_key"]: (int(r["user_id"]), int(r["amount_cents"]), r["kind"])
        for r in db.execute("SELECT user_id,amount_cents,kind,reference_key FROM wallet_transactions WHERE reference_key LIKE ?", (prefix + "%",))}
    if actual != {key: (uid, amount, "entry") for key, (uid, amount) in expected.items()}:
        raise SettlementError("Inscrições e débitos da carteira não conferem. Nenhum valor foi distribuído; revise os pagamentos antes de encerrar.")
    if db.execute("""SELECT 1 FROM prize_payouts p JOIN rounds r ON r.id=p.round_id
        WHERE r.id=? OR r.competition_id=? LIMIT 1""", (round_id, competition_id)).fetchone() or db.execute(
        "SELECT 1 FROM wallet_transactions WHERE reference_key LIKE ? OR reference_key=? LIMIT 1",
        (f"prize:{round_id}:%", f"commission:{scope}")).fetchone():
        raise SettlementError("Existem pagamentos anteriores neste bolão. Confira o histórico antes de liquidar para evitar duplicidade.")
    summary = make_finished_round_summary(db, rr, actor[0], redistribute_vacant=True)
    if summary is None:
        raise SettlementError("Não foi possível apurar a classificação final. Revise os resultados.")
    gross, commission, net = (int(summary[key]) for key in ("grossPoolCents","adminFeeCents","poolCents"))
    winners = summary["winners"]
    total = sum(int(w["payoutCents"]) for w in winners)
    if gross != len(eligible_ids)*fee or commission < 0 or net < 0 or gross != commission+net:
        raise SettlementError("A arrecadação e a classificação não conferem com os débitos. Revise as inscrições.")
    if total != net:
        raise SettlementError("Não há palpiteiro elegível para distribuir todo o prêmio. Confira a classificação antes de encerrar; nenhum saldo foi movimentado.")
    if any(int(w["id"]) not in eligible_ids or int(w["payoutCents"]) <= 0 for w in winners):
        raise SettlementError("A classificação contém uma premiação inválida.")
    paid_at = datetime.now(timezone.utc).isoformat()
    title = f"{comp['name']} {comp['season']}" if competition_id is not None else rr["name"]
    for winner in winners:
        uid, amount = int(winner["id"]), int(winner["payoutCents"])
        db.execute("INSERT INTO prize_payouts(round_id,user_id,amount_cents,paid_at) VALUES (?,?,?,?)",
                   (round_id,uid,amount,paid_at))
        db.execute("""INSERT INTO wallet_transactions(user_id,amount_cents,kind,description,reference_key,created_by)
            VALUES (?,?,'prize',?,?,?)""", (uid,amount,f"Premiação do bolão {title}",f"prize:{round_id}:{uid}",actor[0]))
    if commission:
        # Keep the existing ledger enum compatible (adjustment); unique scope
        # reference and description distinguish the administrator commission.
        db.execute("""INSERT INTO wallet_transactions(user_id,amount_cents,kind,description,reference_key,created_by)
            VALUES (?,?,'adjustment',?,?,?)""",
            (actor[0],commission,f"Comissão do bolão {title}",f"commission:{scope}",actor[0]))
    db.execute("""INSERT INTO pool_settlements(round_id,competition_id,admin_id,gross_cents,commission_cents,prize_cents,eligible_ids,settled_at)
        VALUES (?,?,?,?,?,?,?,?)""",
        (round_id,competition_id,actor[0],gross,commission,net,json.dumps(sorted(eligible_ids)),paid_at))
    record_admin_audit(db, actor[0], actor[1], "pool_settled", "competition" if competition_id is not None else "round",
                       competition_id if competition_id is not None else round_id,
                       {"grossCents":gross,"commissionCents":commission,"prizeCents":net,
                        "roundId":round_id,"winners":[{"userId":w["id"],"amountCents":w["payoutCents"]} for w in winners]})
    return settlement_info(get_pool_settlement(db, round_id, competition_id)), [int(w["id"]) for w in winners]


def notify_settlement_winners(winners: list[int]) -> None:
    # Existing player_wallet notification is supported by installed workers.
    # Parallel per-account calls keep provider latency outside the transaction.
    if not winners:
        return
    from concurrent.futures import ThreadPoolExecutor
    try:
        with ThreadPoolExecutor(max_workers=min(len(winners), 10)) as pool:
            list(pool.map(lambda uid: send_push("player_wallet", uid), winners))
    except Exception as exc:
        print(f"FUTSCORES settlement push error={type(exc).__name__}", flush=True)


def parse_withdrawal_amount(value: object) -> int | None:
    # Unlike a display rounding operation, a withdrawal must be exact in cents.
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    raw = str(value).strip().replace(",", ".")
    if not re.fullmatch(r"\d{1,7}(?:\.\d{1,2})?", raw):
        return None
    cents = int(Decimal(raw) * 100)
    return cents if 100 <= cents <= 100_000_000 else None


def normalize_pix_reference(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip().upper()
    return value if re.fullmatch(r"[A-Z0-9.\-_/]{8,100}", value) else None


def withdrawal_record(row: Any) -> dict[str, object]:
    return {
        "id": row["id"], "amountCents": int(row["amount_cents"]),
        "pixKey": row["pix_key"], "status": row["status"],
        "createdAt": row["created_at"], "claimedAt": row["claimed_at"],
        "reviewedAt": row["reviewed_at"], "adminNote": row["admin_note"],
        "paymentReference": row["payment_reference"],
    }


def wallet_reserved_cents(db: Any, user_id: int) -> int:
    return int(db.execute(
        "SELECT COALESCE(SUM(amount_cents), 0) AS total FROM wallet_withdrawals "
        "WHERE user_id = ? AND status IN ('pending', 'processing')", (user_id,),
    ).fetchone()["total"])


def wallet_activity(db: Any, user_id: int) -> list[dict[str, object]]:
    events = []
    for row in db.execute(
        "SELECT id, amount_cents, status, reviewed_at FROM wallet_deposits WHERE user_id = ? "
        "AND status <> 'pending' ORDER BY id DESC LIMIT 20", (user_id,),
    ):
        events.append({
            "id": f"deposit:{row['id']}:{row['status']}",
            "createdAt": row["reviewed_at"],
            "message": f"Depósito #{row['id']} {'aprovado' if row['status'] == 'approved' else 'recusado'}.",
        })
    for row in db.execute(
        "SELECT id, status, claimed_at, reviewed_at FROM wallet_withdrawals WHERE user_id = ? "
        "AND status <> 'pending' ORDER BY id DESC LIMIT 20", (user_id,),
    ):
        label = {"processing": "em processamento", "approved": "confirmado como pago", "rejected": "recusado; valor liberado"}[row["status"]]
        events.append({"id": f"withdrawal:{row['id']}:{row['status']}", "createdAt": row["reviewed_at"] or row["claimed_at"], "message": f"Saque #{row['id']} {label}."})
    for row in db.execute(
        "SELECT id,created_at,kind FROM wallet_transactions WHERE user_id=? AND (kind='prize' OR reference_key LIKE ?) "
        "ORDER BY id DESC LIMIT 20", (user_id, "commission:%"),
    ):
        prize = row["kind"] == "prize"
        events.append({
            "id": f"{'prize' if prize else 'commission'}:{row['id']}", "createdAt": row["created_at"],
            "message": "Premiação creditada na sua carteira." if prize else "Comissão do bolão creditada na sua carteira.",
        })
    # Normalize legacy SQLite timestamps and PostgreSQL ISO timestamps for ordering.
    def activity_time(event: dict[str, object]) -> float:
        try:
            stamp = datetime.fromisoformat(str(event["createdAt"]))
            return (stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)).timestamp()
        except (ValueError, TypeError):
            return 0
    return sorted(events, key=activity_time, reverse=True)[:20]


def debit_wallet_for_entry(
    db: Any,
    user_id: int,
    amount_cents: int,
    reference_key: str,
    description: str,
    created_by: int | None,
) -> bool:
    """Debit an entry fee once; return False when the available wallet is insufficient."""
    if amount_cents < 0:
        raise ValueError("O valor da inscrição é inválido.")
    if amount_cents == 0:
        return True
    # Serialize approvals per user to prevent concurrent requests from overspending.
    lock_wallet(db, user_id)
    existing = db.execute(
        "SELECT user_id, amount_cents, kind FROM wallet_transactions WHERE reference_key = ?",
        (reference_key,),
    ).fetchone()
    if existing:
        return existing["user_id"] == user_id and existing["amount_cents"] == -amount_cents and existing["kind"] == "entry"
    if wallet_balance_cents(db, user_id) < amount_cents:
        return False
    db.execute(
        "INSERT INTO wallet_transactions(user_id, amount_cents, kind, description, reference_key, created_by) "
        "VALUES (?, ?, 'entry', ?, ?, ?)",
        (user_id, -amount_cents, description, reference_key, created_by),
    )
    return True


def make_wallet_state(db: Any, user_id: int) -> dict[str, object]:
    balance = wallet_balance_cents(db, user_id)
    transactions = [
        {
            "id": row["id"], "amountCents": row["amount_cents"],
            "kind": row["kind"], "description": row["description"],
            "createdAt": row["created_at"],
        }
        for row in db.execute(
            "SELECT id, amount_cents, kind, description, created_at "
            "FROM wallet_transactions WHERE user_id = ? ORDER BY id DESC LIMIT 100",
            (user_id,),
        )
    ]
    deposits = [
        {
            "id": row["id"], "amountCents": row["amount_cents"],
            "method": row["method"], "status": row["status"],
            "paymentReference": row["payment_reference"],
            "createdAt": row["created_at"], "adminNote": row["admin_note"],
        }
        for row in db.execute(
            "SELECT id, amount_cents, method, status, payment_reference, created_at, admin_note "
            "FROM wallet_deposits WHERE user_id = ? ORDER BY id DESC LIMIT 50",
            (user_id,),
        )
    ]
    return {
        "balanceCents": balance,
        "reservedCents": wallet_reserved_cents(db, user_id),
        "withdrawals": [
            withdrawal_record(row) for row in db.execute(
                "SELECT * FROM wallet_withdrawals WHERE user_id = ? ORDER BY id DESC LIMIT 100",
                (user_id,),
            )
        ],
        "transactions": transactions,
        "deposits": deposits,
        "pix": get_pix_payment_settings(db),
    }


def parse_wallet_amount_cents(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    return parse_withdrawal_amount(value)


def install_integrity_guards(db: Any) -> None:
    """Install additive guards after bootstrap; never rewrite historical picks."""
    postgres = isinstance(db, PostgresConnection)
    identity = "BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY" if postgres else "INTEGER PRIMARY KEY"
    db.execute(f"""CREATE TABLE IF NOT EXISTS pick_integrity_log (
        id {identity}, entity TEXT NOT NULL, operation TEXT NOT NULL,
        user_id BIGINT NOT NULL, match_id BIGINT NOT NULL,
        previous_home INTEGER, previous_away INTEGER,
        new_home INTEGER, new_away INTEGER, created_at TEXT NOT NULL
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS wallet_deposit_receipts (
        reference TEXT PRIMARY KEY,
        deposit_id BIGINT NOT NULL UNIQUE REFERENCES wallet_deposits(id) ON DELETE RESTRICT
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS live_event_requests (
        event_id TEXT PRIMARY KEY, payload TEXT, fetched_at BIGINT NOT NULL DEFAULT 0,
        next_request_at BIGINT NOT NULL DEFAULT 0
    )""")
    # These indexes also accelerate the standings, comparisons and live-ID check.
    for sql in (
        "CREATE INDEX IF NOT EXISTS picks_match_idx ON picks(match_id)",
        "CREATE INDEX IF NOT EXISTS matches_round_idx ON matches(round_id)",
        "CREATE INDEX IF NOT EXISTS matches_live_id_idx ON matches(sofascore_id)",
        "CREATE INDEX IF NOT EXISTS wallet_transactions_user_idx ON wallet_transactions(user_id)",
        "CREATE INDEX IF NOT EXISTS sessions_expiration_idx ON sessions(expires_at)",
    ):
        db.execute(sql)
    if postgres:
        # clock_timestamp(), not transaction_timestamp(): evaluate after lock waits.
        db.execute("""CREATE OR REPLACE FUNCTION fs_validate_pick_target(uid bigint, mid bigint, rid bigint)
        RETURNS void LANGUAGE plpgsql AS $$
        DECLARE target record;
        BEGIN
          SELECT m.starts_at, m.cancelled, m.home_result, m.away_result, m.round_id,
                 r.status, r.competition_id
            INTO target FROM matches m JOIN rounds r ON r.id=m.round_id
            WHERE m.id=mid FOR SHARE OF m,r;
          IF NOT FOUND OR (rid IS NOT NULL AND target.round_id<>rid)
             OR target.status<>'active' OR target.cancelled
             OR target.home_result IS NOT NULL OR target.away_result IS NOT NULL
             OR target.starts_at::timestamptz <= clock_timestamp()
             OR NOT EXISTS(SELECT 1 FROM users WHERE id=uid AND role='player' AND is_blocked=0)
             OR (target.competition_id IS NOT NULL AND NOT EXISTS(
                 SELECT 1 FROM competitions WHERE id=target.competition_id AND status='active'))
             OR (target.competition_id IS NOT NULL AND NOT EXISTS(
                 SELECT 1 FROM competition_participants cp WHERE cp.competition_id=target.competition_id AND cp.user_id=uid
                 AND cp.paid=1 AND (cp.paid_at IS NULL OR cp.paid_at::timestamptz < (
                     SELECT MIN(mm.starts_at::timestamptz) FROM matches mm JOIN rounds rr ON rr.id=mm.round_id
                     WHERE rr.competition_id=target.competition_id AND NOT mm.cancelled))))
             OR (target.competition_id IS NULL AND EXISTS(
                 SELECT 1 FROM matches mm WHERE mm.round_id=target.round_id AND NOT mm.cancelled AND mm.starts_at::timestamptz<=clock_timestamp())
                 AND NOT EXISTS(SELECT 1 FROM payments pay WHERE pay.round_id=target.round_id AND pay.user_id=uid AND pay.paid=1
                   AND (pay.paid_at IS NULL OR pay.paid_at::timestamptz < (SELECT MIN(mm.starts_at::timestamptz) FROM matches mm WHERE mm.round_id=target.round_id AND NOT mm.cancelled))))
          THEN RAISE EXCEPTION 'FUTSCORES_PICK_LOCKED' USING ERRCODE='23514'; END IF;
        END; $$""")
        db.execute("""CREATE OR REPLACE FUNCTION fs_guard_picks() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP='DELETE' THEN
            IF EXISTS(SELECT 1 FROM matches WHERE id=OLD.match_id)
               AND EXISTS(SELECT 1 FROM users WHERE id=OLD.user_id) THEN
              PERFORM fs_validate_pick_target(OLD.user_id, OLD.match_id, NULL);
            END IF;
            RETURN OLD;
          END IF;
          IF TG_OP='UPDATE' AND (OLD.user_id<>NEW.user_id OR OLD.match_id<>NEW.match_id)
          THEN RAISE EXCEPTION 'FUTSCORES_PICK_LOCKED' USING ERRCODE='23514'; END IF;
          PERFORM fs_validate_pick_target(NEW.user_id, NEW.match_id, NULL);
          RETURN NEW;
        END; $$""")
        db.execute("""CREATE OR REPLACE FUNCTION fs_guard_boost() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP='UPDATE' AND (OLD.round_id<>NEW.round_id OR OLD.user_id<>NEW.user_id)
          THEN RAISE EXCEPTION 'FUTSCORES_PICK_LOCKED' USING ERRCODE='23514'; END IF;
          IF TG_OP<>'INSERT' AND EXISTS(SELECT 1 FROM matches WHERE id=OLD.match_id)
             AND EXISTS(SELECT 1 FROM users WHERE id=OLD.user_id)
             AND EXISTS(SELECT 1 FROM rounds WHERE id=OLD.round_id) THEN
            -- Cancelling a not-yet-started match can legitimately remove its booster.
            IF TG_OP<>'DELETE' OR NOT EXISTS(SELECT 1 FROM matches WHERE id=OLD.match_id AND cancelled
                 AND starts_at::timestamptz>clock_timestamp()) THEN
              PERFORM fs_validate_pick_target(OLD.user_id, OLD.match_id, OLD.round_id);
            END IF;
          END IF;
          IF TG_OP='DELETE' THEN RETURN OLD; END IF;
          PERFORM fs_validate_pick_target(NEW.user_id, NEW.match_id, NEW.round_id);
          RETURN NEW;
        END; $$""")
        db.execute("""CREATE OR REPLACE FUNCTION fs_guard_match_schedule() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF OLD.starts_at::timestamptz <> NEW.starts_at::timestamptz
              AND (OLD.starts_at::timestamptz <= clock_timestamp() OR OLD.home_result IS NOT NULL OR OLD.away_result IS NOT NULL)
              AND NEW.starts_at::timestamptz > clock_timestamp()
          THEN RAISE EXCEPTION 'FUTSCORES_PICK_LOCKED' USING ERRCODE='23514'; END IF;
          RETURN NEW;
        END; $$""")
        db.execute("""CREATE OR REPLACE FUNCTION fs_audit_pick() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP='INSERT' THEN
            INSERT INTO pick_integrity_log(entity,operation,user_id,match_id,new_home,new_away,created_at)
            VALUES ('pick',TG_OP,NEW.user_id,NEW.match_id,NEW.home_score,NEW.away_score,clock_timestamp()::text);
          ELSIF TG_OP='UPDATE' THEN
            INSERT INTO pick_integrity_log(entity,operation,user_id,match_id,previous_home,previous_away,new_home,new_away,created_at)
            VALUES ('pick',TG_OP,NEW.user_id,NEW.match_id,OLD.home_score,OLD.away_score,NEW.home_score,NEW.away_score,clock_timestamp()::text);
          ELSE
            INSERT INTO pick_integrity_log(entity,operation,user_id,match_id,previous_home,previous_away,created_at)
            VALUES ('pick',TG_OP,OLD.user_id,OLD.match_id,OLD.home_score,OLD.away_score,clock_timestamp()::text);
          END IF;
          RETURN NULL;
        END; $$""")
        db.execute("""CREATE OR REPLACE FUNCTION fs_guard_pick_audit() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'FUTSCORES_AUDIT_IMMUTABLE' USING ERRCODE='23514'; END; $$""")
        for table, name, events, func, timing in (
            ("pick_integrity_log", "fs_pick_audit_immutable", "UPDATE OR DELETE", "fs_guard_pick_audit", "BEFORE"),
            ("picks", "fs_picks_guard", "INSERT OR UPDATE OR DELETE", "fs_guard_picks", "BEFORE"),
            ("round_boosters", "fs_boost_guard", "INSERT OR UPDATE OR DELETE", "fs_guard_boost", "BEFORE"),
            ("matches", "fs_schedule_guard", "UPDATE", "fs_guard_match_schedule", "BEFORE"),
            ("picks", "fs_picks_audit", "INSERT OR UPDATE OR DELETE", "fs_audit_pick", "AFTER"),
        ):
            # Static identifiers only, never supplied by a request.
            db.execute(f"DROP TRIGGER IF EXISTS {name} ON {table}")
            db.execute(f"CREATE TRIGGER {name} {timing} {events} ON {table} FOR EACH ROW EXECUTE FUNCTION {func}()")
    else:
        def valid_target(alias: str, booster: bool = False) -> str:
            round_check = f" AND m.round_id={alias}.round_id" if booster else ""
            return f"""EXISTS(SELECT 1 FROM matches m JOIN rounds r ON r.id=m.round_id
                JOIN users u ON u.id={alias}.user_id
                WHERE m.id={alias}.match_id {round_check} AND r.status='active'
                AND m.cancelled=0 AND m.home_result IS NULL AND m.away_result IS NULL
                AND julianday(m.starts_at)>julianday('now') AND u.role='player' AND u.is_blocked=0
                AND (r.competition_id IS NULL OR EXISTS(SELECT 1 FROM competitions c WHERE c.id=r.competition_id AND c.status='active'))
                AND ((r.competition_id IS NOT NULL AND EXISTS(
                  SELECT 1 FROM competition_participants cp WHERE cp.competition_id=r.competition_id AND cp.user_id=u.id AND cp.paid=1
                  AND (cp.paid_at IS NULL OR julianday(cp.paid_at)<(SELECT MIN(julianday(mm.starts_at)) FROM matches mm JOIN rounds rr ON rr.id=mm.round_id WHERE rr.competition_id=r.competition_id AND mm.cancelled=0))))
                  OR (r.competition_id IS NULL AND (NOT EXISTS(SELECT 1 FROM matches mm WHERE mm.round_id=r.id AND mm.cancelled=0 AND julianday(mm.starts_at)<=julianday('now'))
                  OR EXISTS(SELECT 1 FROM payments pay WHERE pay.round_id=r.id AND pay.user_id=u.id AND pay.paid=1
                    AND (pay.paid_at IS NULL OR julianday(pay.paid_at)<(SELECT MIN(julianday(mm.starts_at)) FROM matches mm WHERE mm.round_id=r.id AND mm.cancelled=0)))))))"""
        exists_old = "EXISTS(SELECT 1 FROM matches WHERE id=OLD.match_id) AND EXISTS(SELECT 1 FROM users WHERE id=OLD.user_id)"
        guards = (
            ("fs_picks_insert", "picks", "INSERT", f"NOT {valid_target('NEW')} OR typeof(NEW.home_score)<>'integer' OR typeof(NEW.away_score)<>'integer'"),
            ("fs_picks_update", "picks", "UPDATE", f"OLD.user_id<>NEW.user_id OR OLD.match_id<>NEW.match_id OR NOT {valid_target('NEW')} OR typeof(NEW.home_score)<>'integer' OR typeof(NEW.away_score)<>'integer'"),
            ("fs_picks_delete", "picks", "DELETE", f"{exists_old} AND NOT {valid_target('OLD')}"),
            ("fs_boost_insert", "round_boosters", "INSERT", f"NOT {valid_target('NEW', True)}"),
            ("fs_boost_update", "round_boosters", "UPDATE", f"OLD.user_id<>NEW.user_id OR OLD.round_id<>NEW.round_id OR NOT {valid_target('OLD', True)} OR NOT {valid_target('NEW', True)}"),
            ("fs_boost_delete", "round_boosters", "DELETE", f"{exists_old} AND EXISTS(SELECT 1 FROM rounds WHERE id=OLD.round_id) AND NOT {valid_target('OLD', True)} AND NOT EXISTS(SELECT 1 FROM matches WHERE id=OLD.match_id AND cancelled=1 AND julianday(starts_at)>julianday('now'))"),
            ("fs_schedule_guard", "matches", "UPDATE", "julianday(OLD.starts_at)<>julianday(NEW.starts_at) AND (julianday(OLD.starts_at)<=julianday('now') OR OLD.home_result IS NOT NULL OR OLD.away_result IS NOT NULL) AND julianday(NEW.starts_at)>julianday('now')"),
        )
        for name, table, event, condition in guards:
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS {name} BEFORE {event} ON {table}
                WHEN {condition} BEGIN SELECT RAISE(ABORT,'FUTSCORES_PICK_LOCKED'); END""")
        for event in ("UPDATE", "DELETE"):
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS fs_pick_audit_immutable_{event.lower()}
                BEFORE {event} ON pick_integrity_log BEGIN SELECT RAISE(ABORT,'FUTSCORES_AUDIT_IMMUTABLE'); END""")
        for event, values in (
            ("INSERT", "'pick','INSERT',NEW.user_id,NEW.match_id,NULL,NULL,NEW.home_score,NEW.away_score"),
            ("UPDATE", "'pick','UPDATE',NEW.user_id,NEW.match_id,OLD.home_score,OLD.away_score,NEW.home_score,NEW.away_score"),
            ("DELETE", "'pick','DELETE',OLD.user_id,OLD.match_id,OLD.home_score,OLD.away_score,NULL,NULL"),
        ):
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS fs_picks_audit_{event.lower()} AFTER {event} ON picks
                BEGIN INSERT INTO pick_integrity_log(entity,operation,user_id,match_id,previous_home,previous_away,new_home,new_away,created_at)
                VALUES ({values},strftime('%Y-%m-%dT%H:%M:%fZ','now')); END""")


# Password recovery stores hashes, never the original recovery secrets.
RESET_TTL = 30 * 60
REGISTRATION_VERIFICATION_TTL = 24 * 60 * 60
RESET_RESPONSE_DELAY = 1.2
RECOVERY_NOTICE = "Se o e-mail estiver vinculado a uma conta elegível, enviaremos um link para redefinir a senha. Confira também o spam."
RECOVERY_UNAVAILABLE = "Recuperação por e-mail temporariamente indisponível. Entre em contato: bolaofutscores@gmail.com."


def valid_account_email(email: object) -> bool:
    return isinstance(email, str) and len(email) <= 254 and bool(
        re.fullmatch(r"[^\s@<>\x00-\x1f\x7f]+@[^\s@<>\x00-\x1f\x7f]+\.[^\s@<>\x00-\x1f\x7f]+", email)
    )


def recovery_origin() -> str:
    value = os.environ.get("FUTSCORES_PUBLIC_URL", "https://fut-scores-bolaosemanal.vercel.app").strip().rstrip("/")
    try:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
            return ""
        if not re.fullmatch(r"[A-Za-z0-9.-]+(?::\d{1,5})?", parsed.netloc):
            return ""
        return value
    except ValueError:
        return ""


def account_mail_configured() -> bool:
    if os.environ.get("FUTSCORES_RESEND_API_KEY", "").strip():
        return valid_account_email(os.environ.get("FUTSCORES_EMAIL_FROM", "").strip())
    return valid_account_email(os.environ.get("FUTSCORES_SMTP_USER", "").strip()) and bool(
        os.environ.get("FUTSCORES_SMTP_APP_PASSWORD", "").strip()
    )


def send_account_email(recipient: str, subject: str, body: str) -> None:
    """Send transactional mail without logging credentials or recovery links."""
    key = os.environ.get("FUTSCORES_RESEND_API_KEY", "").strip()
    if key:
        sender = os.environ["FUTSCORES_EMAIL_FROM"].strip()
        request = Request("https://api.resend.com/emails", method="POST",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                     "User-Agent": "FUTSCORES-account/1.0"},
            data=json.dumps({"from": f"FUTSCORES <{sender}>", "to": [recipient], "subject": subject, "text": body}).encode())
        with urlopen(request, timeout=5) as response:
            response.read(4096)
        return
    sender = os.environ["FUTSCORES_SMTP_USER"].strip()
    password = "".join(os.environ["FUTSCORES_SMTP_APP_PASSWORD"].split())
    message = EmailMessage()
    message["From"] = f"FUTSCORES <{sender}>"
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=5, context=ssl.create_default_context()) as smtp:
        smtp.login(sender, password)
        smtp.send_message(message)


def auth_rate_allowed(rules: list[tuple[str, int, int]]) -> bool:
    """Atomically reserve attempts in durable, bounded time windows across instances."""
    now = int(time.time())
    allowed = True
    with connect_db() as db:
        db.execute("DELETE FROM auth_rate_limits WHERE expires_at <= ?", (now,))
        # Consistent lock order to avoid deadlocks if concurrent requests share a bucket.
        for key, window, maximum in sorted(rules):
            bucket = hashlib.sha256(key.encode()).hexdigest()
            start = now - now % window
            result = db.execute(
                """INSERT INTO auth_rate_limits(bucket, window_start, hits, expires_at)
                   VALUES (?, ?, 1, ?) ON CONFLICT(bucket, window_start) DO UPDATE
                   SET hits = auth_rate_limits.hits + 1 WHERE auth_rate_limits.hits < ?
                   RETURNING hits""", (bucket, start, start + window, maximum)
            ).fetchone()
            if result is None:
                allowed = False
    return allowed


def locked_auth_user(db: Any, user_id: int) -> Any:
    lock_wallet(db, user_id)
    return db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def new_account_password(body: dict[str, object]) -> str | None:
    password = body.get("newPassword")
    if not isinstance(password, str) or not 8 <= len(password) <= 1024 or password != body.get("confirmPassword"):
        return None
    return password


def init_database() -> None:
    with connect_db() as db:
        if DATABASE_URL:
            create_postgres_schema(db)
        else:
            create_sqlite_schema(db)

        db.execute("""CREATE TABLE IF NOT EXISTS push_subscriptions (
            endpoint TEXT PRIMARY KEY,
            session_token TEXT NOT NULL UNIQUE REFERENCES sessions(token) ON DELETE CASCADE,
            p256dh TEXT NOT NULL,
            auth TEXT NOT NULL,
            vapid_key TEXT NOT NULL,
            updated_at BIGINT NOT NULL
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS password_reset_tokens (
            user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL UNIQUE,
            expires_at BIGINT NOT NULL
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS auth_rate_limits (
            bucket TEXT NOT NULL,
            window_start BIGINT NOT NULL,
            hits INTEGER NOT NULL,
            expires_at BIGINT NOT NULL,
            PRIMARY KEY(bucket, window_start)
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS auth_rate_expiry ON auth_rate_limits(expires_at)")

        db.execute("""CREATE TABLE IF NOT EXISTS registration_declarations (
            user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            minimum_age INTEGER NOT NULL CHECK(minimum_age = 18),
            declaration_version TEXT NOT NULL,
            declared_at TEXT NOT NULL
        )""")

        db.execute("""CREATE TABLE IF NOT EXISTS legal_document_versions (
            version TEXT PRIMARY KEY,
            document_html TEXT NOT NULL,
            reviewed INTEGER NOT NULL CHECK(reviewed IN (0, 1)),
            archived_at TEXT NOT NULL
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS registration_policy_acceptances (
            user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            document_version TEXT NOT NULL REFERENCES legal_document_versions(version) ON DELETE RESTRICT,
            terms_accepted INTEGER NOT NULL CHECK(terms_accepted = 1),
            privacy_acknowledged INTEGER NOT NULL CHECK(privacy_acknowledged = 1),
            accepted_at TEXT NOT NULL,
            PRIMARY KEY(user_id, document_version)
        )""")

        # Unconfirmed registrations never become participants or wallet accounts.
        db.execute("""CREATE TABLE IF NOT EXISTS pending_registrations (
            email TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            team TEXT NOT NULL,
            phone TEXT,
            pix_key TEXT,
            policy_version TEXT NOT NULL REFERENCES legal_document_versions(version),
            declaration_version TEXT NOT NULL,
            declared_at TEXT NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            expires_at BIGINT NOT NULL
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS pending_registration_expiry ON pending_registrations(expires_at)")

        # Private support history: one continuous conversation per participant,
        # independent of season, competition, wallet and public rankings.
        support_id = ("BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY"
                      if DATABASE_URL else "INTEGER PRIMARY KEY AUTOINCREMENT")
        db.execute(f"""CREATE TABLE IF NOT EXISTS support_messages (
            id {support_id},
            user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            sender_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
            sender_role TEXT NOT NULL CHECK(sender_role IN ('player','admin')),
            topic TEXT NOT NULL,
            message TEXT NOT NULL,
            request_key TEXT NOT NULL,
            created_at TEXT NOT NULL,
            read_at TEXT,
            agent_alias TEXT,
            next_service_at TEXT,
            UNIQUE(sender_id, request_key)
        )""")
        # Additive migration: retain every existing conversation and read timestamp.
        if DATABASE_URL:
            db.execute("ALTER TABLE support_messages ADD COLUMN IF NOT EXISTS agent_alias TEXT")
            db.execute("ALTER TABLE support_messages ADD COLUMN IF NOT EXISTS next_service_at TEXT")
        else:
            support_columns = {row["name"] for row in db.execute("PRAGMA table_info(support_messages)")}
            if "agent_alias" not in support_columns:
                db.execute("ALTER TABLE support_messages ADD COLUMN agent_alias TEXT")
            if "next_service_at" not in support_columns:
                db.execute("ALTER TABLE support_messages ADD COLUMN next_service_at TEXT")
        db.execute("""CREATE TABLE IF NOT EXISTS support_conversations (
            user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            closed_at TEXT,
            closed_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
            revision BIGINT NOT NULL DEFAULT 0
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS support_thread_order ON support_messages(user_id,id)")
        db.execute("CREATE INDEX IF NOT EXISTS support_unread ON support_messages(sender_role,user_id) WHERE read_at IS NULL")

        if not db.execute(
            "SELECT 1 FROM app_settings WHERE key = 'teams_seeded'"
        ).fetchone():
            db.executemany(
                "INSERT OR IGNORE INTO teams(name, crest_url) VALUES (?, NULL)",
                [(team,) for team in TEAMS],
            )
            db.execute(
                """
                INSERT INTO app_settings(key, value) VALUES ('teams_seeded', '1')
                ON CONFLICT(key) DO NOTHING
                """
            )

        if (
            not DATABASE_URL
            and not db.execute("SELECT COUNT(*) FROM rounds").fetchone()[0]
            and not db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        ):
            db.execute(
                "INSERT INTO rounds(id, name, date_range, status) VALUES"
                "(1, 'Semana 1', '10/10 a 11/10', 'finished'),"
                "(2, 'Semana 2', '17/10 a 18/10', 'active')"
            )
            db.executemany(
                """
                INSERT INTO matches(round_id, starts_at, home_team, away_team,
                                   home_result, away_result)
                VALUES (1, ?, ?, ?, ?, ?)
                """,
                WEEK_ONE_MATCHES,
            )
            db.executemany(
                """
                INSERT INTO matches(round_id, starts_at, home_team, away_team)
                VALUES (2, ?, ?, ?)
                """,
                WEEK_TWO_MATCHES,
            )
            demo_hash = hash_password("torcida123")
            db.execute(
                "INSERT INTO users(name, email, password_hash, team) VALUES"
                "('Rafa Torcedor', 'torcedor@futscores.com', ?, 'Palmeiras')",
                (demo_hash,),
            )
            member_hash = hash_password(secrets.token_urlsafe(32))
            db.executemany(
                """
                INSERT INTO users(name, email, password_hash, team)
                VALUES (?, ?, ?, ?)
                """,
                [
                    (
                        name,
                        f"participante{index}@futscores.local",
                        member_hash,
                        team,
                    )
                    for index, (name, team) in enumerate(DEMO_MEMBERS, start=1)
                    if name != "Rafa Torcedor"
                ],
            )

        if DATABASE_URL and not os.environ.get("FUTSCORES_ADMIN_PASSWORD"):
            raise RuntimeError(
                "Configure FUTSCORES_ADMIN_PASSWORD nas variáveis de ambiente."
            )
        admin_email = os.environ.get("FUTSCORES_ADMIN_EMAIL", "admin@futscores.com").strip().lower()
        admin_password = os.environ.get("FUTSCORES_ADMIN_PASSWORD", "admin123")
        if len(admin_password) < 8:
            raise ValueError("FUTSCORES_ADMIN_PASSWORD precisa ter ao menos 8 caracteres.")
        existing_admin = db.execute(
            "SELECT id, email, password_hash FROM users WHERE role = 'admin' ORDER BY id LIMIT 1"
        ).fetchone()
        if existing_admin is None:
            db.execute(
                """
                INSERT INTO users(name, email, password_hash, team, role)
                VALUES ('Administrador', ?, ?, 'Brasil', 'admin')
                """,
                (admin_email, hash_password(admin_password)),
            )
        elif "FUTSCORES_ADMIN_EMAIL" in os.environ or "FUTSCORES_ADMIN_PASSWORD" in os.environ:
            configured_email = os.environ.get("FUTSCORES_ADMIN_EMAIL", existing_admin["email"]).strip().lower()
            configured_hash = existing_admin["password_hash"]
            if "FUTSCORES_ADMIN_PASSWORD" in os.environ and not password_matches(admin_password, configured_hash):
                configured_hash = hash_password(admin_password)
            if configured_email != existing_admin["email"] or configured_hash != existing_admin["password_hash"]:
                db.execute(
                    "UPDATE users SET email = ?, password_hash = ? WHERE id = ?",
                    (configured_email, configured_hash, existing_admin["id"]),
                )
                db.execute("DELETE FROM sessions WHERE user_id=?", (existing_admin["id"],))
        db.execute("CREATE TABLE IF NOT EXISTS futscores_schema_migrations (version TEXT PRIMARY KEY)")
        if not db.execute("SELECT 1 FROM futscores_schema_migrations WHERE version='integrity_guards_v1'").fetchone():
            install_integrity_guards(db)
            db.execute("INSERT INTO futscores_schema_migrations(version) VALUES ('integrity_guards_v1') ON CONFLICT(version) DO NOTHING")
        if not db.execute("SELECT 1 FROM futscores_schema_migrations WHERE version='pool_settlements_v1'").fetchone():
            install_settlement_guards(db)
            db.execute("INSERT INTO futscores_schema_migrations(version) VALUES ('pool_settlements_v1') ON CONFLICT(version) DO NOTHING")
        db.execute("DELETE FROM sessions WHERE expires_at <= ?", (int(time.time()),))


def public_user(row: sqlite3.Row) -> dict[str, object]:
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "team": row["team"],
        "role": row["role"],
    }


def normalize_profile_contacts(body: dict[str, object]) -> tuple[str | None, str | None]:
    phone_value = body.get("phone", "")
    pix_value = body.get("pixKey", "")
    if not isinstance(phone_value, str) or not isinstance(pix_value, str):
        raise ValueError("Telefone e chave Pix devem ser textos.")

    phone = phone_value.strip()
    pix_key = pix_value.strip()
    if phone and (
        len(phone) > 30
        or len(re.sub(r"\D", "", phone)) < 8
        or not re.fullmatch(r"[0-9+().\-\s]+", phone)
    ):
        raise ValueError("Informe um telefone válido, com ao menos 8 dígitos.")
    if len(pix_key) > 140 or any(ord(char) < 32 for char in pix_key):
        raise ValueError("A chave Pix deve ter no máximo 140 caracteres.")
    return phone or None, pix_key or None


def make_teams_state() -> list[dict[str, object]]:
    with connect_db() as db:
        return [
            {"id": row["id"], "name": row["name"], "crestUrl": row["crest_url"]}
            for row in db.execute("SELECT * FROM teams ORDER BY name COLLATE NOCASE")
        ]


def normalized_crest_url(value: object) -> tuple[bool, str | None]:
    if value is None or value == "":
        return True, None
    if not isinstance(value, str) or len(value) > 2048:
        return False, None
    url = value.strip()
    try:
        parsed = urlsplit(url)
        valid = (
            parsed.scheme in ("http", "https")
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
        )
    except ValueError:
        valid = False
    return (True, url) if valid else (False, None)


def match_has_started(starts_at: str, now: datetime | None = None) -> bool:
    kickoff = datetime.fromisoformat(starts_at)
    if kickoff.tzinfo is None:
        kickoff = kickoff.replace(tzinfo=timezone.utc)
    return kickoff.astimezone(timezone.utc) <= (now or datetime.now(timezone.utc))

def datetime_utc_sort_key(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


# A temporada em destaque é 2027 desde o planejamento em dezembro de 2026.
# Nos próximos anos, o catálogo avança pelo calendário de Brasília.
def current_catalog_season(now: datetime | None = None) -> int:
    return max(2027, (now or datetime.now(BRAZIL_TIMEZONE)).astimezone(BRAZIL_TIMEZONE).year)


def catalog_text_year(value: object) -> int | None:
    match = re.search(r"(?<!\d)(?:19|20|21)\d{2}(?!\d)", str(value or ""))
    return int(match.group()) if match else None


def catalog_kickoff_year(first_kickoff: object) -> int | None:
    # O adaptador PostgreSQL traduz julianday para TIMESTAMPTZ; SQLite
    # retorna o dia juliano. Os dois representam o mesmo instante.
    try:
        if isinstance(first_kickoff, datetime):
            stamp = first_kickoff
        elif isinstance(first_kickoff, (int, float, Decimal)):
            milliseconds = round((float(first_kickoff) - 2440587.5) * 86400000)
            stamp = datetime.fromtimestamp(milliseconds / 1000, timezone.utc)
        else:
            return None
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(BRAZIL_TIMEZONE).year
    except (ValueError, OverflowError, OSError):
        return None


def weekly_catalog_season(date_range: object, name: object, first_kickoff: object) -> int | None:
    # Período com ano explícito prevalece, inclusive para rodadas ainda sem jogos.
    # Para períodos antigos sem ano, a primeira partida identifica a temporada.
    return (catalog_text_year(date_range) or catalog_kickoff_year(first_kickoff)
            or catalog_text_year(name))


ROUND_FIELDS = "id,name,date_range,status,prize_cents,scoring_version,competition_id,competition_round_number,admin_fee_percent,payout_percentages"
COMPETITION_FIELDS = "id,name,season,round_count,status,prize_pool_cents,entry_fee_cents,payout_percentages"

def pool_logo_projection(kind: str, alias: str = "") -> str:
    # URL instead of copying several hundred KB of base64 to every JSON response.
    prefix = alias + "." if alias else ""
    return (f"CASE WHEN {prefix}logo_data_url IS NOT NULL AND {prefix}logo_data_url <> '' "
            f"THEN '/api/pool-logo/{kind}/' || CAST({prefix}id AS TEXT) ELSE NULL END AS logo_data_url")


def pool_season_index(db: Any) -> tuple[dict, dict, list[str]]:
    current = str(current_catalog_season())
    competitions = {}
    weekly = {}
    for row in db.execute("SELECT id, season, status FROM competitions"):
        year = catalog_text_year(row["season"])
        competitions[row["id"]] = str(year) if year else current if row["status"] == "active" else "unknown"
    for row in db.execute("""
        SELECT r.id, r.name, r.date_range, r.status, MIN(julianday(m.starts_at)) AS first_kickoff
        FROM rounds r LEFT JOIN matches m ON m.round_id = r.id
        WHERE r.competition_id IS NULL GROUP BY r.id, r.name, r.date_range, r.status
    """):
        year = weekly_catalog_season(row["date_range"], row["name"], row["first_kickoff"])
        weekly[row["id"]] = str(year) if year else current if row["status"] == "active" else "unknown"
    seasons = sorted({current, "2026", *competitions.values(), *weekly.values()},
                     key=lambda year: (year == "unknown", -int(year) if year != "unknown" else 0))
    return competitions, weekly, seasons


def season_ids(mapping: dict, season: str) -> list[int]:
    return [key for key, value in mapping.items() if value == season]


def in_sql(column: str, ids: list[int]) -> tuple[str, tuple]:
    return (f"{column} IN ({','.join('?' for _ in ids)})", tuple(ids)) if ids else ("1=0", ())


def scoped_round_where(competitions: dict, weekly: dict, season: str, alias: str = "") -> tuple[str, tuple]:
    prefix = alias + "." if alias else ""
    c, cp = in_sql(prefix + "competition_id", season_ids(competitions, season))
    w, wp = in_sql(prefix + "id", season_ids(weekly, season))
    return f"(({c}) OR ({prefix}competition_id IS NULL AND ({w})))", cp + wp


def requested_season(query: dict) -> str | None:
    season = query.get("season", [None])[0]
    if season in (None, "all", "unknown") or (isinstance(season, str) and re.fullmatch(r"(?:19|20|21)\d{2}", season)):
        return season
    raise ValueError("Temporada inválida.")


# Only anonymous, public data. No session, balances, entries or private picks.
from threading import Lock
_PUBLIC_CACHE_LOCK = Lock()
_PUBLIC_CACHE: dict = {}
_PUBLIC_CACHE_GENERATION = 0

def cached_public_get(key: tuple):
    with _PUBLIC_CACHE_LOCK:
        item = _PUBLIC_CACHE.get(key)
        if item and item[0] > time.monotonic():
            return item[1], _PUBLIC_CACHE_GENERATION
        return None, _PUBLIC_CACHE_GENERATION


def cached_public_put(key: tuple, payload: object, generation: int, ttl: int) -> None:
    with _PUBLIC_CACHE_LOCK:
        if generation != _PUBLIC_CACHE_GENERATION:
            return
        # Bound memory, especially with logo images.
        if len(_PUBLIC_CACHE) >= 48:
            _PUBLIC_CACHE.pop(next(iter(_PUBLIC_CACHE)))
        _PUBLIC_CACHE[key] = (time.monotonic() + ttl, payload)


def invalidate_public_cache() -> None:
    global _PUBLIC_CACHE_GENERATION
    with _PUBLIC_CACHE_LOCK:
        _PUBLIC_CACHE_GENERATION += 1
        _PUBLIC_CACHE.clear()


def public_cache_key(path: str, *parts) -> tuple:
    return (DATABASE_URL, str(DB_PATH), path, *parts)


LIVE_SCORE_CACHE: dict[str, tuple[float, dict[str, object]]] = {}
LIVE_SCORE_CACHE_TTL = 45


def fetch_apifootball_event(event_id: str) -> dict[str, object]:
    """Fetch one event from the legacy API-Football widget API.

    The Widget Key is read only on the server. The existing database column
    sofascore_id is retained for backwards compatibility, but now stores the
    API-Football match_id entered by the administrator.
    """
    if not re.fullmatch(r"\d{1,12}", event_id):
        raise ValueError("ID da API-Football inválido.")

    widget_key = os.environ.get("APIFOOTBALL_WIDGET_KEY", "").strip()
    if not widget_key:
        raise RuntimeError("Integração API-Football não configurada no servidor.")

    cached = LIVE_SCORE_CACHE.get(event_id)
    if cached and time.monotonic() - cached[0] < LIVE_SCORE_CACHE_TTL:
        return dict(cached[1])

    query = urlencode({
        "action": "get_events",
        "Widgetkey": widget_key,
        "match_id": event_id,
        "timezone": "America/Sao_Paulo",
        "withOutDetails": "true",
    })
    request = Request(
        f"https://apiv3.apifootball.com/?{query}",
        headers={"Accept": "application/json", "User-Agent": "FUTSCORES/1.0"},
    )
    try:
        with urlopen(request, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise RuntimeError(f"API-Football respondeu HTTP {exc.code}.") from None
    except (URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError):
        raise RuntimeError("Não foi possível consultar a API-Football agora.") from None

    if isinstance(payload, dict) and payload.get("error"):
        raise RuntimeError("API-Football não retornou a partida solicitada.")
    if isinstance(payload, dict):
        events = [payload] if payload.get("match_id") else []
    elif isinstance(payload, list):
        events = payload
    else:
        events = []
    event = next(
        (item for item in events if isinstance(item, dict) and str(item.get("match_id")) == event_id),
        None,
    )
    if event is None:
        raise RuntimeError("Partida não encontrada na conta API-Football. Confira o ID e a cobertura do plano.")

    raw_status = str(event.get("match_status") or "").strip()
    normalized_status = raw_status.casefold()
    finished_statuses = {"finished", "after et", "after pen.", "after pen", "ft", "aet", "pen"}
    cancelled_statuses = {"cancelled", "canceled", "postponed", "abandoned", "awarded"}
    if normalized_status in finished_statuses:
        status_type = "finished"
        clock_label = "Finalizado"
    elif normalized_status in cancelled_statuses:
        status_type = "cancelled"
        clock_label = raw_status or "Partida indisponível"
    elif normalized_status == "half time":
        status_type = "inprogress"
        clock_label = "Intervalo"
    elif re.fullmatch(r"\d{1,3}(?:\+\d{1,2})?", raw_status):
        status_type = "inprogress"
        clock_label = f"{raw_status}'"
    elif raw_status:
        status_type = "scheduled"
        clock_label = raw_status
    else:
        status_type = "scheduled"
        clock_label = "Aguardando atualização"

    def parse_score(value: object) -> int | None:
        if value is None or str(value).strip() == "":
            return None
        try:
            score = int(str(value).strip())
        except ValueError:
            return None
        return score if 0 <= score <= 99 else None

    return {
        "eventId": int(event_id),
        "homeScore": parse_score(event.get("match_hometeam_score")),
        "awayScore": parse_score(event.get("match_awayteam_score")),
        "statusType": status_type,
        "statusDescription": raw_status or "Aguardando atualização",
        "clockLabel": clock_label,
        "matchDate": event.get("match_date"),
        "matchTime": event.get("match_time"),
    }


def get_authorized_live_score(event_id: str, user: Any) -> dict[str, object]:
    now = int(time.time())
    with connect_db() as db:
        candidates = db.execute(
            """SELECT m.*, r.status AS round_status, r.competition_id
               FROM matches m JOIN rounds r ON r.id=m.round_id
               WHERE m.sofascore_id=? AND m.cancelled=FALSE""", (event_id,),
        ).fetchall()
        allowed = []
        for match in candidates:
            if match["competition_id"] is not None and user["role"] != "admin" and user["id"] not in eligible_competition_user_ids(db, match["competition_id"]):
                continue
            if match_has_started(match["starts_at"]):
                allowed.append(match)
        if not allowed:
            raise PermissionError("Partida indisponível para consulta ao vivo.")
        for match in allowed:
            if match["home_result"] is not None and match["away_result"] is not None:
                return {"eventId":int(event_id),"homeScore":match["home_result"],"awayScore":match["away_result"],"statusType":"finished","clockLabel":"Finalizado"}
        if not any(match["round_status"]=="active" for match in allowed):
            raise PermissionError("Esta rodada está encerrada.")
        cached = db.execute("SELECT * FROM live_event_requests WHERE event_id=?", (event_id,)).fetchone()
        payload = json.loads(cached["payload"]) if cached and cached["payload"] else None
        if payload and payload.get("statusType") == "finished":
            return payload
        if cached and int(cached["next_request_at"])>now:
            if payload: return payload
            raise RuntimeError("Atualização do placar em andamento. Tente novamente em instantes.")
        claimed = db.execute(
            """INSERT INTO live_event_requests(event_id,next_request_at) VALUES (?,?)
               ON CONFLICT(event_id) DO UPDATE SET next_request_at=excluded.next_request_at
               WHERE live_event_requests.next_request_at<=? RETURNING event_id""",
            (event_id,now+60,now),
        ).fetchone()
        if not claimed:
            if payload: return payload
            raise RuntimeError("Atualização do placar em andamento.")
    # The lease has committed before contacting the external provider.
    payload = fetch_apifootball_event(event_id)
    with connect_db() as db:
        db.execute("UPDATE live_event_requests SET payload=?,fetched_at=? WHERE event_id=? AND next_request_at=?",
                   (json.dumps(payload),int(time.time()),event_id,now+60))
    return payload


def match_is_live(
    starts_at: str,
    now: datetime | None = None,
    home_result: int | None = None,
    away_result: int | None = None,
) -> bool:
    if home_result is not None and away_result is not None:
        return False
    kickoff = datetime.fromisoformat(starts_at)
    if kickoff.tzinfo is None:
        kickoff = kickoff.replace(tzinfo=timezone.utc)
    kickoff = kickoff.astimezone(timezone.utc)
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    current_time = current_time.astimezone(timezone.utc)
    return kickoff <= current_time


def round_payment_deadline(
    db: sqlite3.Connection,
    round_id: int,
) -> str | None:
    starts = [
        row["starts_at"]
        for row in db.execute(
            "SELECT starts_at FROM matches WHERE round_id = ? AND cancelled = FALSE",
            (round_id,),
        )
    ]
    if not starts:
        return None
    return min(
        starts,
        key=lambda starts_at: datetime.fromisoformat(starts_at).astimezone(timezone.utc),
    )


def payment_is_eligible(
    paid: bool,
    paid_at: str | None,
    deadline: str | None,
) -> bool:
    if not paid:
        return False
    if paid_at is None or deadline is None:
        return True
    payment_time = datetime.fromisoformat(paid_at)
    cutoff = datetime.fromisoformat(deadline)
    if payment_time.tzinfo is None:
        payment_time = payment_time.replace(tzinfo=timezone.utc)
    if cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=timezone.utc)
    return payment_time.astimezone(timezone.utc) < cutoff.astimezone(timezone.utc)


def competition_entry_deadline(
    db: sqlite3.Connection,
    competition_id: int,
) -> str | None:
    starts = [
        row["starts_at"]
        for row in db.execute(
            """
            SELECT m.starts_at
            FROM matches m JOIN rounds r ON r.id = m.round_id
            WHERE r.competition_id = ? AND m.cancelled = FALSE
            """,
            (competition_id,),
        )
    ]
    if not starts:
        return None
    return min(
        starts,
        key=lambda value: datetime.fromisoformat(value).astimezone(timezone.utc),
    )


def eligible_competition_user_ids(
    db: sqlite3.Connection,
    competition_id: int,
) -> set[int]:
    settled = get_pool_settlement(db, competition_id=competition_id)
    if settled:
        return set(json.loads(settled["eligible_ids"]))
    deadline = competition_entry_deadline(db, competition_id)
    return {
        row["user_id"]
        for row in db.execute(
            """
            SELECT cp.user_id, cp.paid, cp.paid_at
            FROM competition_participants cp
            JOIN users u ON u.id = cp.user_id
            WHERE cp.competition_id = ? AND u.role = 'player' AND u.is_blocked = 0
            """,
            (competition_id,),
        )
        if payment_is_eligible(bool(row["paid"]), row["paid_at"], deadline)
    }


def competition_financials(
    db: sqlite3.Connection,
    competition: sqlite3.Row,
) -> dict[str, int]:
    eligible_count = len(
        eligible_competition_user_ids(db, competition["id"])
    )
    gross_cents = competition["entry_fee_cents"] * eligible_count
    admin_fee_cents = gross_cents * LONG_COMPETITION_FEE_PERCENT // 100
    return {
        "participantCount": eligible_count,
        "grossCents": gross_cents,
        "adminFeeCents": admin_fee_cents,
        "prizePoolCents": gross_cents - admin_fee_cents,
    }


def competition_entry_open(
    db: sqlite3.Connection,
    competition_id: int,
) -> bool:
    deadline = competition_entry_deadline(db, competition_id)
    return deadline is None or not match_has_started(deadline)


def competition_payout_percentages(
    competition: sqlite3.Row,
) -> list[int]:
    try:
        percentages = validate_payout_percentages(
            json.loads(competition["payout_percentages"])
        )
    except (json.JSONDecodeError, TypeError):
        percentages = None
    return percentages or [60, 30, 10]


def eligible_round_user_ids(
    db: sqlite3.Connection,
    round_id: int,
    deadline: str | None = None,
) -> set[int]:
    round_row = db.execute(
        "SELECT competition_id FROM rounds WHERE id = ?", (round_id,)
    ).fetchone()
    if round_row and round_row["competition_id"] is not None:
        return eligible_competition_user_ids(db, round_row["competition_id"])
    settled = get_pool_settlement(db, round_id=round_id)
    if settled:
        return set(json.loads(settled["eligible_ids"]))
    if deadline is None:
        deadline = round_payment_deadline(db, round_id)
    return {
        row["user_id"]
        for row in db.execute(
            """
            SELECT p.user_id, p.paid, p.paid_at
            FROM payments p JOIN users u ON u.id = p.user_id
            WHERE p.round_id = ? AND u.role = 'player' AND u.is_blocked = 0
            """,
            (round_id,),
        )
        if payment_is_eligible(bool(row["paid"]), row["paid_at"], deadline)
    }


def round_boost_assignments(
    db: sqlite3.Connection,
    round_id: int,
    scoring_version: int,
    eligible_user_ids: set[int] | None = None,
) -> tuple[int | None, dict[int, int]]:
    if scoring_version < CURRENT_SCORING_VERSION:
        return None, {}
    final_match = db.execute(
        "SELECT id FROM matches WHERE round_id = ? AND is_final = TRUE "
        "AND cancelled = FALSE",
        (round_id,),
    ).fetchone()
    assignments = {
        row["user_id"]: row["match_id"]
        for row in db.execute(
            "SELECT user_id, match_id FROM round_boosters WHERE round_id = ?",
            (round_id,),
        )
        if eligible_user_ids is None or row["user_id"] in eligible_user_ids
    }
    return final_match["id"] if final_match else None, assignments


def calculate_round_score_details(
    db: sqlite3.Connection,
    round_id: int,
    scoring_version: int | None = None,
    deadline: str | None = None,
) -> dict[int, dict[int, dict[str, object]]]:
    # Fetch only resolved predictions. Reuse their official results rather than
    # requesting the same result rows again. Empty or future rounds need no
    # eligibility/booster lookup; they cannot award points.
    resolved_picks = db.execute(
        """
        SELECT p.user_id, p.match_id, p.home_score, p.away_score,
               m.home_result, m.away_result, m.starts_at
        FROM picks p JOIN matches m ON m.id = p.match_id
        WHERE m.round_id = ? AND m.cancelled = FALSE
          AND m.home_result IS NOT NULL AND m.away_result IS NOT NULL
        """,
        (round_id,),
    ).fetchall()
    resolved_picks = [row for row in resolved_picks if match_has_started(row["starts_at"])]
    if not resolved_picks:
        return {}
    if scoring_version is None:
        round_row = db.execute(
            "SELECT scoring_version FROM rounds WHERE id = ?", (round_id,)
        ).fetchone()
        if round_row is None:
            return {}
        scoring_version = round_row["scoring_version"]
    if deadline is None:
        deadline = round_payment_deadline(db, round_id)
    eligible_user_ids = eligible_round_user_ids(db, round_id, deadline)
    _, boost_assignments = round_boost_assignments(
        db, round_id, scoring_version, eligible_user_ids
    )
    picks_by_match: dict[int, dict[int, tuple[int, int]]] = {}
    match_results = {}
    for row in resolved_picks:
        if row["user_id"] in eligible_user_ids:
            picks_by_match.setdefault(row["match_id"], {})[row["user_id"]] = (
                row["home_score"], row["away_score"],
            )
            match_results[row["match_id"]] = (row["home_result"], row["away_result"])

    score_details: dict[int, dict[int, dict[str, object]]] = {}
    for match_id, match_picks in picks_by_match.items():
        result = match_results[match_id]
        for user_id, prediction in match_picks.items():
            other_predictions = [
                other_prediction
                for other_user_id, other_prediction in match_picks.items()
                if other_user_id != user_id
            ]
            underdog_bonus = (
                scoring_version >= CURRENT_SCORING_VERSION
                and qualifies_for_underdog_bonus(
                    prediction, result, other_predictions
                )
            )
            breakdown = score_breakdown(
                prediction, result, scoring_version, underdog_bonus
            )
            boosted = boost_assignments.get(user_id) == match_id
            if boosted:
                breakdown = [
                    (label, points * 2) for label, points in breakdown
                ]
            score_details.setdefault(match_id, {})[user_id] = {
                "points": sum(points for _, points in breakdown),
                "exact": prediction == result,
                "outcomeCorrect": outcome(*prediction) == outcome(*result),
                "boosted": boosted,
                "breakdown": [
                    {"label": label, "points": points}
                    for label, points in breakdown
                ],
            }
    return score_details


def round_eligible_payment_count(
    db: sqlite3.Connection,
    round_id: int,
    deadline: str | None,
) -> int:
    round_row = db.execute(
        "SELECT competition_id FROM rounds WHERE id = ?", (round_id,)
    ).fetchone()
    if round_row and round_row["competition_id"] is not None:
        return len(eligible_competition_user_ids(db, round_row["competition_id"]))
    return sum(
        payment_is_eligible(bool(payment["paid"]), payment["paid_at"], deadline)
        for payment in db.execute(
            """
            SELECT p.paid, p.paid_at
            FROM payments p JOIN users u ON u.id = p.user_id
            WHERE p.round_id = ? AND u.role = 'player'
            """,
            (round_id,),
        )
    )


def make_round_standings(
    db: sqlite3.Connection,
    round_id: int,
    score_details: dict[int, dict[int, dict[str, object]]] | None = None,
) -> list[dict[str, object]]:
    round_row = db.execute(
        "SELECT competition_id FROM rounds WHERE id = ?", (round_id,)
    ).fetchone()
    competition_id = round_row["competition_id"] if round_row else None
    deadline = (
        competition_entry_deadline(db, competition_id)
        if competition_id is not None
        else round_payment_deadline(db, round_id)
    )
    if score_details is None:
        score_details = calculate_round_score_details(db, round_id, deadline=deadline)
    eligible = eligible_round_user_ids(db, round_id, deadline)
    members = db.execute(
        (
            """
            SELECT u.*, cp.paid, cp.paid_at
            FROM users u
            LEFT JOIN competition_participants cp
              ON cp.user_id = u.id AND cp.competition_id = ?
            WHERE u.role = 'player'
            ORDER BY u.name COLLATE NOCASE, u.id
            """
            if competition_id is not None
            else """
            SELECT u.*, p.paid, p.paid_at
            FROM users u
            LEFT JOIN payments p ON p.user_id = u.id AND p.round_id = ?
            WHERE u.role = 'player'
            ORDER BY u.name COLLATE NOCASE, u.id
            """
        ),
        (competition_id if competition_id is not None else round_id,),
    ).fetchall()
    pick_counts = {
        row["user_id"]: row["pick_count"]
        for row in db.execute(
            """
            SELECT p.user_id, COUNT(*) AS pick_count
            FROM picks p JOIN matches m ON m.id = p.match_id
            WHERE m.round_id = ? AND m.cancelled = FALSE
            GROUP BY p.user_id
            """,
            (round_id,),
        )
    }
    standings = []
    for member in members:
        if member["id"] not in eligible or not pick_counts.get(member["id"], 0):
            continue
        member_scores = [
            match_scores[member["id"]]
            for match_scores in score_details.values()
            if member["id"] in match_scores
        ]
        standings.append(
            {
                "id": member["id"],
                "name": member["name"],
                "team": member["team"],
                "points": sum(item["points"] for item in member_scores),
                "exact": sum(item["exact"] for item in member_scores),
                "outcomeCorrect": sum(
                    item["outcomeCorrect"] for item in member_scores
                ),
                "picks": pick_counts[member["id"]],
            }
        )
    standings.sort(
        key=lambda entry: (
            -entry["points"],
            -entry["exact"],
            -entry["outcomeCorrect"],
            entry["name"].casefold(),
        )
    )
    rank = 0
    last_tiebreak = None
    for position, entry in enumerate(standings, start=1):
        tiebreak = (
            entry["points"],
            entry["exact"],
            entry["outcomeCorrect"],
        )
        if tiebreak != last_tiebreak:
            rank = position
            last_tiebreak = tiebreak
        entry["rank"] = rank
    return standings


def make_round_standings_with_movement(
    db: sqlite3.Connection,
    round_id: int,
    score_details: dict[int, dict[int, dict[str, object]]],
) -> list[dict[str, object]]:
    standings = make_round_standings(db, round_id, score_details)
    resolved_matches = db.execute(
        """
        SELECT id, starts_at, result_updated_at
        FROM matches
        WHERE round_id = ? AND cancelled = FALSE
          AND home_result IS NOT NULL AND away_result IS NOT NULL
        """,
        (round_id,),
    ).fetchall()
    latest_result = (
        max(
            resolved_matches,
            key=lambda match: datetime_utc_sort_key(
                match["result_updated_at"] or match["starts_at"]
            ),
        )
        if resolved_matches
        else None
    )
    if latest_result:
        previous_score_details = {
            match_id: match_scores
            for match_id, match_scores in score_details.items()
            if match_id != latest_result["id"]
        }
        previous_standings = make_round_standings(
            db, round_id, previous_score_details
        )
        previous_ranks = {
            entry["id"]: entry["rank"] for entry in previous_standings
        }
        for entry in standings:
            previous_rank = previous_ranks.get(entry["id"])
            if previous_rank is not None:
                entry["positionChange"] = previous_rank - entry["rank"]
    return standings


def validate_payout_percentages(value: object) -> list[int] | None:
    if not isinstance(value, list) or not 1 <= len(value) <= 10:
        return None
    if any(
        not isinstance(percent, int)
        or isinstance(percent, bool)
        or not 1 <= percent <= 100
        for percent in value
    ):
        return None
    if sum(value) != 100:
        return None
    return value


def stored_payout_percentages(
    db: sqlite3.Connection,
    setting_key: str,
) -> list[int]:
    row = db.execute(
        "SELECT value FROM app_settings WHERE key = ?", (setting_key,)
    ).fetchone()
    if row:
        try:
            percentages = validate_payout_percentages(json.loads(row["value"]))
        except (json.JSONDecodeError, TypeError):
            percentages = None
        if percentages:
            return percentages
    return [100]


def allocate_position_payouts(
    standings: list[dict[str, object]],
    pool_cents: int,
    percentages: list[int],
    *,
    redistribute_vacant: bool = False,
) -> list[dict[str, object]]:
    # Preserve the configured place weights. If fewer valid predictors than
    # prize positions exist, normalize only the occupied places to 100%.
    # With ties, occupied places are combined exactly as in the original rule.
    occupied = percentages[:len(standings)] if redistribute_vacant and standings else percentages
    denominator = sum(occupied) if redistribute_vacant and standings else 100
    payouts_by_place = [
        pool_cents * percent // denominator for percent in occupied
    ]
    if payouts_by_place and (redistribute_vacant and standings or sum(percentages) == 100):
        payouts_by_place[0] += pool_cents - sum(payouts_by_place)

    ordered = sorted(
        standings,
        key=lambda entry: (entry["rank"], entry["name"].casefold(), entry["id"]),
    )
    index = 0
    while index < len(ordered):
        rank = int(ordered[index]["rank"])
        end = index + 1
        while end < len(ordered) and ordered[end]["rank"] == rank:
            end += 1
        number_tied = end - index
        group_prize = sum(
            payouts_by_place[position - 1]
            for position in range(rank, rank + number_tied)
            if position <= len(payouts_by_place)
        )
        share, remainder = divmod(group_prize, number_tied)
        for offset, entry in enumerate(ordered[index:end]):
            entry["payoutCents"] = share + int(offset < remainder)
        index = end
    return standings


def make_competition_standings(
    db: sqlite3.Connection,
    competition: sqlite3.Row,
    *,
    user_id: int | None = None,
    user_round_points: dict[int, int] | None = None,
    redistribute_vacant: bool = False,
) -> list[dict[str, object]]:
    totals: dict[int, dict[str, object]] = {}
    rounds = db.execute(
        """
        SELECT r.id, r.scoring_version, EXISTS (
            SELECT 1 FROM picks p JOIN matches m ON m.id=p.match_id
            WHERE m.round_id=r.id AND m.cancelled=FALSE
        ) AS has_picks
        FROM rounds r WHERE r.competition_id = ? ORDER BY r.competition_round_number, r.id
        """,
        (competition["id"],),
    ).fetchall()
    for round_row in rounds:
        if user_round_points is not None:
            user_round_points[round_row["id"]] = 0
        if not round_row["has_picks"]:
            continue
        details = calculate_round_score_details(
            db, round_row["id"], round_row["scoring_version"]
        )
        for standing in make_round_standings(db, round_row["id"], details):
            if user_round_points is not None and standing["id"] == user_id:
                user_round_points[round_row["id"]] = standing["points"]
            total = totals.setdefault(
                standing["id"],
                {
                    **standing,
                    "points": 0,
                    "exact": 0,
                    "outcomeCorrect": 0,
                    "picks": 0,
                },
            )
            total["points"] += standing["points"]
            total["exact"] += standing["exact"]
            total["outcomeCorrect"] += standing["outcomeCorrect"]
            total["picks"] += standing["picks"]
    standings = sorted(
        totals.values(),
        key=lambda entry: (
            -entry["points"],
            -entry["exact"],
            -entry["outcomeCorrect"],
            entry["name"].casefold(),
            entry["id"],
        ),
    )
    previous_tiebreak = None
    rank = 0
    for position, entry in enumerate(standings, start=1):
        tiebreak = (
            entry["points"],
            entry["exact"],
            entry["outcomeCorrect"],
        )
        if tiebreak != previous_tiebreak:
            rank = position
            previous_tiebreak = tiebreak
        entry["rank"] = rank
    settled = get_pool_settlement(db, competition_id=competition["id"])
    if settled:
        amounts = {r["user_id"]: int(r["amount_cents"]) for r in db.execute(
            "SELECT user_id,amount_cents FROM prize_payouts WHERE round_id=?", (settled["round_id"],))}
        for entry in standings:
            entry["payoutCents"] = amounts.get(entry["id"], 0)
        return standings
    return allocate_position_payouts(
        standings,
        competition_financials(db, competition)["prizePoolCents"],
        competition_payout_percentages(competition),
        redistribute_vacant=redistribute_vacant or competition["status"] == "active",
    )


def make_public_latest_podium(db: Any) -> dict[str, object] | None:
    """Return only public ranking data of the most recently completed pool.

    Never promote an individual round of an unfinished season, an unfinished
    set of games, or an archived empty weekly pool. Settlement/audit time is
    authoritative; old imported pools without a closure record use last kickoff.
    The ordinary standings functions remain the source of ranks and tie-breaks.
    """
    candidate = db.execute("""
        WITH completed AS (
            SELECT CASE WHEN r.competition_id IS NULL THEN 'weekly' ELSE 'competition' END AS kind,
                   COALESCE(r.competition_id, r.id) AS pool_id,
                   MAX(julianday(m.starts_at)) AS last_kickoff
            FROM rounds r
            JOIN matches m ON m.round_id = r.id AND m.cancelled = FALSE
            LEFT JOIN competitions c ON c.id = r.competition_id
            WHERE r.status = 'finished'
              AND (r.competition_id IS NULL OR
                   (c.status = 'finished' AND NOT EXISTS (
                       SELECT 1 FROM rounds pending
                       WHERE pending.competition_id = c.id AND pending.status <> 'finished'
                   )))
            GROUP BY 1, 2
            HAVING COUNT(*) = COUNT(CASE WHEN m.home_result IS NOT NULL
                         AND m.away_result IS NOT NULL AND julianday(m.starts_at) <= julianday(?)
                         THEN 1 END)
        ), closures AS (
            SELECT entity_type, entity_id, MAX(julianday(created_at)) AS closed_at
            FROM admin_audit_log
            WHERE (entity_type = 'competition' AND action = 'finished')
               OR (entity_type = 'round' AND action = 'updated'
                   AND REPLACE(details, ' ', '') LIKE ?
                   AND REPLACE(details, ' ', '') LIKE ?)
            GROUP BY entity_type, entity_id
        )
        SELECT p.kind, p.pool_id, s.round_id AS settlement_round_id
        FROM completed p
        LEFT JOIN pool_settlements s ON
               (p.kind = 'weekly' AND s.competition_id IS NULL AND s.round_id = p.pool_id)
            OR (p.kind = 'competition' AND s.competition_id = p.pool_id)
        LEFT JOIN closures a ON a.entity_id = CAST(p.pool_id AS TEXT)
            AND a.entity_type = CASE WHEN p.kind = 'weekly' THEN 'round' ELSE 'competition' END
        ORDER BY COALESCE(julianday(s.settled_at), a.closed_at, p.last_kickoff) DESC,
                 p.last_kickoff DESC, p.kind, p.pool_id DESC
        LIMIT 1
        """, (datetime.now(timezone.utc).isoformat(),
              '%"statusBefore":"active"%',
              '%"statusAfter":"finished"%')).fetchone()
    if not candidate:
        return None
    kind, pool_id = candidate["kind"], int(candidate["pool_id"])
    payout_round_id = candidate["settlement_round_id"]
    if kind == "competition":
        pool = db.execute(
            f"SELECT {COMPETITION_FIELDS} FROM competitions WHERE id=?", (pool_id,)
        ).fetchone()
        if not pool:
            return None
        standings = make_competition_standings(db, pool)
        period = pool["season"]
        if payout_round_id is None:
            last = db.execute("""SELECT id FROM rounds WHERE competition_id=?
                ORDER BY competition_round_number DESC, id DESC LIMIT 1""", (pool_id,)).fetchone()
            payout_round_id = last["id"] if last else None
    else:
        pool = db.execute(
            f"SELECT {ROUND_FIELDS} FROM rounds WHERE id=?", (pool_id,)
        ).fetchone()
        if not pool:
            return None
        standings = make_round_standings(db, pool_id)
        period = pool["date_range"]
        payout_round_id = pool_id
    # Never use projected/allocated prizes. Legacy registered prizes and
    # settled wallet credits are read from the existing payment ledger.
    payouts = {row["user_id"]: int(row["amount_cents"]) for row in db.execute(
        "SELECT user_id, amount_cents FROM prize_payouts WHERE round_id=?", (payout_round_id,)
    )}
    return {
        "kind": kind, "id": pool_id, "name": pool["name"], "period": period,
        "standings": [
            {"rank": int(entry["rank"]), "name": entry["name"], "team": entry["team"],
             "points": int(entry["points"]), "exact": int(entry["exact"]),
             "outcomeCorrect": int(entry["outcomeCorrect"]),
             "payoutCents": payouts.get(entry["id"], 0)}
            for entry in standings if 1 <= entry["rank"] <= 3
        ],
    }


def ensure_winner_verification_codes(
    db: sqlite3.Connection,
    round_id: int,
    winners: list[dict[str, object]],
) -> dict[int, str]:
    codes: dict[int, str] = {}
    for winner in winners:
        user_id = int(winner["id"])
        existing = db.execute(
            "SELECT code FROM winner_verifications WHERE round_id = ? AND user_id = ?",
            (round_id, user_id),
        ).fetchone()
        while existing is None:
            code = "-".join(secrets.token_hex(2).upper() for _ in range(3))
            db.execute(
                """
                INSERT OR IGNORE INTO winner_verifications(round_id, user_id, code)
                VALUES (?, ?, ?)
                """,
                (round_id, user_id, code),
            )
            existing = db.execute(
                "SELECT code FROM winner_verifications WHERE round_id = ? AND user_id = ?",
                (round_id, user_id),
            ).fetchone()
        codes[user_id] = existing["code"]
    return codes


def make_finished_round_summary(
    db: sqlite3.Connection,
    round_row: sqlite3.Row | None,
    user_id: int,
    *,
    redistribute_vacant: bool = False,
) -> dict[str, object] | None:
    if round_row is None:
        return None
    competition = (
        db.execute(
            f"SELECT {COMPETITION_FIELDS} FROM competitions WHERE id = ?",
            (round_row["competition_id"],),
        ).fetchone()
        if round_row["competition_id"] is not None
        else None
    )
    if round_row["competition_id"] is not None and (
        competition is None or competition["status"] != "finished"
    ):
        return None
    if competition:
        final_round = db.execute(
            """
            SELECT id FROM rounds WHERE competition_id = ?
            ORDER BY competition_round_number DESC, id DESC LIMIT 1
            """,
            (competition["id"],),
        ).fetchone()
        if final_round is None or final_round["id"] != round_row["id"]:
            return None

    if competition:
        competition_rounds = db.execute(
            """
            SELECT id, status FROM rounds
            WHERE competition_id = ? ORDER BY competition_round_number, id
            """,
            (competition["id"],),
        ).fetchall()
        if (
            len(competition_rounds) != competition["round_count"]
            or any(item["status"] != "finished" for item in competition_rounds)
        ):
            return None
        incomplete_competition_match = db.execute(
            """
            SELECT 1 FROM matches m
            JOIN rounds r ON r.id = m.round_id
            WHERE r.competition_id = ? AND m.cancelled = FALSE
              AND (m.home_result IS NULL OR m.away_result IS NULL)
            LIMIT 1
            """,
            (competition["id"],),
        ).fetchone()
        if incomplete_competition_match:
            return None
    matches = db.execute(
        """
        SELECT m.*, t.name AS tournament_name
        FROM matches m LEFT JOIN tournaments t ON t.id = m.tournament_id
        WHERE m.round_id = ? ORDER BY m.starts_at, m.id
        """,
        (round_row["id"],),
    ).fetchall()
    valid_matches = [match for match in matches if not match["cancelled"]]
    if any(not match_has_started(match["starts_at"]) for match in valid_matches):
        return None
    if (not competition and not valid_matches) or (
        not competition and any(
        match["home_result"] is None or match["away_result"] is None
        for match in valid_matches
        )
    ):
        return None

    deadline = (
        competition_entry_deadline(db, competition["id"])
        if competition
        else round_payment_deadline(db, round_row["id"])
    )
    settled = get_pool_settlement(db, round_id=round_row["id"])
    frozen_ids = set(json.loads(settled["eligible_ids"])) if settled else None
    if competition:
        player_rows = db.execute(
            """
            SELECT u.id, u.name, u.is_blocked, cp.paid, cp.paid_at FROM users u
            JOIN competition_participants cp ON cp.user_id = u.id
            WHERE cp.competition_id = ? AND u.role = 'player' 
            ORDER BY u.name COLLATE NOCASE, u.id
            """,
            (competition["id"],),
        ).fetchall()
    else:
        player_rows = db.execute(
            """
            SELECT u.id, u.name, u.is_blocked, p.paid, p.paid_at FROM users u
            JOIN payments p ON p.user_id = u.id AND p.round_id = ?
            WHERE u.role = 'player' 
            ORDER BY u.name COLLATE NOCASE, u.id
            """,
            (round_row["id"],),
        ).fetchall()
    players = [
        player
        for player in player_rows
        if (player["id"] in frozen_ids if frozen_ids is not None else
            not player["is_blocked"] and payment_is_eligible(bool(player["paid"]), player["paid_at"], deadline))
    ]
    picks_by_user: dict[int, dict[int, tuple[int, int]]] = {
        player["id"]: {} for player in players
    }
    for row in db.execute(
        """
        SELECT p.user_id, p.match_id, p.home_score, p.away_score
        FROM picks p
        JOIN matches m ON m.id = p.match_id
        JOIN users u ON u.id = p.user_id
        WHERE m.round_id = ? AND u.role = 'player' 
        """,
        (round_row["id"],),
    ):
        if row["user_id"] not in picks_by_user:
            continue
        picks_by_user[row["user_id"]][row["match_id"]] = (
            row["home_score"],
            row["away_score"],
        )

    scoring_version = round_row["scoring_version"]
    score_details = calculate_round_score_details(
        db, round_row["id"], scoring_version, deadline
    )
    final_match_id, _ = round_boost_assignments(
        db,
        round_row["id"],
        scoring_version,
        {player["id"] for player in players},
    )
    player_scores = []
    for player in players:
        player_picks = picks_by_user[player["id"]]
        if not any(match["id"] in player_picks for match in valid_matches):
            continue
        player_details = [
            match_scores[player["id"]]
            for match_scores in score_details.values()
            if player["id"] in match_scores
        ]
        player_scores.append(
            {
                "id": player["id"],
                "name": player["name"],
                "points": sum(item["points"] for item in player_details),
                "exact": sum(item["exact"] for item in player_details),
                "outcomeCorrect": sum(
                    item["outcomeCorrect"] for item in player_details
                ),
            }
        )

    winners: list[dict[str, object]] = []
    paid_rows = db.execute(
        """
        SELECT p.paid_at
        FROM payments p JOIN users u ON u.id = p.user_id
        WHERE p.round_id = ? AND p.paid = 1 AND u.role = 'player'
        """,
        (round_row["id"],),
    ).fetchall()
    if competition:
        financials = competition_financials(db, competition)
        gross_pool_cents = financials["grossCents"]
        admin_fee_cents = financials["adminFeeCents"]
        pool_cents = financials["prizePoolCents"]
    else:
        gross_pool_cents = round_row["prize_cents"] * sum(
            payment_is_eligible(True, payment["paid_at"], deadline)
            for payment in paid_rows
        )
        admin_fee_cents = (
            gross_pool_cents * round_row["admin_fee_percent"] // 100
        )
        pool_cents = gross_pool_cents - admin_fee_cents
    final_standings = make_round_standings(
        db, round_row["id"], score_details
    )
    if competition:
        final_standings = make_competition_standings(db, competition, redistribute_vacant=redistribute_vacant)
        player_scores = [
            {
                "id": entry["id"],
                "name": entry["name"],
                "points": entry["points"],
                "exact": entry["exact"],
                "outcomeCorrect": entry["outcomeCorrect"],
            }
            for entry in final_standings
        ]
        winners = [
            {
                "id": entry["id"],
                "name": entry["name"],
                "points": entry["points"],
                "exact": entry["exact"],
                "outcomeCorrect": entry["outcomeCorrect"],
                "payoutCents": entry["payoutCents"],
            }
            for entry in final_standings
            if entry["payoutCents"] > 0
        ]
    else:
        try:
            percentages = validate_payout_percentages(
                json.loads(round_row["payout_percentages"])
            )
        except (json.JSONDecodeError, TypeError):
            percentages = None
        percentages = percentages or [100]
        allocate_position_payouts(final_standings, pool_cents, percentages, redistribute_vacant=redistribute_vacant)
        if settled:
            amounts = {r["user_id"]: int(r["amount_cents"]) for r in db.execute(
                "SELECT user_id,amount_cents FROM prize_payouts WHERE round_id=?", (round_row["id"],))}
            for entry in final_standings:
                entry["payoutCents"] = amounts.get(entry["id"], 0)
        winners = [
            {
                **entry,
                "id": entry["id"],
                "payoutCents": entry["payoutCents"],
            }
            for entry in final_standings
            if entry["payoutCents"] > 0
        ]
    verification_codes = ensure_winner_verification_codes(
        db, round_row["id"], winners
    )
    payout_rows = {
        row["user_id"]: row
        for row in db.execute(
            "SELECT user_id, amount_cents, paid_at FROM prize_payouts WHERE round_id = ?",
            (round_row["id"],),
        )
    }
    for winner in winners:
        payout = payout_rows.get(winner["id"])
        winner["paidCents"] = payout["amount_cents"] if payout else 0
        winner["paidAt"] = payout["paid_at"] if payout else None

    winner_picks = {
        winner["id"]: picks_by_user.get(winner["id"], {})
        for winner in winners
    }
    comparison = []
    user_picks = picks_by_user.get(user_id, {})
    for match in matches:
        result = (match["home_result"], match["away_result"])
        cancelled = bool(match["cancelled"])
        user_pick = user_picks.get(match["id"])
        user_score = score_details.get(match["id"], {}).get(user_id)
        comparison.append(
            {
                "id": match["id"],
                "startsAt": match["starts_at"],
                "home": match["home_team"],
                "away": match["away_team"],
                "tournament": match["tournament_name"],
                "isFinal": bool(match["is_final"]),
                "homeResult": result[0],
                "awayResult": result[1],
                "cancelled": cancelled,
                "userPick": list(user_pick) if user_pick else None,
                "userPoints": user_score["points"] if user_score else 0,
                "userBreakdown": user_score["breakdown"] if user_score else [],
                "userBoosted": bool(user_score and user_score["boosted"]),
                "userExact": bool(user_pick and not cancelled and user_pick == result),
                "winnerPicks": [
                    {
                        "userId": winner["id"],
                        "name": winner["name"],
                        "pick": (
                            list(winner_picks[winner["id"]][match["id"]])
                            if match["id"] in winner_picks[winner["id"]]
                            else None
                        ),
                        "points": score_details.get(match["id"], {})
                        .get(winner["id"], {})
                        .get("points", 0),
                        "boosted": bool(
                            score_details.get(match["id"], {})
                            .get(winner["id"], {})
                            .get("boosted", False)
                        ),
                        "breakdown": score_details.get(match["id"], {})
                        .get(winner["id"], {})
                        .get("breakdown", []),
                        "exact": bool(
                            not cancelled
                            and winner_picks[winner["id"]].get(match["id"]) == result
                        ),
                    }
                    for winner in winners
                ],
            }
        )

    user_winner = next(
        (winner for winner in winners if winner["id"] == user_id),
        None,
    )
    user_standing = next(
        (entry for entry in final_standings if entry["id"] == user_id),
        None,
    )
    return {
        "id": round_row["id"],
        "name": round_row["name"],
        "dateRange": round_row["date_range"],
        "scoringVersion": scoring_version,
        "finalMatchId": final_match_id,
        "poolCents": pool_cents,
        "settlement": settlement_info(settled),
        "grossPoolCents": gross_pool_cents,
        "adminFeeCents": admin_fee_cents,
        "competitionId": competition["id"] if competition else None,
        "competitionName": competition["name"] if competition else None,
        "competitionSeason": competition["season"] if competition else None,
        "isWinner": user_winner is not None,
        "userRank": user_standing["rank"] if user_standing else None,
        "userPoints": next(
            (player["points"] for player in player_scores if player["id"] == user_id),
            0,
        ),
        "userExact": next(
            (player["exact"] for player in player_scores if player["id"] == user_id),
            0,
        ),
        "userPayoutCents": user_winner["payoutCents"] if user_winner else 0,
        "userVerificationCode": (
            verification_codes[user_id] if user_winner else None
        ),
        "winners": winners,
        "matches": comparison,
    }


def available_user_rounds(
    db: sqlite3.Connection,
    user_id: int,
) -> list[sqlite3.Row]:
    candidates = db.execute(
        """
        SELECT r.id, r.name, r.date_range, r.status, r.competition_id,
               r.competition_round_number, c.name AS competition_name,
               c.season AS competition_season
        FROM rounds r
        LEFT JOIN competitions c ON c.id = r.competition_id
        WHERE r.competition_id IS NOT NULL
           OR r.status = 'active'
           OR r.id = (
                SELECT MAX(weekly_round.id) FROM rounds weekly_round
                WHERE weekly_round.competition_id IS NULL
           )
        ORDER BY CASE WHEN r.competition_id IS NULL THEN 0 ELSE 1 END,
                 c.id DESC, r.competition_round_number DESC, r.id DESC
        """
    ).fetchall()
    checked_competitions: set[int] = set()
    eligible_competitions: set[int] = set()
    filtered = []
    for row in candidates:
        competition_id = row["competition_id"]
        if competition_id is not None and competition_id not in checked_competitions:
            checked_competitions.add(competition_id)
            if user_id in eligible_competition_user_ids(db, competition_id):
                eligible_competitions.add(competition_id)
        if competition_id is not None and competition_id not in eligible_competitions:
            continue
        filtered.append(row)
    return filtered


def preferred_competition_round_ids(
    db: Any, competition_ids: set[int],
) -> dict[int, int]:
    """Choose the calendar's first unresolved round, not the last registered.

    The same selection is used for the catalog, account and public detail.
    Missing results in a started round remain pending; completed and cancelled
    games do not hold the selection. A single grouped query serves all seasons.
    """
    if not competition_ids:
        return {}
    placeholders = ", ".join("?" for _ in competition_ids)
    rows = db.execute(
        f"""
        SELECT r.id, r.competition_id, r.competition_round_number, r.status,
               c.status AS competition_status, COUNT(m.id) AS match_count,
               MIN(CASE WHEN m.cancelled = FALSE
                         AND (m.home_result IS NULL OR m.away_result IS NULL)
                        THEN julianday(m.starts_at) END) AS pending_start
        FROM rounds r JOIN competitions c ON c.id = r.competition_id
        LEFT JOIN matches m ON m.round_id = r.id
        WHERE r.competition_id IN ({placeholders})
        GROUP BY r.id, r.competition_id, r.competition_round_number, r.status, c.status
        ORDER BY r.competition_id, r.competition_round_number, r.id
        """,
        tuple(sorted(competition_ids)),
    ).fetchall()
    grouped: dict[int, list] = {}
    for row in rows:
        grouped.setdefault(row["competition_id"], []).append(row)
    preferred = {}
    for competition_id, rounds in grouped.items():
        latest = rounds[-1]
        if latest["competition_status"] == "finished":
            preferred[competition_id] = latest["id"]
            continue
        open_rounds = [r for r in rounds if r["status"] != "finished"]
        pending = [r for r in open_rounds if r["pending_start"] is not None]
        selected = min(
            pending, key=lambda r: (r["pending_start"], r["competition_round_number"] or 0, r["id"])
        ) if pending else next(
            (r for r in open_rounds if not r["match_count"]), latest
        )
        preferred[competition_id] = selected["id"]
    return preferred


def preferred_active_round(
    db: sqlite3.Connection,
    requested_round_id: int | None = None,
    available_rounds: list[sqlite3.Row] | None = None,
) -> sqlite3.Row | None:
    available_rounds = available_rounds or []
    available_ids = {row["id"] for row in available_rounds}
    if requested_round_id is not None and requested_round_id in available_ids:
        selected = db.execute(
            f"SELECT {ROUND_FIELDS}, {pool_logo_projection('weekly')} FROM rounds WHERE id = ?",
            (requested_round_id,),
        ).fetchone()
        if selected:
            return selected
    selected_option = next(
        (
            row for row in available_rounds
            if row["status"] == "active" and row["competition_id"] is None
        ),
        None,
    )
    if selected_option is None:
        active_competition_rounds = [
            row for row in available_rounds
            if row["status"] == "active" and row["competition_id"] is not None
        ]
        if active_competition_rounds:
            selected_option = min(
                active_competition_rounds,
                key=lambda row: (
                    -row["competition_id"],
                    row["competition_round_number"] or row["id"],
                ),
            )
    if selected_option is None:
        selected_option = next(
            (row for row in available_rounds if row["competition_id"] is None),
            None,
        ) or next(iter(available_rounds), None)
    if selected_option is None:
        return None
    return db.execute(
        f"SELECT {ROUND_FIELDS}, {pool_logo_projection('weekly')} FROM rounds WHERE id = ?", (selected_option["id"],)
    ).fetchone()


def make_account_overview(db: Any, user_id: int, compact: bool = False) -> dict[str, object]:
    """Private, read-only account dashboard; reuse official standings and payouts."""
    pools = []
    payouts = {
        row["round_id"]: int(row["amount_cents"])
        for row in db.execute(
            "SELECT round_id, amount_cents FROM prize_payouts WHERE user_id = ?",
            (user_id,),
        )
    }
    weekly = db.execute(
        f"""
        SELECT {','.join('r.' + field for field in ROUND_FIELDS.split(','))},
               {pool_logo_projection("weekly", "r") if compact else "r.logo_data_url"},
               p.paid AS user_paid, p.paid_at AS user_paid_at
        FROM rounds r
        LEFT JOIN payments p ON p.round_id = r.id AND p.user_id = ?
        WHERE r.competition_id IS NULL AND (
            p.paid = 1 OR EXISTS (
                SELECT 1 FROM picks pk JOIN matches m ON m.id = pk.match_id
                WHERE pk.user_id = ? AND m.round_id = r.id
            ) OR EXISTS (
                SELECT 1 FROM prize_payouts pr
                WHERE pr.user_id = ? AND pr.round_id = r.id
            )
        )
        ORDER BY r.id DESC
        """,
        (user_id, user_id, user_id),
    ).fetchall()
    for row in weekly:
        deadline = round_payment_deadline(db, row["id"])
        eligible = payment_is_eligible(
            bool(row["user_paid"]), row["user_paid_at"], deadline
        )
        closed = row["status"] == "finished" or (deadline is not None and match_has_started(deadline))
        standing = next(
            (s for s in make_round_standings(db, row["id"]) if s["id"] == user_id),
            None,
        ) if eligible else None
        pools.append({
            "kind": "weekly", "id": row["id"], "name": row["name"],
            "period": row["date_range"], "status": row["status"],
            "logoDataUrl": row["logo_data_url"], "roundId": row["id"],
            "participation": "paid" if eligible else (
                "ineligible" if closed or row["user_paid"] else "pending"
            ),
            "rank": standing["rank"] if standing else None,
            "points": standing["points"] if standing else 0,
            "exact": standing["exact"] if standing else 0,
            "outcomeCorrect": standing["outcomeCorrect"] if standing else 0,
            "payoutCents": payouts.get(row["id"], 0),
        })
    competitions = db.execute(
        f"""
        SELECT {','.join('c.' + field for field in COMPETITION_FIELDS.split(','))},
               {pool_logo_projection("competition", "c") if compact else "c.logo_data_url"},
               cp.paid AS user_paid, cp.paid_at AS user_paid_at
        FROM competitions c JOIN competition_participants cp
          ON cp.competition_id = c.id
        WHERE cp.user_id = ?
        ORDER BY c.id DESC
        """,
        (user_id,),
    ).fetchall()
    preferred_rounds = preferred_competition_round_ids(db, {row["id"] for row in competitions})
    for row in competitions:
        eligible = user_id in eligible_competition_user_ids(db, row["id"])
        rounds = db.execute(
            """
            SELECT id, status FROM rounds WHERE competition_id = ?
            ORDER BY competition_round_number DESC, id DESC
            """,
            (row["id"],),
        ).fetchall()
        standing = next(
            (s for s in make_competition_standings(db, row) if s["id"] == user_id),
            None,
        ) if eligible else None
        pools.append({
            "kind": "competition", "id": row["id"], "name": row["name"],
            "period": row["season"], "status": row["status"],
            "logoDataUrl": row["logo_data_url"],
            "roundId": preferred_rounds.get(row["id"]) if eligible else None,
            "participation": "paid" if eligible else (
                "ineligible" if not competition_entry_open(db, row["id"]) or row["user_paid"] else "pending"
            ),
            "rank": standing["rank"] if standing else None,
            "points": standing["points"] if standing else 0,
            "exact": standing["exact"] if standing else 0,
            "outcomeCorrect": standing["outcomeCorrect"] if standing else 0,
            "payoutCents": sum(payouts.get(r["id"], 0) for r in rounds),
        })
    confirmed = [pool for pool in pools if pool["participation"] == "paid"]
    return {
        "pools": pools,
        "summary": {
            "active": sum(pool["status"] == "active" for pool in confirmed),
            "finished": sum(pool["status"] == "finished" for pool in confirmed),
            "titles": sum(pool["status"] == "finished" and pool["rank"] == 1 for pool in confirmed),
            "points": sum(pool["points"] for pool in confirmed),
            "exact": sum(pool["exact"] for pool in confirmed),
            "outcomeCorrect": sum(pool["outcomeCorrect"] for pool in confirmed),
            "payoutCents": sum(payouts.values()),
        },
    }


def make_player_notice_summary(
    db: Any,
    user_id: int,
    available_rounds: list,
    picks_by_match: dict,
    now: datetime,
) -> dict[str, object]:
    """Read-only pending tasks and upcoming matches for own participations.

    Limit the horizon to seven days to avoid showing every future season round
    at once. Reuse the existing availability/eligibility and saved-pick data.
    No calls to the live-score provider and no additional HTTP polling.
    """
    available_ids = {row["id"] for row in available_rounds if row["status"] == "active"}
    grouped = {}
    if available_ids:
        for row in db.execute(
            """
            SELECT r.id AS round_id, r.name AS round_name, r.competition_id,
                   r.competition_round_number, r.scoring_version,
                   c.name AS competition_name, c.season AS competition_season,
                   m.id AS match_id, m.starts_at, m.home_team, m.away_team,
                   m.home_result, m.away_result, t.name AS tournament_name,
                   pay.paid AS weekly_paid, pay.paid_at AS weekly_paid_at,
                   b.match_id AS boost_match_id
            FROM matches m JOIN rounds r ON r.id = m.round_id
            LEFT JOIN competitions c ON c.id = r.competition_id
            LEFT JOIN tournaments t ON t.id = m.tournament_id
            LEFT JOIN competition_participants cp
              ON cp.competition_id = r.competition_id AND cp.user_id = ?
            LEFT JOIN payments pay ON pay.round_id = r.id AND pay.user_id = ?
            LEFT JOIN round_boosters b ON b.round_id = r.id AND b.user_id = ?
            WHERE r.status = 'active' AND m.cancelled = FALSE
              AND (r.competition_id IS NULL OR (c.status = 'active' AND cp.paid = 1))
            """,
            (user_id, user_id, user_id),
        ):
            if row["round_id"] in available_ids:
                grouped.setdefault(row["round_id"], []).append(row)
    horizon = now + timedelta(days=7)
    notices = []
    agenda = []
    for round_id, matches in grouped.items():
        matches.sort(key=lambda row: (datetime_utc_sort_key(row["starts_at"]), row["match_id"]))
        first = matches[0]
        deadline = first["starts_at"]
        # Season rounds are in available_rounds only for eligible members.
        eligible = first["competition_id"] is not None or payment_is_eligible(
            bool(first["weekly_paid"]), first["weekly_paid_at"], deadline
        )
        has_picks = any(match["match_id"] in picks_by_match for match in matches)
        payment_pending = (
            first["competition_id"] is None and not eligible and has_picks
            and now < datetime_utc_sort_key(deadline) <= horizon
        )
        if not eligible and not payment_pending:
            continue
        upcoming = [
            match for match in matches
            if now < datetime_utc_sort_key(match["starts_at"]) <= horizon
            and (match["home_result"] is None or match["away_result"] is None)
        ]
        # Keep saved picks as well as pending ones. The agenda is independent
        # of whether this round currently has any action reminders.
        for match in upcoming:
            agenda.append({
                "roundId": round_id,
                "roundName": first["round_name"],
                "competitionId": first["competition_id"],
                "competitionName": first["competition_name"],
                "competitionSeason": first["competition_season"],
                "roundNumber": first["competition_round_number"],
                "matchId": match["match_id"],
                "startsAt": datetime_utc_sort_key(match["starts_at"]).isoformat(),
                "home": match["home_team"],
                "away": match["away_team"],
                "tournament": match["tournament_name"],
                "pick": picks_by_match.get(match["match_id"]),
                "boosted": first["boost_match_id"] == match["match_id"],
                "paymentPending": payment_pending,
            })
        missing = [
            match for match in upcoming if match["match_id"] not in picks_by_match
        ] if eligible else []
        boost_pending = bool(
            eligible and upcoming and first["scoring_version"] >= CURRENT_SCORING_VERSION
            and first["boost_match_id"] is None
        )
        if not (missing or boost_pending or payment_pending):
            continue
        next_match = missing[0] if missing else upcoming[0] if upcoming else first
        notices.append({
            "roundId": round_id,
            "name": first["round_name"],
            "competitionName": first["competition_name"],
            "competitionSeason": first["competition_season"],
            "roundNumber": first["competition_round_number"],
            "missingPickCount": len(missing),
            "boostPending": boost_pending,
            "paymentPending": payment_pending,
            "nextAt": deadline if payment_pending else next_match["starts_at"],
            "nextMatch": {
                "home": next_match["home_team"],
                "away": next_match["away_team"],
                "startsAt": next_match["starts_at"],
            } if missing else None,
        })
    notices.sort(key=lambda item: (datetime_utc_sort_key(item["nextAt"]), item["roundId"]))
    pending_deposits = db.execute(
        "SELECT COUNT(*) AS total FROM wallet_deposits WHERE user_id = ? AND status = 'pending'",
        (user_id,),
    ).fetchone()["total"]
    agenda.sort(key=lambda item: (
        datetime_utc_sort_key(item["startsAt"]), item["roundId"], item["matchId"]
    ))
    return {"rounds": notices, "pendingDepositCount": int(pending_deposits), "agenda": agenda}


def build_history_state(db: Any, user_id: int, season: str | None = None) -> dict[str, object]:
    competition_years, weekly_years, seasons = pool_season_index(db)
    where, params = ("1=1", ()) if season in (None, "all") else scoped_round_where(competition_years, weekly_years, season)
    history_rows = db.execute(
        f"SELECT {ROUND_FIELDS} FROM rounds WHERE status = 'finished' AND {where} ORDER BY id DESC", params
    ).fetchall()
    history = []
    for old_round in history_rows:
        old_competition = (
            db.execute(
                f"SELECT {COMPETITION_FIELDS} FROM competitions WHERE id = ?",
                (old_round["competition_id"],),
            ).fetchone()
            if old_round["competition_id"] is not None
            else None
        )
        if old_competition and user_id not in eligible_competition_user_ids(
            db, old_competition["id"]
        ):
            continue
        old_score_details = calculate_round_score_details(
            db, old_round["id"], old_round["scoring_version"]
        )
        old_final_match_id, _ = round_boost_assignments(
            db, old_round["id"], old_round["scoring_version"]
        )
        old_standings = make_round_standings_with_movement(
            db, old_round["id"], old_score_details
        )
        user_standing = next(
            (entry for entry in old_standings if entry["id"] == user_id),
            None,
        )
        history_deadline = (
            competition_entry_deadline(db, old_competition["id"])
            if old_competition
            else round_payment_deadline(db, old_round["id"])
        )
        history_paid_count = round_eligible_payment_count(
            db,
            old_round["id"],
            history_deadline,
        )
        history_gross_pool = history_paid_count * old_round["prize_cents"]
        history_net_pool = (
            history_gross_pool
            * (100 - old_round["admin_fee_percent"])
            // 100
        )
        if old_round["competition_id"] is None:
            try:
                old_percentages = validate_payout_percentages(
                    json.loads(old_round["payout_percentages"])
                )
            except (json.JSONDecodeError, TypeError):
                old_percentages = None
            allocate_position_payouts(
                old_standings,
                history_net_pool,
                old_percentages or [100],
            )
            settled_history = get_pool_settlement(db, round_id=old_round["id"])
            if settled_history:
                history_gross_pool = int(settled_history["gross_cents"])
                history_net_pool = int(settled_history["prize_cents"])
                apply_settled_weekly_payouts(db, old_round["id"], old_standings)
        round_payment = db.execute(
            (
                "SELECT paid, paid_at FROM competition_participants "
                "WHERE competition_id = ? AND user_id = ?"
                if old_competition
                else "SELECT paid, paid_at FROM payments WHERE round_id = ? AND user_id = ?"
            ),
            (
                old_competition["id"] if old_competition else old_round["id"],
                user_id,
            ),
        ).fetchone()
        eligible = bool(
            round_payment
            and payment_is_eligible(
                bool(round_payment["paid"]),
                round_payment["paid_at"],
                history_deadline,
            )
        )
        old_matches = db.execute(
            """
            SELECT m.*, t.name AS tournament_name
            FROM matches m LEFT JOIN tournaments t ON t.id = m.tournament_id
            WHERE m.round_id = ? AND (
                m.cancelled = TRUE OR (
                    m.home_result IS NOT NULL AND m.away_result IS NOT NULL
                    AND m.cancelled = FALSE
                )
            )
            ORDER BY m.starts_at, m.id
            """,
            (old_round["id"],),
        ).fetchall()
        old_picks_by_match: dict[int, list[dict[str, object]]] = {}
        history_picks_query = (
            """
            SELECT p.match_id, p.user_id, u.name, p.home_score, p.away_score,
                   m.home_result, m.away_result, m.cancelled, m.starts_at
            FROM picks p
            JOIN matches m ON m.id = p.match_id
            JOIN users u ON u.id = p.user_id
            JOIN competition_participants cp
              ON cp.user_id = p.user_id AND cp.competition_id = ?
            WHERE m.round_id = ? AND cp.paid = 1
              AND u.role = 'player' AND u.is_blocked = 0
              AND (
                m.cancelled = TRUE OR (
                    m.home_result IS NOT NULL AND m.away_result IS NOT NULL
                )
              )
              AND (
                cp.paid_at IS NULL OR CAST(? AS TEXT) IS NULL
                OR julianday(cp.paid_at) < julianday(?)
              )
            ORDER BY u.name COLLATE NOCASE, u.id
            """
            if old_competition
            else
            """
            SELECT p.match_id, p.user_id, u.name, p.home_score, p.away_score,
                   m.home_result, m.away_result, m.cancelled, m.starts_at
            FROM picks p
            JOIN matches m ON m.id = p.match_id
            JOIN users u ON u.id = p.user_id
            JOIN payments pay ON pay.user_id = p.user_id
                             AND pay.round_id = m.round_id
            WHERE m.round_id = ? AND pay.paid = 1
              AND u.role = 'player' AND u.is_blocked = 0
              AND (
                m.cancelled = TRUE OR (
                    m.home_result IS NOT NULL AND m.away_result IS NOT NULL
                )
              )
              AND (
                pay.paid_at IS NULL OR CAST(? AS TEXT) IS NULL
                OR julianday(pay.paid_at) < julianday(?)
              )
            ORDER BY u.name COLLATE NOCASE, u.id
              """
        )
        history_pick_params = (
              (
                  old_competition["id"],
                  old_round["id"],
                  history_deadline,
                  history_deadline,
              )
              if old_competition
              else (old_round["id"], history_deadline, history_deadline)
        )
        for pick in db.execute(history_picks_query, history_pick_params):
            if not match_has_started(pick["starts_at"]) and pick["user_id"] != user_id:
                continue
            prediction = (pick["home_score"], pick["away_score"])
            result = (pick["home_result"], pick["away_result"])
            scored = old_score_details.get(pick["match_id"], {}).get(
                pick["user_id"]
            )
            old_picks_by_match.setdefault(pick["match_id"], []).append(
                {
                    "userId": pick["user_id"],
                    "name": pick["name"],
                    "pick": list(prediction),
                    "points": scored["points"] if scored else 0,
                    "boosted": bool(scored and scored["boosted"]),
                    "breakdown": scored["breakdown"] if scored else [],
                    "exact": bool(
                        not pick["cancelled"] and prediction == result
                    ),
                }
            )
        history.append(
            {
                "id": old_round["id"],
                "name": old_round["name"],
                "dateRange": old_round["date_range"],
                "status": old_round["status"],
                "scoringVersion": old_round["scoring_version"],
                "competitionId": old_round["competition_id"],
                "competitionName": old_competition["name"] if old_competition else None,
                "competitionSeason": old_competition["season"] if old_competition else None,
                "seasonYear": catalog_text_year(old_competition["season"]) if old_competition else (int(weekly_years[old_round["id"]]) if weekly_years.get(old_round["id"], "unknown") != "unknown" else None),
                "competitionRoundNumber": old_round["competition_round_number"],
                "finalMatchId": old_final_match_id,
                "prizePoolCents": (
                    history_net_pool
                    if old_round["competition_id"] is None
                    else 0
                ),
                "points": user_standing["points"] if user_standing else 0,
                "exact": user_standing["exact"] if user_standing else 0,
                "eligible": eligible,
                "rank": user_standing["rank"] if user_standing else None,
                "standings": old_standings,
                "paidOutCents": db.execute(
                    "SELECT CAST(COALESCE(SUM(amount_cents), 0) AS BIGINT) "
                    "FROM prize_payouts WHERE round_id = ?",
                    (old_round["id"],),
                ).fetchone()[0],
                "payouts": [
                    {
                        "userId": payout["user_id"],
                        "name": payout["name"],
                        "amountCents": payout["amount_cents"],
                    }
                    for payout in db.execute(
                        """
                        SELECT p.user_id, u.name, p.amount_cents
                        FROM prize_payouts p JOIN users u ON u.id = p.user_id
                        WHERE p.round_id = ?
                        ORDER BY u.name COLLATE NOCASE, u.id
                        """,
                        (old_round["id"],),
                    )
                ],
                "matches": [
                    {
                        "id": match["id"],
                        "startsAt": match["starts_at"],
                        "home": match["home_team"],
                        "away": match["away_team"],
                        "tournament": match["tournament_name"],
                        "homeResult": match["home_result"],
                        "awayResult": match["away_result"],
                        "isFinal": bool(match["is_final"]),
                        "cancelled": bool(match["cancelled"]),
                        "pick": next(
                            (
                                item["pick"]
                                for item in old_picks_by_match.get(match["id"], [])
                                if item["userId"] == user_id
                            ),
                            None,
                        ),
                        "pickPoints": next(
                            (
                                item["points"]
                                for item in old_picks_by_match.get(match["id"], [])
                                if item["userId"] == user_id
                            ),
                            None,
                        ),
                        "pickBoosted": next(
                            (
                                item["boosted"]
                                for item in old_picks_by_match.get(match["id"], [])
                                if item["userId"] == user_id
                            ),
                            False,
                        ),
                        "pickBreakdown": next(
                            (
                                item["breakdown"]
                                for item in old_picks_by_match.get(match["id"], [])
                                if item["userId"] == user_id
                            ),
                            [],
                        ),
                        "otherPicks": [
                            item
                            for item in old_picks_by_match.get(match["id"], [])
                            if item["userId"] != user_id
                        ],
                    }
                    for match in old_matches
                ],
            }
        )


    return {
        "history": history,
        "historySeasons": seasons,
        "summary": {
            "rounds": len(history),
            "wins": sum(item["rank"] == 1 for item in history),
            "points": sum(item["points"] for item in history),
            "rank": min((item["rank"] for item in history if item["rank"] is not None), default=None),
            "totalPayoutCents": db.execute(
                "SELECT CAST(COALESCE(SUM(amount_cents), 0) AS BIGINT) FROM prize_payouts"
            ).fetchone()[0] if season in (None, "all") else sum(item["paidOutCents"] for item in history),
        }
    }


def build_round_notifications(active_round, round_matches, payment_deadline, user_eligible,
                              scoring_version, boost_match_id, now):
    notifications = []
    reminder_cutoff = now + timedelta(hours=24)
    if active_round and active_round["status"] == "active":
        valid_matches = [
            match for match in round_matches if not match["cancelled"]
        ]
        open_matches = [
            match for match in valid_matches if not match["started"]
        ]
        missing_open_picks = [
            match for match in open_matches if not match["pick"]
        ]
        missing_started_picks = [
            match
            for match in valid_matches
            if match["started"] and not match["pick"]
        ]
        picks_locked = bool(
            payment_deadline is not None
            and match_has_started(payment_deadline, now)
            and not user_eligible
        )
        if missing_open_picks:
            count = len(missing_open_picks)
            notifications.append(
                {
                    "type": "round_action",
                    "id": "pending-picks",
                    "title": "Palpites pendentes",
                    "message": (
                        (
                            f"Você está sem palpite em {count} "
                            f"{'partida que ainda não começou' if count == 1 else 'partidas que ainda não começaram'}, "
                            "mas o prazo para participar já encerrou."
                        )
                        if picks_locked
                        else (
                            f"Faltam palpites em {count} "
                            f"{'partida aberta' if count == 1 else 'partidas abertas'}. "
                            "Envie antes do início de cada jogo."
                        )
                    ),
                }
            )
        if missing_started_picks:
            count = len(missing_started_picks)
            notifications.append(
                {
                    "type": "round_action",
                    "id": "missed-picks",
                    "title": "Partidas sem palpite",
                    "message": (
                        f"Você ficou sem palpitar em {count} "
                        f"{'partida que já começou' if count == 1 else 'partidas que já começaram'}; "
                        "elas não pontuam para você."
                    ),
                }
            )
        if scoring_version >= 2 and not boost_match_id:
            can_choose_boost = (
                payment_deadline is None
                or not match_has_started(payment_deadline, now)
                or user_eligible
            )
            if can_choose_boost and open_matches:
                notifications.append(
                    {
                        "type": "round_action",
                        "id": "pending-boost",
                        "title": "Bônus 2× pendente",
                        "message": (
                            "Você ainda não escolheu uma partida para o bônus 2×. "
                            "A escolha fica bloqueada quando o jogo escolhido começar."
                        ),
                    }
                )
            elif valid_matches:
                notifications.append(
                    {
                        "type": "round_action",
                        "id": "missed-boost",
                        "title": "Bônus 2× não escolhido",
                        "message": (
                            "O bônus 2× não foi escolhido antes do encerramento do prazo "
                            "e não pode mais ser ativado."
                            if not can_choose_boost
                            else "O bônus 2× não foi escolhido e não pode mais ser ativado nesta rodada."
                        ),
                    }
                )
    for match in round_matches:
        if (
            not active_round
            or active_round["status"] != "active"
            or (
                payment_deadline is not None
                and match_has_started(payment_deadline)
                and not user_eligible
            )
            or match["started"]
            or match["cancelled"]
            or match["pick"]
        ):
            continue
        kickoff = datetime.fromisoformat(match["startsAt"])
        if kickoff.tzinfo is None:
            kickoff = kickoff.replace(tzinfo=timezone.utc)
        kickoff = kickoff.astimezone(timezone.utc)
        if now <= kickoff <= reminder_cutoff:
            notifications.append(
                {
                    "type": "reminder",
                    "title": "Palpite pendente",
                    "message": (
                        f"{match['home']} × {match['away']} "
                        f"começa às {kickoff.astimezone(BRAZIL_TIMEZONE).strftime('%H:%M')}"
                    ),
                    "matchId": match["id"],
                }
            )
    return notifications[:10]


SUPPORT_TOPICS = ("Cadastro e acesso", "Inscrições e bolões", "Palpites e classificação",
                  "Depósitos e saques", "Problema técnico", "Outros")


# These are expressly display aliases, not a claim that there are 50 employees.
SUPPORT_AGENT_MALE_ALIASES = (
    "André Ribeiro", "Bruno Martins", "Caio Nogueira", "Daniel Costa", "Eduardo Lima",
    "Felipe Rocha", "Gabriel Mendes", "Henrique Almeida", "Igor Duarte", "João Ferreira",
    "Leonardo Batista", "Lucas Moreira", "Marcelo Azevedo", "Mateus Carvalho", "Nicolas Santos",
    "Otávio Barbosa", "Pedro Cardoso", "Rafael Vieira", "Renato Gomes", "Ricardo Teixeira",
    "Samuel Fernandes", "Thiago Pires", "Victor Monteiro", "Vinícius Lopes", "William Oliveira",
)
SUPPORT_AGENT_FEMALE_ALIASES = (
    "Aline Ramos", "Amanda Freitas", "Ana Martins", "Beatriz Nunes", "Bruna Campos",
    "Camila Ribeiro", "Carolina Melo", "Clara Azevedo", "Daniela Souza", "Eduarda Reis",
    "Fernanda Costa", "Gabriela Moraes", "Helena Dias", "Isabela Duarte", "Juliana Prado",
    "Larissa Rocha", "Letícia Gomes", "Luana Torres", "Mariana Lopes", "Natália Mendes",
    "Patrícia Almeida", "Renata Vieira", "Sabrina Lima", "Sofia Carvalho", "Vanessa Pinto",
)
SUPPORT_AGENT_ALIASES = SUPPORT_AGENT_MALE_ALIASES + SUPPORT_AGENT_FEMALE_ALIASES


def support_clock() -> datetime:
    return datetime.now(timezone.utc)


def support_availability(now: datetime | None = None) -> dict[str, object]:
    """Daily human-response schedule, based on the server's Brazilian time."""
    now = now or support_clock()
    local = now.astimezone(BRAZIL_TIMEZONE)
    opens = local.replace(hour=6, minute=0, second=0, microsecond=0)
    closes = local.replace(hour=18, minute=0, second=0, microsecond=0)
    is_open = opens <= local < closes
    next_open = None if is_open else (opens if local < opens else opens + timedelta(days=1))
    return {
        "open": is_open,
        "serverNow": now.isoformat(),
        "nextOpeningAt": next_open.isoformat() if next_open else None,
        "closesAt": closes.isoformat() if is_open else None,
    }


def support_default_alias(user_id: int) -> str:
    # A stable default per conversation; the real administrator may choose
    # another clearly identified pseudonym before sending.
    return SUPPORT_AGENT_ALIASES[(int(user_id) - 1) % len(SUPPORT_AGENT_ALIASES)]


def support_unread_snapshot(db: Any, user: Any) -> dict[str, int]:
    if user["role"] == "admin":
        row = db.execute("SELECT COUNT(*),COALESCE(MAX(id),0) FROM support_messages WHERE sender_role='player' AND read_at IS NULL").fetchone()
    else:
        row = db.execute("SELECT COUNT(*),COALESCE(MAX(id),0) FROM support_messages WHERE user_id=? AND sender_role='admin' AND read_at IS NULL",
                         (user["id"],)).fetchone()
    return {"count": int(row[0]), "latestId": int(row[1])}


def support_unread_count(db: Any, user: Any) -> int:
    return support_unread_snapshot(db, user)["count"]


def support_state_notifications(db: Any, user: Any) -> dict[str, object]:
    snapshot = support_unread_snapshot(db, user)
    return {"supportUnreadCount": snapshot["count"], "supportLatestUnreadId": snapshot["latestId"]}


# Optional Web Push. No extra polling, no delivery in a financial/pick transaction.
PUSH_EVENTS = {
    "admin_support": "Nova mensagem no suporte. Consulte o FUTSCORES.",
    "admin_deposit": "Novo pedido de depósito. Consulte a administração.",
    "admin_withdrawal": "Novo pedido de saque. Consulte a administração.",
    "admin_weekly": "Nova inscrição semanal aguardando confirmação.",
    "admin_season": "Nova inscrição de temporada aguardando confirmação.",
    "player_support": "O suporte respondeu. Consulte sua conversa no FUTSCORES.",
    "player_wallet": "Há uma atualização na sua carteira. Consulte o FUTSCORES.",
    "player_entry": "Sua inscrição foi atualizada. Consulte o FUTSCORES.",
    "test": "Notificações do FUTSCORES funcionando neste dispositivo.",
}
PUSH_DEVICE_LIMIT = 5

def push_b64(value: object, length: int) -> bytes:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", value) or len(value) > 120:
        raise ValueError("Chave inválida.")
    raw = base64.urlsafe_b64decode(value.rstrip("=") + "=" * (-len(value.rstrip("=")) % 4))
    if len(raw) != length or base64.urlsafe_b64encode(raw).decode().rstrip("=") != value.rstrip("="):
        raise ValueError("Chave inválida.")
    return raw

def push_config() -> dict[str, str] | None:
    public = os.environ.get("FUTSCORES_VAPID_PUBLIC_KEY", "").strip()
    private = os.environ.get("FUTSCORES_VAPID_PRIVATE_KEY", "").strip()
    subject = os.environ.get("FUTSCORES_VAPID_SUBJECT", "mailto:bolaofutscores@gmail.com").strip()
    if not public or not private or not re.fullmatch(r"mailto:[^\s@]+@[^\s@]+\.[^\s@]+", subject):
        return None
    try:
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        from pywebpush import webpush  # Check that the optional transport is installed.
        key = ec.derive_private_key(int.from_bytes(push_b64(private,32),"big"), ec.SECP256R1())
        if key.public_key().public_bytes(Encoding.X962,PublicFormat.UncompressedPoint) != push_b64(public,65):
            return None
    except Exception:
        return None
    return {"public":public.rstrip("="), "private":private.rstrip("="), "subject":subject}

def valid_push_endpoint(value: object) -> bool:
    if not isinstance(value,str) or not 12 <= len(value) <= 2048 or any(ord(c)<33 or ord(c)>126 for c in value) or "\\" in value:
        return False
    try:
        p = urlsplit(value)
        host = p.hostname or ""
        trusted = host in {"fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com"} or host.endswith((".push.services.mozilla.com", ".push.apple.com", ".notify.windows.com"))
        return bool(p.scheme == "https" and trusted and p.netloc.lower() == host and p.path.startswith("/") and (p.path != "/" or bool(p.query)) and not p.fragment and not p.username and not p.password)
    except ValueError:
        return False

def parse_push_subscription(body: dict[str, object]) -> tuple[str,str,str]:
    endpoint = body.get("endpoint")
    keys = body.get("keys")
    if not valid_push_endpoint(endpoint) or not isinstance(keys,dict):
        raise ValueError("Inscrição de notificações inválida ou navegador incompatível.")
    public = push_b64(keys.get("p256dh"),65)
    auth = push_b64(keys.get("auth"),16)
    from cryptography.hazmat.primitives.asymmetric import ec
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(),public)
    return endpoint, base64.urlsafe_b64encode(public).decode().rstrip("="), base64.urlsafe_b64encode(auth).decode().rstrip("=")

def push_delivery(row: Any, config: dict[str,str], event: str, delivery_id: str | None = None) -> int:
    """Return only provider status; never log endpoint, private key, or contents."""
    if not valid_push_endpoint(row["endpoint"]):
        return 410
    # One opaque ID per logical notification, stable across transient retries.
    # No user, payment or session IDs are exposed in the payload or logs.
    delivery_id = delivery_id or secrets.token_urlsafe(12)
    try:
        from pywebpush import webpush
        import requests
        class NoRedirectSession(requests.Session):
            def post(self, url, **kwargs):
                kwargs["allow_redirects"] = False
                return super().post(url, **kwargs)
        with NoRedirectSession() as session:
            response = webpush(
                subscription_info={"endpoint":row["endpoint"],"keys":{"p256dh":row["p256dh"],"auth":row["auth"]}},
                data=json.dumps({"event":event,"deliveryId":delivery_id}, separators=(",",":")),
                vapid_private_key=config["private"], vapid_claims={"sub":config["subject"]},
                # Distinct Topics for distinct events; retries replace a queued copy.
                headers={"Urgency":"high","Topic":delivery_id},
                ttl=900, timeout=3.5, requests_session=session,
            )
        return int(response.status_code)
    except Exception as exc:
        response = getattr(exc,"response",None)
        return int(response.status_code) if response is not None else 0

def send_push(event: str, user_id: int | None = None, session_token: str | None = None) -> bool:
    """Best-effort after commit. Retry a transient failure once; never undo the action."""
    if event not in PUSH_EVENTS:
        return False
    delivery_id = secrets.token_urlsafe(12)
    try:
        config = push_config()
        if not config:
            # When Web Push is optional and not configured, existing site operation is unchanged.
            if event.startswith("admin_") or os.environ.get("FUTSCORES_VAPID_PUBLIC_KEY"):
                outcome = "config_invalid" if os.environ.get("FUTSCORES_VAPID_PUBLIC_KEY") else "config_missing"
                print(f"FUTSCORES PUSH event={event} outcome={outcome}", flush=True)
            return False
        query = """SELECT ps.endpoint,ps.p256dh,ps.auth,ps.session_token FROM push_subscriptions ps
            JOIN sessions s ON s.token=ps.session_token JOIN users u ON u.id=s.user_id
            WHERE s.expires_at>? AND u.is_blocked=0 AND ps.vapid_key=?"""
        params = [int(time.time()),config["public"]]
        if session_token is not None and user_id is not None and event == "test":
            query += " AND s.token=? AND u.id=?"
            params.extend((session_token,user_id))
        elif event.startswith("admin_") and user_id is None:
            query += " AND u.role='admin'"
        elif event.startswith("player_") and user_id is not None:
            query += " AND u.role='player' AND u.id=?"
            params.append(user_id)
        else:
            return False
        with connect_db() as db:
            rows = db.execute(query+" ORDER BY ps.updated_at DESC LIMIT 20",tuple(params)).fetchall()
        # This includes successful delivery as well as zero recipients, for troubleshooting
        # production automatic events without recording endpoint URLs or user details.
        print(f"FUTSCORES PUSH event={event} delivery={delivery_id} devices={len(rows)}", flush=True)
        if not rows:
            return False
        def deliver(row):
            statuses = [push_delivery(row,config,event,delivery_id)]
            # Do not retry authorization errors, expired subscriptions, redirects or 429
            # (the provider may require waiting). Successful sends are never repeated.
            if statuses[-1] in (0, 408, 500, 502, 503, 504):
                time.sleep(0.25)
                statuses.append(push_delivery(row,config,event,delivery_id))
            return statuses
        # One admin/device is the common case: use the current serverless HTTP invocation
        # directly instead of creating a thread for the delivery.
        if len(rows) == 1:
            histories = [deliver(rows[0])]
        else:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(20,len(rows))) as pool:
                histories = list(pool.map(deliver,rows))
        outcomes = [history[-1] for history in histories]
        accepted = sum(200 <= status < 300 for status in outcomes)
        print(f"FUTSCORES PUSH event={event} delivery={delivery_id} accepted={accepted}/{len(rows)} "
              f"provider_statuses={json.dumps(histories,separators=(',',':'))}", flush=True)
        expired = [row for row,status in zip(rows,outcomes) if status in (404,410)]
        if expired:
            try:
                with connect_db() as db:
                    for row in expired:
                        db.execute("DELETE FROM push_subscriptions WHERE endpoint=? AND session_token=? AND auth=?",
                                   (row["endpoint"],row["session_token"],row["auth"]))
            except Exception as exc:
                print(f"FUTSCORES PUSH event={event} cleanup_error={type(exc).__name__}", flush=True)
        return accepted > 0
    except Exception as exc:
        # Never print raw exception messages (they may contain subscription credentials).
        print(f"FUTSCORES PUSH event={event} delivery={delivery_id} outcome=error type={type(exc).__name__}", flush=True)
        return False


def admin_notification_summary(db: Any) -> dict[str, object]:
    """Small, global pending-work snapshot, with no financial or chat content."""
    now = datetime.now(timezone.utc)
    deposits = [str(r[0]) for r in db.execute("SELECT id FROM wallet_deposits WHERE status='pending' ORDER BY id")]
    withdrawals = [str(r[0]) for r in db.execute("SELECT id FROM wallet_withdrawals WHERE status IN ('pending','processing') ORDER BY id")]
    support = [str(r[0]) for r in db.execute("SELECT id FROM support_messages WHERE sender_role='player' AND read_at IS NULL ORDER BY id")]
    # Weekly players submit picks before payment approval; one request per player/round.
    # Keep deadline filtering in SQL, so Neon sends only pending IDs, never kickoff rows.
    now_iso = now.isoformat()
    weekly_rows = db.execute("""SELECT DISTINCT r.id AS pool_id, p.user_id
        FROM rounds r JOIN matches m ON m.round_id=r.id JOIN picks p ON p.match_id=m.id
        JOIN users u ON u.id=p.user_id
        LEFT JOIN payments pay ON pay.round_id=r.id AND pay.user_id=p.user_id
        WHERE r.status='active' AND r.competition_id IS NULL AND u.role='player' AND u.is_blocked=0
        AND COALESCE(pay.paid,0)=0 AND NOT EXISTS (
            SELECT 1 FROM matches cutoff WHERE cutoff.round_id=r.id AND cutoff.cancelled=FALSE
            AND julianday(cutoff.starts_at)<=julianday(?)
        ) ORDER BY r.id,p.user_id""",(now_iso,)).fetchall()
    season_rows = db.execute("""SELECT c.id AS pool_id,cp.user_id
        FROM competition_participants cp JOIN competitions c ON c.id=cp.competition_id
        JOIN users u ON u.id=cp.user_id
        WHERE c.status='active' AND cp.paid=0 AND u.role='player' AND u.is_blocked=0
        AND NOT EXISTS (
            SELECT 1 FROM rounds r JOIN matches cutoff ON cutoff.round_id=r.id
            WHERE r.competition_id=c.id AND cutoff.cancelled=FALSE
            AND julianday(cutoff.starts_at)<=julianday(?)
        ) ORDER BY c.id,cp.user_id""",(now_iso,)).fetchall()
    weekly = [f'{r["pool_id"]}:{r["user_id"]}' for r in weekly_rows]
    seasons = [f'{r["pool_id"]}:{r["user_id"]}' for r in season_rows]
    return {"deposits":deposits,"withdrawals":withdrawals,"weekly":weekly,"seasons":seasons,"support":support}


def support_conversation_state(db: Any, target: int) -> dict[str, object]:
    row = db.execute("SELECT closed_at,revision FROM support_conversations WHERE user_id=?", (target,)).fetchone()
    return {"status":"closed" if row and row["closed_at"] else "open",
            "closedAt":row["closed_at"] if row else None, "revision":int(row["revision"]) if row else 0}


def lock_support_conversation(db: Any, target: int) -> None:
    # Serialize new messages and closure/reopening on the same row, in both engines.
    db.execute("INSERT INTO support_conversations(user_id) VALUES (?) ON CONFLICT(user_id) DO NOTHING", (target,))
    db.execute("UPDATE support_conversations SET revision=revision WHERE user_id=?", (target,))


def support_message_payload(row: Any) -> dict[str, object]:
    return {"id": row["id"], "senderRole": row["sender_role"], "topic": row["topic"],
            "message": row["message"], "createdAt": row["created_at"], "readAt": row["read_at"],
            "agentAlias": row["agent_alias"] if row["sender_role"] == "admin" else None,
            "nextServiceAt": row["next_service_at"] if row["sender_role"] == "player" else None}


def make_state(
    user_id: int,
    requested_round_id: int | None = None,
    *, include_history: bool = True, brief: bool = False,
) -> dict[str, object]:
    with connect_db() as db:
        user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        teams = [
            {"id": row["id"], "name": row["name"], "crestUrl": row["crest_url"]}
            for row in db.execute("SELECT * FROM teams ORDER BY name COLLATE NOCASE")
        ]
        available_round_rows = available_user_rounds(db, user_id)
        # Uma consulta agregada fornece o ano de todos os semanais, inclusive
        # os que não têm mais partidas abertas ou não aparecem em availableRounds.
        weekly_first_kickoffs = {
            row["round_id"]: row["first_kickoff"]
            for row in db.execute(
                """SELECT m.round_id, MIN(julianday(m.starts_at)) AS first_kickoff
                   FROM matches m JOIN rounds r ON r.id = m.round_id
                   WHERE r.competition_id IS NULL GROUP BY m.round_id"""
            )
        }

        def state_round_season(row: Any, competition_season: object = None) -> int | None:
            if row["competition_id"] is not None:
                return catalog_text_year(competition_season)
            return weekly_catalog_season(
                row["date_range"], row["name"], weekly_first_kickoffs.get(row["id"])
            )

        preferred_rounds = preferred_competition_round_ids(
            db, {row["competition_id"] for row in available_round_rows if row["competition_id"] is not None}
        )
        user_wallet_balance_cents = wallet_balance_cents(db, user_id)
        available_competitions = []
        if user["role"] == "player":
            for item in db.execute(
                f"SELECT {COMPETITION_FIELDS}, {pool_logo_projection('competition')} FROM competitions WHERE status = 'active' ORDER BY id DESC"
            ):
                participant = db.execute(
                    """
                    SELECT paid, paid_at FROM competition_participants
                    WHERE competition_id = ? AND user_id = ?
                    """,
                    (item["id"], user_id),
                ).fetchone()
                entry_open = competition_entry_open(db, item["id"])
                available_competitions.append(
                    {
                        "id": item["id"],
                        "name": item["name"],
                        "season": item["season"],
                        "entryFeeCents": item["entry_fee_cents"],
                        "logoDataUrl": item["logo_data_url"],
                        "walletBalanceCents": user_wallet_balance_cents,
                        "payoutPercentages": competition_payout_percentages(item),
                        "status": (
                            "paid"
                            if participant
                            and payment_is_eligible(
                                bool(participant["paid"]),
                                participant["paid_at"],
                                competition_entry_deadline(db, item["id"]),
                            )
                            else "requested"
                            if participant
                            else "open"
                        ),
                        "entryOpen": entry_open,
                    }
                )
        if brief:
            now = datetime.now(timezone.utc)
            own_picks = {
                row["match_id"]: [row["home_score"], row["away_score"]]
                for row in db.execute("""
                    SELECT p.match_id,p.home_score,p.away_score FROM picks p
                    JOIN matches m ON m.id=p.match_id JOIN rounds r ON r.id=m.round_id
                    WHERE p.user_id=? AND r.status='active'
                """, (user_id,))
            }
            selected = preferred_active_round(db, requested_round_id, available_round_rows)
            brief_notifications = []
            if selected and selected["status"] == "active":
                rid, cid = selected["id"], selected["competition_id"]
                deadline = competition_entry_deadline(db, cid) if cid is not None else round_payment_deadline(db, rid)
                payment = db.execute(
                    "SELECT paid,paid_at FROM competition_participants WHERE competition_id=? AND user_id=?"
                    if cid is not None else "SELECT paid,paid_at FROM payments WHERE round_id=? AND user_id=?",
                    (cid if cid is not None else rid, user_id)
                ).fetchone()
                eligible = bool(payment and payment_is_eligible(bool(payment["paid"]), payment["paid_at"], deadline))
                _, boosts = round_boost_assignments(db, rid, selected["scoring_version"])
                brief_matches = [{
                    "id": m["id"], "startsAt": m["starts_at"], "home": m["home_team"],
                    "away": m["away_team"], "cancelled": bool(m["cancelled"]),
                    "started": match_has_started(m["starts_at"], now), "pick": own_picks.get(m["id"]),
                } for m in db.execute(
                    "SELECT id,starts_at,home_team,away_team,cancelled FROM matches WHERE round_id=? ORDER BY starts_at,id", (rid,)
                )]
                brief_notifications = build_round_notifications(
                    selected, brief_matches, deadline, eligible, selected["scoring_version"], boosts.get(user_id), now
                )
            return {
                "optimized": True, "brief": True,
                **support_state_notifications(db, user),
                "notifications": brief_notifications,
                "user": {**public_user(user), "phone": user["phone"], "pixKey": user["pix_key"]},
                "teams": teams, "currentSeason": current_catalog_season(),
                "availableRounds": [{
                    "id": row["id"], "name": row["name"], "dateRange": row["date_range"],
                    "status": row["status"], "competitionId": row["competition_id"],
                    "competitionName": row["competition_name"], "competitionSeason": row["competition_season"],
                    "seasonYear": state_round_season(row, row["competition_season"]),
                    "competitionRoundNumber": row["competition_round_number"],
                    "preferredInCompetition": preferred_rounds.get(row["competition_id"]) == row["id"],
                } for row in available_round_rows],
                "availableCompetitions": available_competitions,
                "walletBalanceCents": user_wallet_balance_cents,
                "walletReservedCents": wallet_reserved_cents(db, user_id),
                "walletActivity": wallet_activity(db, user_id),
                "noticeSummary": make_player_notice_summary(db, user_id, available_round_rows, own_picks, now)
                    if user["role"] == "player" else {"rounds": [], "pendingDepositCount": 0},
            }
        active_round = preferred_active_round(
            db, requested_round_id, available_round_rows
        )
        finished_round_summary = (
            make_finished_round_summary(db, active_round, user_id)
            if active_round and active_round["status"] == "finished"
            else None
        )
        competition = (
            db.execute(
                f"SELECT {COMPETITION_FIELDS}, " + ("logo_data_url" if include_history else pool_logo_projection("competition")) + " FROM competitions WHERE id = ?",
                (active_round["competition_id"],),
            ).fetchone()
            if active_round and active_round["competition_id"] is not None
            else None
        )
        payment_deadline = (
            competition_entry_deadline(db, active_round["competition_id"])
            if active_round and active_round["competition_id"] is not None
            else round_payment_deadline(db, active_round["id"])
            if active_round
            else None
        )
        user_payment = (
            db.execute(
                (
                    "SELECT paid, paid_at FROM competition_participants "
                    "WHERE competition_id = ? AND user_id = ?"
                    if active_round and active_round["competition_id"] is not None
                    else "SELECT paid, paid_at FROM payments WHERE round_id = ? AND user_id = ?"
                ),
                (
                    active_round["competition_id"]
                    if active_round and active_round["competition_id"] is not None
                    else active_round["id"],
                    user_id,
                ),
            ).fetchone()
            if active_round
            else None
        )
        user_eligible = bool(
            user_payment
            and payment_is_eligible(
                bool(user_payment["paid"]),
                user_payment["paid_at"],
                payment_deadline,
            )
        )
        scoring_version = (
            active_round["scoring_version"]
            if active_round
            else CURRENT_SCORING_VERSION
        )
        eligible_boost_user_ids = (
            eligible_round_user_ids(db, active_round["id"], payment_deadline)
            if active_round
            else set()
        )
        score_details = (
            calculate_round_score_details(
                db, active_round["id"], scoring_version, payment_deadline
            )
            if active_round
            else {}
        )
        final_match_id, boost_assignments = (
            round_boost_assignments(
                db, active_round["id"], scoring_version
            )
            if active_round
            else (None, {})
        )
        boost_match_id = boost_assignments.get(user_id)
        boost_match = (
            db.execute(
                "SELECT starts_at FROM matches WHERE id = ? AND round_id = ?",
                (boost_match_id, active_round["id"]),
            ).fetchone()
            if active_round and boost_match_id is not None
            else None
        )
        boost_locked = bool(
            boost_match and match_has_started(boost_match["starts_at"])
        )
        paid_count = (
            len(eligible_competition_user_ids(db, active_round["competition_id"]))
            if active_round and active_round["competition_id"] is not None
            else
            db.execute(
                """
                SELECT COUNT(*)
                FROM payments p JOIN users u ON u.id = p.user_id
                WHERE p.round_id = ? AND p.paid = 1 AND u.role = 'player'
                  AND (
                    p.paid_at IS NULL OR CAST(? AS TEXT) IS NULL
                    OR julianday(p.paid_at) < julianday(?)
                  )
                """,
                (active_round["id"], payment_deadline, payment_deadline),
            ).fetchone()[0]
            if active_round
            else 0
        )
        matches = (
            db.execute(
                """
                SELECT m.*, t.name AS tournament_name
                FROM matches m LEFT JOIN tournaments t ON t.id = m.tournament_id
                WHERE m.round_id = ? ORDER BY m.starts_at, m.id
                """,
                (active_round["id"],),
            ).fetchall()
            if active_round
            else []
        )
        picks = db.execute(
            """
            SELECT p.match_id, p.home_score, p.away_score FROM picks p
            JOIN matches m ON m.id=p.match_id JOIN rounds r ON r.id=m.round_id
            WHERE p.user_id = ? AND (r.status='active' OR r.id=?)
            """,
            (user_id, active_round["id"] if active_round else None),
        ).fetchall()
        picks_by_match = {
            row["match_id"]: [row["home_score"], row["away_score"]]
            for row in picks
        }

        standings = (
            make_round_standings_with_movement(
                db, active_round["id"], score_details
            )
            if active_round
            else []
        )
        competition_money = (
            competition_financials(db, competition) if competition else None
        )
        gross_prize_pool_cents = (
            competition_money["grossCents"]
            if competition_money
            else active_round["prize_cents"] * paid_count
            if active_round
            else 0
        )
        admin_fee_percent = (
            LONG_COMPETITION_FEE_PERCENT
            if competition
            else active_round["admin_fee_percent"]
            if active_round
            else 0
        )
        admin_fee_cents = (
            competition_money["adminFeeCents"]
            if competition_money
            else gross_prize_pool_cents * admin_fee_percent // 100
        )
        net_prize_pool_cents = (
            competition_money["prizePoolCents"]
            if competition_money
            else gross_prize_pool_cents - admin_fee_cents
        )
        try:
            weekly_percentages = (
                validate_payout_percentages(
                    json.loads(active_round["payout_percentages"])
                )
                if active_round and not competition
                else None
            )
        except (json.JSONDecodeError, TypeError):
            weekly_percentages = None
        weekly_percentages = weekly_percentages or stored_payout_percentages(
            db, "weekly_payout_percentages"
        )
        if competition:
            competition_round_points: dict[int, int] = {}
            competition_standings = make_competition_standings(
                db,
                competition,
                user_id=user_id,
                user_round_points=competition_round_points,
            )
            competition_rounds = db.execute(
                """
                SELECT id, name, date_range, status, competition_round_number
                FROM rounds WHERE competition_id = ?
                ORDER BY competition_round_number, id
                """,
                (competition["id"],),
            ).fetchall()
        else:
            competition_standings = []
            competition_rounds = []
            competition_round_points = {}
            allocate_position_payouts(
                standings, net_prize_pool_cents, weekly_percentages,
                redistribute_vacant=bool(active_round and active_round["status"] == "active"),
            )
            if active_round:
                apply_settled_weekly_payouts(db, active_round["id"], standings)

        history_data = build_history_state(db, user_id) if include_history else {
            "history": [], "summary": {"rounds": 0, "wins": 0, "points": 0, "rank": None, "totalPayoutCents": 0}
        }
        now = datetime.now(timezone.utc)
        round_matches = []
        for match in matches:
            cancelled = bool(match["cancelled"])
            started = match_has_started(match["starts_at"], now)
            result_available = not cancelled and match["home_result"] is not None and (
                started or active_round["status"] == "finished"
            )
            pick = picks_by_match.get(match["id"])
            other_picks = []
            if started:
                other_picks_query = (
                    """
                    SELECT p.user_id, u.name, p.home_score, p.away_score
                    FROM picks p JOIN users u ON u.id = p.user_id
                    JOIN competition_participants cp
                      ON cp.user_id = p.user_id
                     AND cp.competition_id = ?
                     AND cp.paid = 1
                    WHERE p.match_id = ? AND p.user_id != ?
                      AND u.role = 'player' AND u.is_blocked = 0
                      AND (
                        cp.paid_at IS NULL OR CAST(? AS TEXT) IS NULL
                        OR julianday(cp.paid_at) < julianday(?)
                      )
                    ORDER BY u.name COLLATE NOCASE
                    """
                    if competition
                    else
                    """
                    SELECT p.user_id, u.name, p.home_score, p.away_score
                    FROM picks p JOIN users u ON u.id = p.user_id
                    JOIN payments pay ON pay.user_id = p.user_id
                                      AND pay.round_id = ? AND pay.paid = 1
                    WHERE p.match_id = ? AND p.user_id != ?
                      AND u.role = 'player' AND u.is_blocked = 0
                      AND (
                        pay.paid_at IS NULL OR CAST(? AS TEXT) IS NULL
                        OR julianday(pay.paid_at) < julianday(?)
                      )
                    ORDER BY u.name COLLATE NOCASE
                    """
                )
                other_picks_params = (
                    (
                        competition["id"],
                        match["id"],
                        user_id,
                        payment_deadline,
                        payment_deadline,
                    )
                    if competition
                    else (
                        active_round["id"],
                        match["id"],
                        user_id,
                        payment_deadline,
                        payment_deadline,
                    )
                )
                other_picks = [
                    {
                        "userId": row["user_id"],
                        "name": row["name"],
                        "pick": [row["home_score"], row["away_score"]],
                        "points": (
                            score_details.get(match["id"], {})
                            .get(row["user_id"], {})
                            .get("points")
                            if result_available
                            else None
                        ),
                        "boosted": (
                            boost_assignments.get(row["user_id"]) == match["id"]
                        ),
                        "breakdown": (
                            score_details.get(match["id"], {})
                            .get(row["user_id"], {})
                            .get("breakdown", [])
                            if result_available
                            else []
                        ),
                    }
                    for row in db.execute(other_picks_query, other_picks_params)
                ]
            round_matches.append(
                {
                    "id": match["id"],
                    "startsAt": match["starts_at"],
                    "home": match["home_team"],
                    "away": match["away_team"],
                    "tournament": match["tournament_name"],
                    "sofascoreId": match["sofascore_id"],
                    "isFinal": bool(match["is_final"]),
                    "cancelled": cancelled,
                    "started": started,
                    "live": not cancelled and match_is_live(
                        match["starts_at"],
                        now,
                        match["home_result"],
                        match["away_result"],
                    ),
                    "homeResult": match["home_result"] if result_available else None,
                    "awayResult": match["away_result"] if result_available else None,
                    "pick": pick,
                    "pickPoints": (
                        score_details.get(match["id"], {})
                        .get(user_id, {})
                        .get("points")
                        if pick and result_available
                        else None
                    ),
                    "pickBreakdown": (
                        score_details.get(match["id"], {})
                        .get(user_id, {})
                        .get("breakdown", [])
                        if pick and result_available
                        else []
                    ),
                    "pickBoosted": (
                        boost_assignments.get(user_id) == match["id"]
                    ),
                    "boostedUserIds": (
                        sorted(
                            boosted_user_id
                            for boosted_user_id in eligible_boost_user_ids
                            if boost_assignments.get(boosted_user_id) == match["id"]
                        )
                        if started
                        else []
                    ),
                    "otherPicks": other_picks,
                }
            )
        round_participants = []
        if active_round:
            participant_query = (
                """
                SELECT u.id, u.name, u.team, cp.paid, cp.paid_at,
                       EXISTS(
                           SELECT 1 FROM picks pk
                           JOIN matches mt ON mt.id = pk.match_id
                           WHERE pk.user_id = u.id AND mt.round_id = ?
                       ) AS has_picks
                FROM users u
                JOIN competition_participants cp ON cp.user_id = u.id
                WHERE cp.competition_id = ? AND u.role = 'player'
                  AND u.is_blocked = 0
                ORDER BY u.name COLLATE NOCASE, u.id
                """
                if competition
                else
                """
                SELECT u.id, u.name, u.team, COALESCE(p.paid, 0) AS paid,
                       p.paid_at,
                       EXISTS(
                           SELECT 1 FROM picks pk
                           JOIN matches mt ON mt.id = pk.match_id
                           WHERE pk.user_id = u.id AND mt.round_id = ?
                       ) AS has_picks
                FROM users u
                LEFT JOIN payments p ON p.user_id = u.id AND p.round_id = ?
                WHERE u.role = 'player' AND u.is_blocked = 0
                ORDER BY u.name COLLATE NOCASE, u.id
                """
            )
            participant_params = (
                (active_round["id"], competition["id"])
                if competition
                else (active_round["id"], active_round["id"])
            )
            round_participants = [
                {
                    "id": member["id"],
                    "name": member["name"],
                    "team": member["team"],
                    "paid": True,
                    "hasPicks": bool(member["has_picks"]),
                }
                for member in db.execute(participant_query, participant_params)
                if payment_is_eligible(
                    bool(member["paid"]), member["paid_at"], payment_deadline
                )
            ]

        notifications = build_round_notifications(
            active_round, round_matches, payment_deadline, user_eligible,
            scoring_version, boost_match_id, now
        )
        return {
            "user": {
                **public_user(user),
                "phone": user["phone"],
                "pixKey": user["pix_key"],
            },
            "teams": teams,
            "currentSeason": current_catalog_season(),
            "availableRounds": [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "dateRange": row["date_range"],
                    "status": row["status"],
                    "competitionId": row["competition_id"],
                    "competitionName": row["competition_name"],
                    "competitionSeason": row["competition_season"],
                    "seasonYear": state_round_season(row, row["competition_season"]),
                    "competitionRoundNumber": row["competition_round_number"],
                    "points": competition_round_points.get(row["id"]),
                    "preferredInCompetition": preferred_rounds.get(row["competition_id"]) == row["id"],
                }
                for row in available_round_rows
            ],
            "availableCompetitions": available_competitions,
            **support_state_notifications(db, user),
            "walletBalanceCents": user_wallet_balance_cents,
            "walletReservedCents": wallet_reserved_cents(db, user_id),
            "walletActivity": wallet_activity(db, user_id),
            "noticeSummary": make_player_notice_summary(
                db, user_id, available_round_rows, picks_by_match, now
            ) if user["role"] == "player" else {"rounds": [], "pendingDepositCount": 0},
            "notifications": notifications[:10],
            "finishedRound": finished_round_summary,
            "round": {
                "id": active_round["id"] if active_round else None,
                "name": active_round["name"] if active_round else "Sem rodada",
                "dateRange": active_round["date_range"] if active_round else "",
                "status": active_round["status"] if active_round else "finished",
                "matchCount": len(matches),
                "prizeCents": (
                    competition["entry_fee_cents"]
                    if competition
                    else active_round["prize_cents"]
                    if active_round
                    else 0
                ),
                "competitionId": (
                    active_round["competition_id"] if active_round else None
                ),
                "competitionRoundNumber": (
                    active_round["competition_round_number"]
                    if active_round
                    else None
                ),
                "competitionName": competition["name"] if competition else None,
                "logoDataUrl": (
                    f"/api/pool-logo/competition/{competition['id']}"
                    if competition and competition["logo_data_url"]
                    else active_round["logo_data_url"] if active_round and not competition else None
                ),
                "competitionSeason": competition["season"] if competition else None,
                "seasonYear": state_round_season(active_round, competition["season"] if competition else None) if active_round else None,
                "competitionRoundCount": (
                    competition["round_count"] if competition else None
                ),
                "competitionStatus": competition["status"] if competition else None,
                "scoringVersion": scoring_version,
                "finalMatchId": final_match_id,
                "boostMatchId": boost_match_id,
                "boostLocked": boost_locked,
                "paymentPaid": user_eligible,
                "eligible": user_eligible,
                "paymentDeadline": payment_deadline,
                "picksLocked": bool(
                    active_round
                    and active_round["status"] == "active"
                    and payment_deadline is not None
                    and match_has_started(payment_deadline)
                    and not user_eligible
                ),
                "paymentOpen": bool(
                    active_round
                    and active_round["status"] == "active"
                    and (
                        payment_deadline is None
                        or not match_has_started(payment_deadline)
                    )
                ),
                "userPaidCents": (
                    competition["entry_fee_cents"]
                    if competition and user_eligible
                    else active_round["prize_cents"]
                    if active_round and user_eligible
                    else 0
                ),
                "paidCount": paid_count,
                "prizePoolCents": (
                    net_prize_pool_cents
                    if active_round
                    else 0
                ),
                "grossCollectedCents": gross_prize_pool_cents,
                "adminFeeCents": admin_fee_cents,
                "adminFeePercent": admin_fee_percent,
                "payoutPercentages": (
                    competition_payout_percentages(competition)
                    if competition
                    else weekly_percentages
                ),
                "participants": round_participants,
                "totalCollectedCents": (
                    gross_prize_pool_cents
                ),
                "matches": round_matches,
            },
            "standings": standings,
            "competition": (
                {
                    "id": competition["id"],
                    "name": competition["name"],
                    "season": competition["season"],
                    "logoDataUrl": competition["logo_data_url"],
                    "roundCount": competition["round_count"],
                    "status": competition["status"],
                    "entryFeeCents": competition["entry_fee_cents"],
                    "participantCount": competition_money["participantCount"],
                    "grossCents": competition_money["grossCents"],
                    "adminFeeCents": competition_money["adminFeeCents"],
                    "prizePoolCents": competition_money["prizePoolCents"],
                    "payoutPercentages": competition_payout_percentages(competition),
                    "rounds": [
                        {
                            "id": row["id"],
                            "name": row["name"],
                            "dateRange": row["date_range"],
                            "status": row["status"],
                            "roundNumber": row["competition_round_number"],
                        }
                        for row in competition_rounds
                    ],
                    "standings": competition_standings,
                }
                if competition
                else None
            ),
            **history_data,
            **({"optimized": True} if not include_history else {}),
        }


def make_admin_state(season: str | None = None, section: str | None = None) -> dict[str, object]:
    with connect_db() as db:
        compact = section is not None
        round_details = section in (None, "rounds")
        load_rounds = section in (None, "overview", "rounds", "prizes")
        load_competitions = section in (None, "overview", "rounds", "competitions", "prizes")
        load_wallet = section in (None, "overview", "wallet")
        if compact:
            competition_years, weekly_years, seasons = pool_season_index(db)
            season = season or str(current_catalog_season())
            where, params = scoped_round_where(competition_years, weekly_years, season)
            comp_where, comp_params = in_sql("id", season_ids(competition_years, season))
            round_columns = f"{ROUND_FIELDS}, {pool_logo_projection('weekly')}"
            comp_columns = f"{COMPETITION_FIELDS}, {pool_logo_projection('competition')}"
        else:
            where, params, comp_where, comp_params = "1=1", (), "1=1", ()
            round_columns = comp_columns = "*"
            seasons = []
        rounds = db.execute(f"SELECT {round_columns} FROM rounds WHERE {where} ORDER BY id DESC", params).fetchall() if load_rounds else []
        competition_rows = db.execute(f"SELECT {comp_columns} FROM competitions WHERE {comp_where} ORDER BY id DESC", comp_params).fetchall() if load_competitions else []
        competition_by_id = {row["id"]: row for row in competition_rows}
        # Mesma identificação de temporada usada pelo catálogo público e
        # pelo histórico. Não altera dados nem o estado dos bolões antigos.
        weekly_first_kickoffs = {
            row["round_id"]: row["first_kickoff"]
            for row in db.execute(
                """SELECT m.round_id, MIN(julianday(m.starts_at)) AS first_kickoff
                   FROM matches m JOIN rounds r ON r.id = m.round_id
                   WHERE r.competition_id IS NULL GROUP BY m.round_id"""
            )
        }
        payment_settings = get_pix_payment_settings(db) if section in (None, "wallet") else {}
        tournaments = [
            {"id": row["id"], "name": row["name"]}
            for row in db.execute(
                "SELECT id, name FROM tournaments ORDER BY name COLLATE NOCASE"
            )
        ] if section in (None, "rounds", "registry") else []
        members = db.execute(
            """
            SELECT u.id, u.name, u.email, u.team, u.is_blocked,
                   CAST(COALESCE((SELECT SUM(wt.amount_cents) FROM wallet_transactions wt WHERE wt.user_id = u.id), 0) AS BIGINT) AS wallet_balance_cents
            FROM users u WHERE u.role = 'player'
            ORDER BY u.name COLLATE NOCASE
            """
        ).fetchall()
        rounds_data = []
        admin_id = db.execute(
            "SELECT id FROM users WHERE role = 'admin' ORDER BY id LIMIT 1"
        ).fetchone()
        for round_row in rounds:
            competition = (
                competition_by_id.get(round_row["competition_id"])
                if round_row["competition_id"] is not None
                else None
            )
            deadline = (
                competition_entry_deadline(db, competition["id"])
                if competition
                else round_payment_deadline(db, round_row["id"])
            )
            competition_money = (
                competition_financials(db, competition) if competition else None
            )
            matches = db.execute(
                """
                SELECT m.*, t.name AS tournament_name
                FROM matches m LEFT JOIN tournaments t ON t.id = m.tournament_id
                WHERE m.round_id = ? ORDER BY m.starts_at, m.id
                """,
                (round_row["id"],),
            ).fetchall()
            finished_summary = (
                make_finished_round_summary(
                    db, round_row, admin_id["id"] if admin_id else 0
                )
                if round_row["status"] == "finished"
                else None
            )
            champion_codes = []
            for winner in (
                finished_summary["winners"] if finished_summary and round_details else []
            ):
                contact = db.execute(
                    """
                    SELECT w.code, u.phone, u.pix_key
                    FROM winner_verifications w
                    JOIN users u ON u.id = w.user_id
                    WHERE w.round_id = ? AND w.user_id = ?
                    """,
                    (round_row["id"], winner["id"]),
                ).fetchone()
                champion_codes.append(
                    {
                        "userId": winner["id"],
                        "name": winner["name"],
                        "code": contact["code"],
                        "phone": contact["phone"],
                        "pixKey": contact["pix_key"],
                    }
                )
            if competition:
                paid_user_ids = eligible_competition_user_ids(db, competition["id"])
            else:
                paid_user_ids = {
                    row["user_id"]
                    for row in db.execute(
                        """
                        SELECT user_id, paid_at FROM payments
                        WHERE round_id = ? AND paid = 1
                        """,
                        (round_row["id"],),
                    )
                    if payment_is_eligible(True, row["paid_at"], deadline)
                }
            round_participants = []
            if round_details:
                payments_by_user = {
                    row["user_id"]: row for row in db.execute(
                        "SELECT user_id,paid,paid_at FROM competition_participants WHERE competition_id=?"
                        if competition else "SELECT user_id,paid,paid_at FROM payments WHERE round_id=?",
                        (competition["id"] if competition else round_row["id"],),
                    )
                }
                pick_counts = {
                    row["user_id"]: row["pick_count"] for row in db.execute(
                        """SELECT p.user_id, COUNT(*) AS pick_count FROM picks p
                           JOIN matches m ON m.id=p.match_id WHERE m.round_id=? GROUP BY p.user_id""",
                        (round_row["id"],),
                    )
                }
                for member in members:
                    payment = payments_by_user.get(member["id"])
                    if competition and payment is None:
                        continue
                    eligible = bool(payment and payment_is_eligible(bool(payment["paid"]), payment["paid_at"], deadline))
                    pick_count = pick_counts.get(member["id"], 0)
                    round_participants.append({
                        "id": member["id"], "name": member["name"], "team": member["team"],
                        "paid": eligible, "pickCount": pick_count, "hasPicks": pick_count > 0,
                        "blocked": bool(member["is_blocked"]),
                    })
            match_pick_counts = {
                row["match_id"]: row["pick_count"] for row in db.execute(
                    """SELECT p.match_id, COUNT(*) AS pick_count FROM picks p
                       JOIN matches m ON m.id=p.match_id WHERE m.round_id=? GROUP BY p.match_id""",
                    (round_row["id"],)
                )
            } if round_details else {}
            payouts_by_user = {
                payout["user_id"]: payout
                for payout in db.execute(
                    """
                    SELECT user_id, amount_cents, paid_at
                    FROM prize_payouts WHERE round_id = ?
                    """,
                    (round_row["id"],),
                )
            }
            settlement_row = get_pool_settlement(db, round_id=round_row["id"])
            payout_winners = [
                {
                    "userId": winner["id"],
                    "name": winner["name"],
                    "dueCents": winner["payoutCents"],
                    "paidCents": (
                        payouts_by_user[winner["id"]]["amount_cents"]
                        if winner["id"] in payouts_by_user
                        else 0
                    ),
                    "paidAt": (
                        payouts_by_user[winner["id"]]["paid_at"]
                        if winner["id"] in payouts_by_user
                        else None
                    ),
                }
                for winner in (
                    finished_summary["winners"] if finished_summary else []
                )
            ]
            rounds_data.append(
                {
                    "id": round_row["id"],
                    "name": round_row["name"],
                    "dateRange": round_row["date_range"],
                    "seasonYear": (
                        catalog_text_year(competition["season"]) if competition
                        else weekly_catalog_season(round_row["date_range"], round_row["name"],
                                                   weekly_first_kickoffs.get(round_row["id"]))
                    ),
                    "status": round_row["status"],
                    "prizeCents": (
                        competition["entry_fee_cents"]
                        if competition
                        else round_row["prize_cents"]
                    ),
                    "prizePoolCents": (
                        competition_money["prizePoolCents"]
                        if competition_money
                        else round_row["prize_cents"] * len(paid_user_ids)
                        - round_row["prize_cents"]
                        * len(paid_user_ids)
                        * round_row["admin_fee_percent"]
                        // 100
                    ),
                    "adminFeePercent": (
                        LONG_COMPETITION_FEE_PERCENT
                        if competition
                        else round_row["admin_fee_percent"]
                    ),
                    "adminFeeCents": 0
                    if competition_money
                    else (
                        round_row["prize_cents"]
                        * len(paid_user_ids)
                        * round_row["admin_fee_percent"]
                        // 100
                    ),
                    "competitionAdminFeeCents": (
                        competition_money["adminFeeCents"]
                        if competition_money
                        else 0
                    ),
                    "competitionId": (
                        competition["id"] if competition else None
                    ),
                    "competitionName": (
                        competition["name"] if competition else None
                    ),
                    "logoDataUrl": (competition["logo_data_url"] if competition else round_row["logo_data_url"]),
                    "competitionSeason": (
                        competition["season"] if competition else None
                    ),
                    "competitionRoundNumber": (
                        round_row["competition_round_number"]
                    ),
                    "competitionRoundCount": (
                        competition["round_count"] if competition else None
                    ),
                    "scoringVersion": round_row["scoring_version"],
                    "finalMatchId": next(
                        (
                            match["id"]
                            for match in matches
                            if match["is_final"] and not match["cancelled"]
                        ),
                        None,
                    ),
                    "paymentDeadline": deadline,
                    "paymentOpen": bool(
                        round_row["status"] == "active"
                        and (
                            competition_entry_open(db, competition["id"])
                            if competition
                            else deadline is None or not match_has_started(deadline)
                        )
                    ),
                    "championCodes": champion_codes,
                    "totalCollectedCents": 0
                    if competition_money
                    else (
                        round_row["prize_cents"] * len(paid_user_ids)
                    ),
                    "competitionGrossCents": (
                        competition_money["grossCents"]
                        if competition_money
                        else 0
                    ),
                    "calculatedPrizeCents": (
                        finished_summary["poolCents"] if finished_summary else 0
                    ),
                    "paidOutCents": sum(
                        payout["amount_cents"] for payout in payouts_by_user.values()
                    ),
                    "payoutWinners": payout_winners,
                    "settlement": settlement_info(settlement_row) if not competition or round_row["competition_round_number"] == competition["round_count"] else None,
                    "settlementLocked": bool(settlement_row),
                    "paidUserIds": sorted(paid_user_ids),
                    "participants": round_participants,
                    "matches": [
                        {
                            "id": match["id"],
                            "startsAt": match["starts_at"],
                            "home": match["home_team"],
                            "away": match["away_team"],
                            "tournamentId": match["tournament_id"],
                            "tournament": match["tournament_name"],
                            "sofascoreId": match["sofascore_id"],
                            "homeResult": match["home_result"],
                            "awayResult": match["away_result"],
                            "cancelled": bool(match["cancelled"]),
                            "isFinal": bool(match["is_final"]),
                            "pickCount": match_pick_counts.get(match["id"], 0),
                        }
                        for match in matches
                    ],
                }
            )
        competitions_data = []
        for competition in competition_rows:
            competition_rounds = db.execute(
                """
                SELECT id, name, date_range, status, competition_round_number
                FROM rounds WHERE competition_id = ?
                ORDER BY competition_round_number, id
                """,
                (competition["id"],),
            ).fetchall()
            deadline = competition_entry_deadline(db, competition["id"])
            finances = competition_financials(db, competition)
            participant_data = [
                {
                    "id": item["id"],
                    "name": item["name"],
                    "team": item["team"],
                    "email": item["email"],
                    "paid": payment_is_eligible(
                        bool(item["paid"]), item["paid_at"], deadline
                    ),
                    "walletBalanceCents": int(item["wallet_balance_cents"] or 0),
                    "requestedAt": item["requested_at"],
                    "blocked": bool(item["is_blocked"]),
                }
                for item in db.execute(
                    """
                    SELECT u.id, u.name, u.team, u.email, u.is_blocked,
                           CAST(COALESCE((SELECT SUM(wt.amount_cents) FROM wallet_transactions wt WHERE wt.user_id = u.id), 0) AS BIGINT) AS wallet_balance_cents,
                           cp.paid, cp.paid_at, cp.requested_at
                    FROM competition_participants cp
                    JOIN users u ON u.id = cp.user_id
                    WHERE cp.competition_id = ? AND u.role = 'player'
                    ORDER BY u.name COLLATE NOCASE, u.id
                    """,
                    (competition["id"],),
                )
            ]
            incomplete_matches = db.execute(
                """
                SELECT COUNT(*) FROM matches m
                JOIN rounds r ON r.id = m.round_id
                WHERE r.competition_id = ? AND m.cancelled = FALSE
                  AND (m.home_result IS NULL OR m.away_result IS NULL)
                """,
                (competition["id"],),
            ).fetchone()[0]
            empty_rounds = db.execute(
                """
                SELECT COUNT(*) FROM rounds r
                WHERE r.competition_id = ? AND NOT EXISTS (
                    SELECT 1 FROM matches m
                    WHERE m.round_id = r.id AND m.cancelled = FALSE
                )
                """,
                (competition["id"],),
            ).fetchone()[0]
            completion_issues = []
            if len(competition_rounds) != competition["round_count"]:
                completion_issues.append(
                    f"faltam {competition['round_count'] - len(competition_rounds)} rodada(s)"
                )
            active_rounds = sum(
                item["status"] != "finished" for item in competition_rounds
            )
            if active_rounds:
                completion_issues.append(
                    f"{active_rounds} rodada(s) ainda não encerrada(s)"
                )
            if incomplete_matches:
                completion_issues.append(
                    f"{incomplete_matches} partida(s) sem resultado"
                )
            if empty_rounds:
                completion_issues.append(
                    f"{empty_rounds} rodada(s) sem partidas válidas"
                )
            competitions_data.append(
                {
                    "id": competition["id"],
                    "name": competition["name"],
                    "season": competition["season"],
                    "seasonYear": catalog_text_year(competition["season"]),
                    "logoDataUrl": competition["logo_data_url"],
                    "roundCount": competition["round_count"],
                    "status": competition["status"],
                    "entryFeeCents": competition["entry_fee_cents"],
                    "participantCount": finances["participantCount"],
                    "grossCents": finances["grossCents"],
                    "adminFeeCents": finances["adminFeeCents"],
                    "adminFeePercent": LONG_COMPETITION_FEE_PERCENT,
                    "prizePoolCents": finances["prizePoolCents"],
                    "payoutPercentages": competition_payout_percentages(competition),
                    "entryOpen": competition_entry_open(db, competition["id"]),
                    "entryDeadline": deadline,
                    "participants": participant_data,
                    "completionIssues": completion_issues,
                    "settlement": settlement_info(get_pool_settlement(db, competition_id=competition["id"])),
                    "canDelete": not competition_rounds and not participant_data,
                    "rounds": [
                        {
                            "id": item["id"],
                            "name": item["name"],
                            "dateRange": item["date_range"],
                            "status": item["status"],
                            "roundNumber": item["competition_round_number"],
                        }
                        for item in competition_rounds
                    ],
                    "createdRounds": len(competition_rounds),
                }
            )
        return {
            "currentSeason": current_catalog_season(),
            "adminNotifications": admin_notification_summary(db),
            **({"optimized": True, "section": section, "loadedSeason": season, "seasons": seasons} if compact else {}),
            "rounds": rounds_data,
            "tournaments": tournaments,
            "competitions": competitions_data,
            "payoutPercentages": stored_payout_percentages(
                db, "weekly_payout_percentages"
            ),
            "paymentSettings": payment_settings,
            "walletWithdrawals": [
                {**withdrawal_record(row), "userId": row["user_id"],
                 "name": row["name"], "email": row["email"], "reviewedBy": row["reviewed_by"]}
                for row in db.execute(
                    "SELECT w.*, u.name, u.email FROM wallet_withdrawals w "
                    "JOIN users u ON u.id = w.user_id "
                    "WHERE w.status IN ('pending', 'processing') OR w.id IN ("
                    "SELECT id FROM wallet_withdrawals WHERE status IN ('approved', 'rejected') ORDER BY id DESC LIMIT 100) "
                    "ORDER BY CASE WHEN w.status IN ('pending', 'processing') THEN 0 ELSE 1 END, w.id DESC"
                )
            ] if load_wallet else [],
            "walletPendingDeposits": [
                {
                    "id": row["id"], "userId": row["user_id"],
                    "name": row["name"], "email": row["email"],
                    "amountCents": row["amount_cents"], "method": row["method"],
                    "paymentReference": row["payment_reference"],
                    "createdAt": row["created_at"],
                }
                for row in db.execute(
                    "SELECT d.id, d.user_id, u.name, u.email, d.amount_cents, d.method, "
                    "d.payment_reference, d.created_at FROM wallet_deposits d "
                    "JOIN users u ON u.id = d.user_id WHERE d.status = 'pending' "
                    "ORDER BY d.id ASC"
                )
            ] if load_wallet else [],
            "members": [
                {
                    **dict(member),
                    # psycopg returns SUM(BIGINT) as Decimal unless explicitly
                    # normalized. Keep the admin JSON response serializable.
                    "wallet_balance_cents": int(member["wallet_balance_cents"] or 0),
                }
                for member in members
            ],
            "auditLog": [
                {
                    "id": row["id"],
                    "actorName": row["actor_name"],
                    "action": row["action"],
                    "entityType": row["entity_type"],
                    "entityId": row["entity_id"],
                    "details": json.loads(row["details"]),
                    "createdAt": row["created_at"],
                }
                for row in db.execute(
                    """
                    SELECT id, actor_name, action, entity_type, entity_id, details,
                           created_at
                    FROM admin_audit_log
                    WHERE NOT (entity_type = 'team' AND action = 'updated')
                    ORDER BY id DESC LIMIT 50
                    """
                )
            ] if not compact else [],
            "totalCollectedCents": sum(
                round_data["totalCollectedCents"]
                for round_data in rounds_data
                if round_data["competitionId"] is None
            )
            + sum(
                item["grossCents"] for item in competitions_data
            ),
            "totalAdminFeesCents": sum(
                round_data["adminFeeCents"]
                for round_data in rounds_data
                if round_data["competitionId"] is None
            )
            + sum(item["adminFeeCents"] for item in competitions_data),
            "totalPaidOutCents": sum(item["paidOutCents"] for item in rounds_data) if compact else db.execute(
                "SELECT CAST(COALESCE(SUM(amount_cents), 0) AS BIGINT) "
                "FROM prize_payouts"
            ).fetchone()[0],
        }


def valid_score(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 20


def normalize_datetime(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.isoformat()


def record_admin_audit(
    db: Any,
    actor_id: int,
    actor_name: str,
    action: str,
    entity_type: str,
    entity_id: object,
    details: dict[str, object],
) -> None:
    db.execute(
        """
        INSERT INTO admin_audit_log(
            actor_id, actor_name, action, entity_type, entity_id, details
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            actor_id,
            actor_name,
            action,
            entity_type,
            str(entity_id),
            json.dumps(details, ensure_ascii=False),
        ),
    )


def current_policy_document() -> tuple[str, str, bool]:
    """Return the exact publicly rendered document, its fingerprint and review status."""
    content = (ROOT / "templates" / "institucional.html").read_text(encoding="utf-8")
    operator = os.environ.get("FUTSCORES_LEGAL_OPERATOR", "").strip()
    reviewed = bool(operator and os.environ.get("FUTSCORES_LEGAL_REVIEWED") == "1")
    notice = "" if reviewed else (
        '<p class="institutional-review" role="note"><strong>Versão para revisão.</strong> '
        'Documentos sujeitos à confirmação dos dados do responsável e à revisão jurídica '
        'antes da publicação definitiva.</p>'
    )
    substitutions = {
        "{{OPERATOR}}": escape_html(operator or "Identificação jurídica pendente de confirmação"),
        "{{REVIEW_NOTICE}}": notice,
    }
    content = re.sub(r"\{\{(?:OPERATOR|REVIEW_NOTICE)\}\}", lambda match: substitutions[match.group(0)], content)
    version = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return content, version, reviewed


class FutScoresHandler(BaseHTTPRequestHandler):
    server_version = "FutScores/1.0"

    def _secure_cookie_suffix(self) -> str:
        forwarded_proto = self.headers.get("x-forwarded-proto", "").split(",", 1)[0]
        return "; Secure" if os.environ.get("VERCEL") == "1" or forwarded_proto == "https" else ""

    def _send(
        self,
        status: HTTPStatus,
        payload: object,
        content_type: str = "application/json; charset=utf-8",
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        if 200 <= status < 300 and self.command in ("POST", "PUT", "DELETE", "PATCH"):
            route = urlsplit(self.path).path
            if route.startswith("/api/admin/") or re.fullmatch(r"/api/competitions/\d+/participation", route):
                invalidate_public_cache()
        if isinstance(payload, bytes):
            body = payload
        elif content_type.startswith("application/json"):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        else:
            body = str(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data: http: https:; style-src 'self'; script-src 'self'; connect-src 'self'; frame-src 'self' https://widgets.sofascore.com; base-uri 'none'; frame-ancestors 'none'")
        if content_type.startswith("application/json"):
            self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for name, value in extra_headers.items():
                self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _allow_mutation(self, json_required: bool = True) -> bool:
        if self.headers.get("Sec-Fetch-Site", "").lower() == "cross-site":
            self._send(HTTPStatus.FORBIDDEN, {"error": "Origem da solicitação não permitida."})
            return False
        origin = self.headers.get("Origin")
        if origin:
            try:
                parsed = urlsplit(origin)
                valid_origin = parsed.scheme in ("http", "https") and parsed.netloc.lower() == self.headers.get("Host", "").lower()
            except ValueError:
                valid_origin = False
            if not valid_origin:
                self._send(HTTPStatus.FORBIDDEN, {"error": "Origem da solicitação não permitida."})
                return False
        if json_required and self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
            self._send(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "Envie a solicitação em JSON."})
            return False
        return True

    def _json_body(self) -> dict[str, object]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            path = urlparse(self.path).path
            max_length = 750_000 if path in ("/api/admin/payment-settings", "/api/admin/competitions", "/api/admin/rounds") else 64_000
            if length <= 0 or length > max_length:
                raise ValueError
            body = json.loads(self.rfile.read(length))
        except (ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError("Envie dados válidos no formato JSON.") from exc
        if not isinstance(body, dict):
            raise ValueError("O corpo da requisição deve ser um objeto.")
        return body

    def _cookie(self, name: str) -> str | None:
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        morsel = cookie.get(name)
        return morsel.value if morsel else None

    def _current_user(self) -> sqlite3.Row | None:
        token = self._cookie("futscores_session")
        if not token:
            return None
        now = int(time.time())
        with connect_db() as db:
            return db.execute(
                """
                SELECT users.* FROM sessions
                JOIN users ON users.id = sessions.user_id
                WHERE sessions.token = ? AND sessions.expires_at > ?
                  AND users.is_blocked = 0
                """,
                (token, now),
            ).fetchone()

    def _require_user(self) -> sqlite3.Row | None:
        user = self._current_user()
        if user is None:
            self._send(HTTPStatus.UNAUTHORIZED, {"error": "Entre na sua conta para continuar."})
        return user

    def _require_admin(self) -> sqlite3.Row | None:
        user = self._require_user()
        if user is not None and user["role"] != "admin":
            self._send(HTTPStatus.FORBIDDEN, {"error": "Acesso exclusivo para administradores."})
            return None
        return user

    def _record_admin_audit(
        self,
        db: Any,
        action: str,
        entity_type: str,
        entity_id: object,
        details: dict[str, object],
    ) -> None:
        actor_id, actor_name = self._audit_actor
        record_admin_audit(
            db, actor_id, actor_name, action, entity_type, entity_id, details
        )

    def _admin_post(self, path: str, body: dict[str, object]) -> None:
        withdrawal_review = re.fullmatch(r"/api/admin/wallet-withdrawals/(\d+)/(claim|approve|reject)", path)
        if withdrawal_review:
            withdrawal_id = int(withdrawal_review.group(1))
            decision = withdrawal_review.group(2)
            actor_id = self._audit_actor[0]
            note = body.get("note", "")
            if not isinstance(note, str) or len(note) > 300:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Observação inválida (máximo 300 caracteres)."})
                return
            note = note.strip()
            reference = body.get("paymentReference", "")
            if decision == "approve":
                if (
                    body.get("confirmedPaid") is not True or not isinstance(reference, str)
                    or not re.fullmatch(r"[A-Za-z0-9.\-_/]{8,100}", reference.strip())
                ):
                    self._send(HTTPStatus.BAD_REQUEST, {"error": "Confirme que o Pix foi realizado e informe o identificador do comprovante (8 a 100 caracteres)."})
                    return
                reference = reference.strip().upper()
            if decision == "reject" and (not note or body.get("confirmedNotPaid") is not True):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Informe o motivo e confirme que nenhum Pix foi enviado."})
                return
            try:
                with connect_db() as db:
                    row = db.execute("SELECT * FROM wallet_withdrawals WHERE id = ?", (withdrawal_id,)).fetchone()
                    if row is None:
                        self._send(HTTPStatus.NOT_FOUND, {"error": "Solicitação não encontrada."})
                        return
                    user_id = row["user_id"]
                    lock_wallet(db, user_id)
                    row = db.execute("SELECT * FROM wallet_withdrawals WHERE id = ?", (withdrawal_id,)).fetchone()
                    status = row["status"]
                    now = datetime.now(timezone.utc).isoformat()
                    if status in ("pending", "processing"):
                        reservation = db.execute(
                            "SELECT amount_cents FROM wallet_transactions WHERE user_id = ? AND reference_key = ?",
                            (user_id, f"withdrawal:{withdrawal_id}"),
                        ).fetchone()
                        if not reservation or int(reservation["amount_cents"]) != -int(row["amount_cents"]):
                            self._send(HTTPStatus.CONFLICT, {"error": "Reserva financeira divergente. Não realize o Pix; confira a carteira."})
                            return
                    if decision == "claim":
                        if status != "pending":
                            self._send(HTTPStatus.CONFLICT, {"error": "Este saque já foi assumido ou analisado. Atualize a lista."})
                            return
                        db.execute(
                            "UPDATE wallet_withdrawals SET status = 'processing', claimed_at = ?, reviewed_by = ? WHERE id = ?",
                            (now, actor_id, withdrawal_id),
                        )
                        status = "processing"
                    else:
                        if status not in ("pending", "processing") or (
                            status == "processing" and row["reviewed_by"] != actor_id
                        ) or (decision == "approve" and status != "processing"):
                            self._send(HTTPStatus.CONFLICT, {"error": "Saque já concluído ou não assumido por você. Atualize a lista."})
                            return
                        status = "approved" if decision == "approve" else "rejected"
                        if decision == "approve":
                            if db.execute("SELECT 1 FROM wallet_withdrawals WHERE payment_reference = ?", (reference,)).fetchone():
                                self._send(HTTPStatus.CONFLICT, {"error": "Este comprovante já foi utilizado em outro saque."})
                                return
                            db.execute(
                                "UPDATE wallet_transactions SET description = ? WHERE reference_key = ?",
                                (f"Saque Pix #{withdrawal_id} confirmado", f"withdrawal:{withdrawal_id}"),
                            )
                        else:
                            db.execute(
                                "INSERT INTO wallet_transactions(user_id, amount_cents, kind, description, reference_key, created_by) "
                                "VALUES (?, ?, 'adjustment', ?, ?, ?)",
                                (user_id, row["amount_cents"], f"Reserva liberada · saque #{withdrawal_id} recusado", f"withdrawal-release:{withdrawal_id}", actor_id),
                            )
                        db.execute(
                            "UPDATE wallet_withdrawals SET status = ?, reviewed_at = ?, reviewed_by = ?, admin_note = ?, payment_reference = ? WHERE id = ?",
                            (status, now, actor_id, note or None, reference if decision == "approve" else None, withdrawal_id),
                        )
                    self._record_admin_audit(db, f"withdrawal_{status}", "wallet_withdrawal", withdrawal_id, {
                        "userId": user_id, "amountCents": int(row["amount_cents"]), "status": status,
                    })
            except DB_INTEGRITY_ERRORS:
                self._send(HTTPStatus.CONFLICT, {"error": "Operação já registrada ou comprovante duplicado. Atualize a lista e confira o histórico."})
                return
            if decision != "claim":
                send_push("player_wallet",user_id)
            self._send(HTTPStatus.OK, {"ok": True, "status": status})
            return
        wallet_review = re.fullmatch(r"/api/admin/wallet-deposits/(\d+)/(approve|reject)", path)
        if wallet_review:
            deposit_id = int(wallet_review.group(1))
            decision = wallet_review.group(2)
            note = str(body.get("note", "")).strip()[:300]
            actor_id, actor_name = self._audit_actor
            reference = normalize_pix_reference(body.get("paymentReference"))
            if decision == "approve" and (body.get("confirmedReceived") is not True or reference is None):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Confirme o recebimento no extrato bancário e informe o identificador único do Pix."})
                return
            try:
                with connect_db() as db:
                    deposit = db.execute("SELECT * FROM wallet_deposits WHERE id=?", (deposit_id,)).fetchone()
                    if not deposit:
                        self._send(HTTPStatus.NOT_FOUND, {"error": "Solicitação não encontrada."})
                        return
                    lock_wallet(db, deposit["user_id"])
                    deposit = db.execute("SELECT * FROM wallet_deposits WHERE id=? AND status='pending'", (deposit_id,)).fetchone()
                    if deposit is None:
                        self._send(HTTPStatus.CONFLICT, {"error": "Esta solicitação já foi analisada."})
                        return
                    status = "approved" if decision == "approve" else "rejected"
                    if decision == "approve":
                        # Legacy approvals may have a real transaction ID but no receipt record.
                        if db.execute("SELECT 1 FROM wallet_deposits WHERE status='approved' AND UPPER(TRIM(payment_reference))=?", (reference,)).fetchone():
                            self._send(HTTPStatus.CONFLICT, {"error": "Este comprovante já foi utilizado em outro depósito."})
                            return
                        receipt = db.execute("INSERT INTO wallet_deposit_receipts(reference,deposit_id) VALUES (?,?) ON CONFLICT DO NOTHING RETURNING deposit_id", (reference,deposit_id)).fetchone()
                        if receipt is None:
                            self._send(HTTPStatus.CONFLICT, {"error": "Este comprovante já foi utilizado em outro depósito."})
                            return
                    db.execute(
                        "UPDATE wallet_deposits SET status=?, reviewed_at=?, reviewed_by=?, admin_note=?, payment_reference=? WHERE id=? AND status='pending'",
                        (status, datetime.now(timezone.utc).isoformat(), actor_id, note or None, reference if decision=="approve" else deposit["payment_reference"], deposit_id),
                    )
                    if decision == "approve":
                        db.execute(
                            "INSERT INTO wallet_transactions(user_id,amount_cents,kind,description,deposit_id,reference_key,created_by) VALUES (?,?,'deposit',?,?,?,?)",
                            (deposit["user_id"],deposit["amount_cents"],f"Depósito via PIX aprovado · solicitação #{deposit_id}",deposit_id,f"deposit:{deposit_id}",actor_id),
                        )
                    self._record_admin_audit(db,status,"wallet_deposit",deposit_id,{"userId":deposit["user_id"],"amountCents":deposit["amount_cents"],"method":deposit["method"],"note":note})
            except DB_INTEGRITY_ERRORS:
                self._send(HTTPStatus.CONFLICT, {"error": "Operação ou comprovante já registrado. Confira o histórico."})
                return
            send_push("player_wallet",deposit["user_id"])
            self._send(HTTPStatus.OK, {"ok":True,"status":status})
            return
        if path == "/api/admin/wallet-credit":
            user_id = body.get("userId")
            amount_cents = parse_wallet_amount_cents(body.get("amount"))
            description = str(body.get("description", "Crédito manual do administrador")).strip()[:180]
            if not isinstance(user_id, int) or isinstance(user_id, bool) or amount_cents is None or not description:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Informe participante, valor entre R$ 1,00 e R$ 1.000.000,00 e descrição."})
                return
            actor_id, actor_name = self._audit_actor
            with connect_db() as db:
                member = db.execute("SELECT id FROM users WHERE id = ? AND role = 'player'", (user_id,)).fetchone()
                if member is None:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "Participante não encontrado."})
                    return
                reference_key = str(body.get("referenceKey", "")).strip()
                if not re.fullmatch(r"[a-fA-F0-9-]{20,64}", reference_key):
                    self._send(HTTPStatus.BAD_REQUEST, {"error": "Identificador da operação inválido. Atualize a página e tente novamente."})
                    return
                cursor = db.execute(
                    "INSERT INTO wallet_transactions(user_id, amount_cents, kind, description, reference_key, created_by) "
                    "VALUES (?, ?, 'manual_credit', ?, ?, ?) ON CONFLICT DO NOTHING RETURNING id",
                    (user_id, amount_cents, description, f"manual-credit:{reference_key}", actor_id),
                )
                created = cursor.fetchone()
                if created is None:
                    self._send(HTTPStatus.CONFLICT, {"error": "Esta operação já foi processada."})
                    return
                transaction_id = created[0]
                self._record_admin_audit(db, "credited", "wallet", transaction_id, {
                    "userId": user_id, "amountCents": amount_cents, "description": description,
                })
            send_push("player_wallet",user_id)
            self._send(HTTPStatus.OK, {"ok": True, "transactionId": transaction_id})
            return
        if path == "/api/admin/tournaments":
            name = body.get("name")
            name = name.strip() if isinstance(name, str) else ""
            if not 2 <= len(name) <= 80:
                self._send(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Informe um nome de torneio com 2 a 80 caracteres."},
                )
                return
            try:
                with connect_db() as db:
                    cursor = db.execute(
                        "INSERT INTO tournaments(name) VALUES (?) RETURNING id",
                        (name,),
                    )
                    tournament_id = cursor.fetchone()[0]
                    self._record_admin_audit(
                        db, "created", "tournament", tournament_id, {"name": name}
                    )
            except DB_INTEGRITY_ERRORS:
                self._send(
                    HTTPStatus.CONFLICT,
                    {"error": "Já existe um torneio com esse nome."},
                )
                return
            self._send(HTTPStatus.CREATED, {"id": tournament_id})
            return

        if path == "/api/admin/teams":
            name = body.get("name")
            name = name.strip() if isinstance(name, str) else ""
            valid_url, crest_url = normalized_crest_url(body.get("crestUrl"))
            if not 2 <= len(name) <= 60 or not valid_url:
                self._send(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Informe um nome de time válido e um link HTTP ou HTTPS para o escudo."},
                )
                return
            try:
                with connect_db() as db:
                    cursor = db.execute(
                        "INSERT INTO teams(name, crest_url) VALUES (?, ?) RETURNING id",
                        (name, crest_url),
                    )
                    team_id = cursor.fetchone()[0]
                    self._record_admin_audit(
                        db, "created", "team", team_id, {"name": name}
                    )
            except DB_INTEGRITY_ERRORS:
                self._send(HTTPStatus.CONFLICT, {"error": "Já existe um time com esse nome."})
                return
            self._send(HTTPStatus.CREATED, {"id": team_id})
            return

        if path == "/api/admin/competitions":
            name = str(body.get("name", "")).strip()
            season = str(body.get("season", "")).strip()
            round_count = body.get("roundCount")
            entry_fee_cents = body.get("entryFeeCents", 5_000)
            percentages = validate_payout_percentages(
                body.get("payoutPercentages", [60, 30, 10])
            ) or None
            try:
                logo_data_url = normalize_pool_logo_data_url(body.get("logoDataUrl"))
            except ValueError as exc:
                self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            if not name or len(name) > 80 or not season or len(season) > 40:
                self._send(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Informe o nome do campeonato e a temporada."},
                )
                return
            if (
                not isinstance(round_count, int)
                or isinstance(round_count, bool)
                or not 1 <= round_count <= 100
            ):
                self._send(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "O campeonato deve ter de 1 a 100 rodadas."},
                )
                return
            if (
                not isinstance(entry_fee_cents, int)
                or isinstance(entry_fee_cents, bool)
                or not 0 <= entry_fee_cents <= 100_000_000
            ):
                self._send(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Informe um valor válido para a inscrição única."},
                )
                return
            if percentages is None:
                self._send(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Os percentuais das posições devem somar 100%."},
                )
                return
            try:
                with connect_db() as db:
                    cursor = db.execute(
                        """
                        INSERT INTO competitions(
                            name, season, round_count, prize_pool_cents,
                            entry_fee_cents, payout_percentages, logo_data_url
                        )
                        VALUES (?, ?, ?, 0, ?, ?, ?) RETURNING id
                        """,
                        (
                            name,
                            season,
                            round_count,
                            entry_fee_cents,
                            json.dumps(percentages),
                            logo_data_url,
                        ),
                    )
                    competition_id = cursor.fetchone()[0]
                    self._record_admin_audit(
                        db,
                        "created",
                        "competition",
                        competition_id,
                        {
                            "name": name,
                            "season": season,
                            "roundCount": round_count,
                            "entryFeeCents": entry_fee_cents,
                            "payoutPercentages": percentages,
                        },
                    )
            except DB_INTEGRITY_ERRORS:
                self._send(
                    HTTPStatus.CONFLICT,
                    {"error": "Já existe um campeonato com esta temporada."},
                )
                return
            self._send(HTTPStatus.CREATED, {"id": competition_id})
            return

        if path == "/api/admin/payout-settings":
            percentages = validate_payout_percentages(
                body.get("weeklyPayoutPercentages")
            )
            if percentages is None:
                self._send(
                    HTTPStatus.BAD_REQUEST,
                    {
                        "error": (
                            "Os percentuais do bolão semanal devem ser de 1 a 10 posições "
                            "e somar exatamente 100%."
                        )
                    },
                )
                return
            with connect_db() as db:
                db.execute(
                    """
                    INSERT INTO app_settings(key, value)
                    VALUES ('weekly_payout_percentages', ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (json.dumps(percentages),),
                )
            self._send(HTTPStatus.OK, {"ok": True})
            return

        if path == "/api/admin/rounds":
            name = str(body.get("name", "")).strip()
            date_range = str(body.get("dateRange", "")).strip()
            prize_cents = body.get("prizeCents", 500)
            competition_id = body.get("competitionId")
            competition_round_number = body.get("competitionRoundNumber")
            try:
                submitted_logo_data_url = normalize_pool_logo_data_url(body.get("logoDataUrl"))
            except ValueError as exc:
                self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            if not name or len(name) > 50 or not date_range or len(date_range) > 50:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Informe o nome e o período da rodada."})
                return
            if not isinstance(prize_cents, int) or isinstance(prize_cents, bool) or not 0 <= prize_cents <= 100_000_000:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "O valor do bolão é inválido."})
                return
            if competition_id is not None and (
                not isinstance(competition_id, int)
                or isinstance(competition_id, bool)
                or competition_id <= 0
                or not isinstance(competition_round_number, int)
                or isinstance(competition_round_number, bool)
            ):
                self._send(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Escolha um campeonato e o número da rodada."},
                )
                return
            if competition_id is None and competition_round_number is not None:
                self._send(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Selecione o campeonato desta rodada."},
                )
                return
            with connect_db() as db:
                competition = None
                if competition_id is not None:
                    lock_pool(db, competition_id=competition_id)
                    competition = db.execute(
                        "SELECT * FROM competitions WHERE id = ?",
                        (competition_id,),
                    ).fetchone()
                    if (
                        competition is None
                        or competition["status"] != "active"
                        or not 1 <= competition_round_number
                        <= competition["round_count"]
                    ):
                        self._send(
                            HTTPStatus.CONFLICT,
                            {"error": "O campeonato ou número da rodada não é válido."},
                        )
                        return
                    next_round_number = db.execute(
                        "SELECT COUNT(*) + 1 FROM rounds WHERE competition_id = ?",
                        (competition_id,),
                    ).fetchone()[0]
                    if competition_round_number != next_round_number:
                        self._send(
                            HTTPStatus.CONFLICT,
                            {
                                "error": (
                                    f"Cadastre as rodadas do campeonato em sequência. "
                                    f"A próxima é a {next_round_number}."
                                )
                            },
                        )
                        return
                round_percentages = (
                    competition["payout_percentages"]
                    if competition
                    else json.dumps(
                        stored_payout_percentages(
                            db, "weekly_payout_percentages"
                        )
                    )
                )
                round_prize_cents = 0 if competition else prize_cents
                round_admin_fee_percent = 0 if competition else ADMIN_FEE_PERCENT
                if competition_id is None:
                    archive_unfunded_other_weeklies(db)
                cursor = db.execute(
                    """
                    INSERT INTO rounds(
                        name, date_range, status, prize_cents, scoring_version,
                        competition_id, competition_round_number, admin_fee_percent,
                        payout_percentages, logo_data_url
                    )
                    VALUES (?, ?, 'active', ?, ?, ?, ?, ?, ?, ?) RETURNING id
                    """,
                    (
                        name,
                        date_range,
                        round_prize_cents,
                        CURRENT_SCORING_VERSION,
                        competition_id,
                        competition_round_number,
                        round_admin_fee_percent,
                        round_percentages,
                        submitted_logo_data_url if competition_id is None else None,
                    ),
                )
                round_id = cursor.fetchone()[0]
                self._record_admin_audit(
                    db,
                    "created",
                    "round",
                    round_id,
                    {"name": name, "dateRange": date_range, "prizeCents": prize_cents},
                )
            self._send(HTTPStatus.CREATED, {"id": round_id})
            return

        match = re.fullmatch(r"/api/admin/rounds/(\d+)/matches", path)
        if match:
            round_id = int(match.group(1))
            starts_at = normalize_datetime(body.get("startsAt"))
            home = body.get("home")
            away = body.get("away")
            tournament_id = body.get("tournamentId")
            is_final = body.get("isFinal", False)
            sofascore_id = body.get("sofascoreId")
            if sofascore_id is not None and not isinstance(sofascore_id, str):
                self._send(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "O ID da API-Football deve ser um texto."},
                )
                return
            if not isinstance(is_final, bool):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "A seleção da partida final é inválida."})
                return
            if tournament_id is not None and (
                not isinstance(tournament_id, int)
                or isinstance(tournament_id, bool)
                or tournament_id <= 0
            ):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Escolha um torneio válido."})
                return
            if not starts_at or not isinstance(home, str) or not isinstance(away, str) or home == away:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Confira os times e a data da partida."})
                return
            with connect_db() as db:
                lock_pool(db, round_id=round_id)
                if get_pool_settlement(db, round_id=round_id):
                    self._send(HTTPStatus.CONFLICT, {"error": "Bolão liquidado. Não é possível cadastrar novas partidas."})
                    return
                if db.execute("SELECT 1 FROM prize_payouts p JOIN rounds pr ON pr.id=p.round_id JOIN rounds r ON r.id=? WHERE pr.id=r.id OR (r.competition_id IS NOT NULL AND pr.competition_id=r.competition_id) LIMIT 1",(round_id,)).fetchone():
                    self._send(HTTPStatus.CONFLICT, {"error":"Reverta as premiações antes de cadastrar outra partida."})
                    return
                active_teams = {
                    row["name"]
                    for row in db.execute("SELECT name FROM teams")
                }
                if home not in active_teams or away not in active_teams:
                    self._send(HTTPStatus.BAD_REQUEST, {"error": "Escolha times cadastrados no bolão."})
                    return
                round_row = db.execute(
                    "SELECT status, scoring_version FROM rounds WHERE id = ?",
                    (round_id,),
                ).fetchone()
                if round_row is None:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "Rodada não encontrada."})
                    return
                if is_final:
                    deadline = round_payment_deadline(db, round_id)
                    if round_row["scoring_version"] < CURRENT_SCORING_VERSION:
                        self._send(
                            HTTPStatus.CONFLICT,
                            {"error": "A partida final está disponível apenas nas novas rodadas."},
                        )
                        return
                    if round_row["status"] != "active" or (
                        deadline is not None and match_has_started(deadline)
                    ):
                        self._send(
                            HTTPStatus.CONFLICT,
                            {"error": "Defina a partida final antes do início do primeiro jogo."},
                        )
                        return
                    if db.execute(
                        "SELECT 1 FROM matches WHERE round_id = ? AND is_final = TRUE "
                        "AND cancelled = FALSE LIMIT 1",
                        (round_id,),
                    ).fetchone():
                        self._send(
                            HTTPStatus.CONFLICT,
                            {"error": "Já existe uma partida final nesta rodada."},
                        )
                        return
                tournament_count = db.execute(
                    "SELECT COUNT(*) FROM tournaments"
                ).fetchone()[0]
                if tournament_count and tournament_id is None:
                    self._send(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "Escolha o torneio ao qual a partida pertence."},
                    )
                    return
                if tournament_id is not None and not db.execute(
                    "SELECT 1 FROM tournaments WHERE id = ?", (tournament_id,)
                ).fetchone():
                    self._send(HTTPStatus.BAD_REQUEST, {"error": "Escolha um torneio cadastrado."})
                    return
                cursor = db.execute(
                    """
                    INSERT INTO matches(
                        round_id, tournament_id, starts_at, home_team, away_team,
                        is_final, sofascore_id
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING id
                    """,
                    (round_id, tournament_id, starts_at, home, away, is_final, sofascore_id),
                )
                match_id = cursor.fetchone()[0]
                self._record_admin_audit(
                    db,
                    "created",
                    "match",
                    match_id,
                    {
                        "roundId": round_id,
                        "home": home,
                        "away": away,
                        "startsAt": starts_at,
                        "isFinal": is_final,
                    },
                )
            self._send(HTTPStatus.CREATED, {"id": match_id})
            return
        self._send(HTTPStatus.NOT_FOUND, {"error": "Ação administrativa não encontrada."})

    def _admin_put(self, path: str, body: dict[str, object]) -> None:
        if path == "/api/admin/payment-settings":
            pix_key = body.get("pixKey")
            if not isinstance(pix_key, str) or len(pix_key.strip()) > 140:
                self._send(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Informe uma chave Pix válida com até 140 caracteres."},
                )
                return
            try:
                qr_image = (
                    normalize_pix_qr_data_url(body["qrImageData"])
                    if "qrImageData" in body
                    else None
                )
            except ValueError as exc:
                self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            with connect_db() as db:
                normalized_pix_key = pix_key.strip()
                db.execute(
                    """
                    INSERT INTO app_settings(key, value)
                    VALUES ('pix_payment_key', ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (normalized_pix_key,),
                )
                if "qrImageData" in body:
                    db.execute(
                        """
                        INSERT INTO app_settings(key, value)
                        VALUES ('pix_payment_qr', ?)
                        ON CONFLICT(key) DO UPDATE SET value = excluded.value
                        """,
                        (qr_image or "",),
                    )
            self._send(HTTPStatus.OK, {"ok": True})
            return

        tournament_update = re.fullmatch(r"/api/admin/tournaments/(\d+)", path)
        if tournament_update:
            tournament_id = int(tournament_update.group(1))
            name = body.get("name")
            name = name.strip() if isinstance(name, str) else ""
            if not 2 <= len(name) <= 80:
                self._send(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Informe um nome de torneio com 2 a 80 caracteres."},
                )
                return
            try:
                with connect_db() as db:
                    old_tournament = db.execute(
                        "SELECT name FROM tournaments WHERE id = ?", (tournament_id,)
                    ).fetchone()
                    cursor = db.execute(
                        "UPDATE tournaments SET name = ? WHERE id = ?",
                        (name, tournament_id),
                    )
                    if cursor.rowcount == 0:
                        self._send(HTTPStatus.NOT_FOUND, {"error": "Torneio não encontrado."})
                        return
                    self._record_admin_audit(
                        db,
                        "updated",
                        "tournament",
                        tournament_id,
                        {"nameBefore": old_tournament["name"], "nameAfter": name},
                    )
            except DB_INTEGRITY_ERRORS:
                self._send(
                    HTTPStatus.CONFLICT,
                    {"error": "Já existe um torneio com esse nome."},
                )
                return
            self._send(HTTPStatus.OK, {"ok": True})
            return

        team_update = re.fullmatch(r"/api/admin/teams/(\d+)", path)
        if team_update:
            team_id = int(team_update.group(1))
            name = body.get("name")
            name = name.strip() if isinstance(name, str) else ""
            valid_url, crest_url = normalized_crest_url(body.get("crestUrl"))
            if not 2 <= len(name) <= 60 or not valid_url:
                self._send(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Informe um nome de time válido e um link HTTP ou HTTPS para o escudo."},
                )
                return
            try:
                with connect_db() as db:
                    old_team = db.execute(
                        "SELECT name FROM teams WHERE id = ?", (team_id,)
                    ).fetchone()
                    if old_team is None:
                        self._send(HTTPStatus.NOT_FOUND, {"error": "Time não encontrado."})
                        return
                    db.execute(
                        "UPDATE teams SET name = ?, crest_url = ? WHERE id = ?",
                        (name, crest_url, team_id),
                    )
                    self._record_admin_audit(
                        db,
                        "updated",
                        "team",
                        team_id,
                        {
                            "nameBefore": old_team["name"],
                            "nameAfter": name,
                            "crestUrl": crest_url,
                        },
                    )
                    if old_team["name"] != name:
                        db.execute(
                            "UPDATE users SET team = ? WHERE team = ?",
                            (name, old_team["name"]),
                        )
                        db.execute(
                            """
                            UPDATE matches SET home_team = ? WHERE home_team = ?
                            """,
                            (name, old_team["name"]),
                        )
                        db.execute(
                            """
                            UPDATE matches SET away_team = ? WHERE away_team = ?
                            """,
                            (name, old_team["name"]),
                        )
            except DB_INTEGRITY_ERRORS:
                self._send(HTTPStatus.CONFLICT, {"error": "Já existe um time com esse nome."})
                return
            self._send(HTTPStatus.OK, {"ok": True})
            return

        member_update = re.fullmatch(r"/api/admin/members/(\d+)", path)
        if member_update:
            user_id = int(member_update.group(1))
            blocked = body.get("blocked")
            if not isinstance(blocked, bool):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "O status de bloqueio é inválido."})
                return
            with connect_db() as db:
                member = db.execute(
                    "SELECT name, is_blocked FROM users WHERE id = ? AND role = 'player'",
                    (user_id,),
                ).fetchone()
                member = db.execute(
                    "SELECT name, is_blocked FROM users WHERE id = ? AND role = 'player'",
                    (user_id,),
                ).fetchone()
                cursor = db.execute(
                    """
                    UPDATE users SET is_blocked = ?
                    WHERE id = ? AND role = 'player'
                    """,
                    (int(blocked), user_id),
                )
                if cursor.rowcount == 0:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "Participante não encontrado."})
                    return
                if bool(member["is_blocked"]) != blocked:
                    self._record_admin_audit(
                        db,
                        "blocked" if blocked else "unblocked",
                        "member",
                        user_id,
                        {"name": member["name"]},
                    )
            self._send(HTTPStatus.OK, {"ok": True})
            return

        payout_update = re.fullmatch(r"/api/admin/payouts/(\d+)/(\d+)", path)
        if payout_update:
            round_id, user_id = map(int, payout_update.groups())
            paid = body.get("paid")
            if not isinstance(paid, bool):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "O status do prêmio é inválido."})
                return
            with connect_db() as db:
                lock_pool(db, round_id=round_id)
                round_row = db.execute(
                    "SELECT * FROM rounds WHERE id = ?", (round_id,)
                ).fetchone()
                user = db.execute(
                    "SELECT id FROM users WHERE id = ? AND role = 'player'",
                    (user_id,),
                ).fetchone()
                if round_row is None:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "Rodada não encontrada."})
                    return
                if user is None:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "Participante não encontrado."})
                    return
                if get_pool_settlement(db, round_id=round_id):
                    if paid and db.execute("SELECT 1 FROM prize_payouts WHERE round_id=? AND user_id=?", (round_id,user_id)).fetchone():
                        self._send(HTTPStatus.OK, {"ok": True, "alreadySettled": True})
                    else:
                        self._send(HTTPStatus.CONFLICT, {"error": "Bolão liquidado automaticamente. Os pagamentos não podem ser alterados."})
                    return
                lock_wallet(db, user_id)
                existing = db.execute(
                    "SELECT 1 FROM prize_payouts WHERE round_id = ? AND user_id = ?",
                    (round_id, user_id),
                ).fetchone()
                if not paid:
                    credit = db.execute(
                        "SELECT amount_cents FROM wallet_transactions WHERE reference_key = ?",
                        (f"prize:{round_id}:{user_id}",),
                    ).fetchone()
                    if credit and wallet_balance_cents(db, user_id) < int(credit["amount_cents"]):
                        self._send(HTTPStatus.CONFLICT, {"error": "Não é possível estornar uma premiação já utilizada ou reservada para saque."})
                        return
                    db.execute(
                        "DELETE FROM prize_payouts WHERE round_id = ? AND user_id = ?",
                        (round_id, user_id),
                    )
                    db.execute(
                        "DELETE FROM wallet_transactions WHERE reference_key = ?",
                        (f"prize:{round_id}:{user_id}",),
                    )
                    if existing:
                        self._record_admin_audit(
                            db,
                            "payout_reverted",
                            "payout",
                            f"{round_id}:{user_id}",
                            {"roundId": round_id, "userId": user_id},
                        )
                    self._send(HTTPStatus.OK, {"ok": True})
                    return
                if existing:
                    self._send(HTTPStatus.OK, {"ok": True})
                    return
                if round_row["status"] != "finished":
                    self._send(
                        HTTPStatus.CONFLICT,
                        {"error": "Só é possível registrar prêmios de rodadas encerradas."},
                    )
                    return
                if db.execute(
                    """SELECT 1 FROM matches m JOIN rounds r ON r.id=m.round_id
                       WHERE m.cancelled=FALSE
                         AND (r.id=? OR (r.competition_id IS NOT NULL AND r.competition_id=?))
                         AND julianday(m.starts_at)>julianday(?) LIMIT 1""",
                    (round_id, round_row["competition_id"], datetime.now(timezone.utc).isoformat()),
                ).fetchone():
                    self._send(HTTPStatus.CONFLICT, {"error": "A premiação só pode ser creditada após o início de todas as partidas válidas."})
                    return
                summary = make_finished_round_summary(
                    db, round_row, user_id
                )
                winner = next(
                    (
                        item for item in summary["winners"]
                        if item["id"] == user_id
                    ),
                    None,
                ) if summary else None
                if winner is None:
                    self._send(
                        HTTPStatus.CONFLICT,
                        {"error": "Este participante não é campeão elegível desta rodada."},
                    )
                    return
                db.execute(
                    """
                    INSERT INTO prize_payouts(round_id, user_id, amount_cents, paid_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        round_id,
                        user_id,
                        winner["payoutCents"],
                        datetime.now(timezone.utc).isoformat(),
                    ),
                )
                if winner["payoutCents"] > 0:
                    db.execute(
                        "INSERT INTO wallet_transactions(user_id, amount_cents, kind, description, reference_key, created_by) "
                        "VALUES (?, ?, 'prize', ?, ?, ?) ON CONFLICT DO NOTHING",
                        (user_id, winner["payoutCents"], f"Premiação da rodada {round_row['name']}", f"prize:{round_id}:{user_id}", self._audit_actor[0]),
                    )
                self._record_admin_audit(
                    db,
                    "payout_paid",
                    "payout",
                    f"{round_id}:{user_id}",
                    {
                        "roundId": round_id,
                        "userId": user_id,
                        "amountCents": winner["payoutCents"],
                    },
                )
            self._send(HTTPStatus.OK, {"ok": True})
            return

        participant_match = re.fullmatch(
            r"/api/admin/competitions/(\d+)/participants/(\d+)", path
        )
        if participant_match:
            competition_id, user_id = map(int, participant_match.groups())
            paid = body.get("paid")
            if not isinstance(paid, bool):
                self._send(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "O status de pagamento da inscrição é inválido."},
                )
                return
            with connect_db() as db:
                lock_pool(db, competition_id=competition_id)
                competition = db.execute(
                    "SELECT * FROM competitions WHERE id = ?",
                    (competition_id,),
                ).fetchone()
                lock_wallet(db, user_id)
                participant = db.execute(
                    """
                    SELECT paid, paid_at FROM competition_participants
                    WHERE competition_id = ? AND user_id = ?
                    """,
                    (competition_id, user_id),
                ).fetchone()
                if competition is None or participant is None:
                    self._send(
                        HTTPStatus.NOT_FOUND,
                        {"error": "Solicitação de inscrição não encontrada."},
                    )
                    return
                old_paid = bool(participant["paid"])
                if competition["status"] != "active":
                    self._send(
                        HTTPStatus.CONFLICT,
                        {"error": "A temporada já foi encerrada."},
                    )
                    return
                if old_paid == paid:
                    self._send(HTTPStatus.OK, {"ok": True})
                    return
                if not competition_entry_open(db, competition_id):
                    self._send(
                        HTTPStatus.CONFLICT,
                        {
                            "error": (
                                "O prazo para confirmar ou reverter inscrições terminou "
                                "no início do primeiro jogo."
                            )
                        },
                    )
                    return
                entry_reference = f"entry:competition:{competition_id}:{user_id}"
                if paid and not old_paid:
                    debited = debit_wallet_for_entry(
                        db, user_id, int(competition["entry_fee_cents"]), entry_reference,
                        f"Inscrição no bolão {competition['name']} {competition['season']}",
                        self._audit_actor[0],
                    )
                    if not debited:
                        available_cents = wallet_balance_cents(db, user_id)
                        self._send(HTTPStatus.CONFLICT, {"error": (
                            "Não é possível confirmar a inscrição: saldo insuficiente. "
                            f"Disponível: R$ {available_cents / 100:.2f}; "
                            f"necessário: R$ {int(competition['entry_fee_cents']) / 100:.2f}."
                        )})
                        return
                elif not paid and old_paid:
                    db.execute(
                        "DELETE FROM wallet_transactions WHERE reference_key = ?",
                        (entry_reference,),
                    )
                paid_at = (
                    datetime.now(timezone.utc).isoformat() if paid else None
                )
                db.execute(
                    """
                    UPDATE competition_participants
                    SET paid = ?, paid_at = ?
                    WHERE competition_id = ? AND user_id = ?
                    """,
                    (int(paid), paid_at, competition_id, user_id),
                )
                self._record_admin_audit(
                    db,
                    "competition_payment_confirmed"
                    if paid
                    else "competition_payment_reverted",
                    "competition_participant",
                    f"{competition_id}:{user_id}",
                    {"competitionId": competition_id, "userId": user_id},
                )
            send_push("player_entry",user_id)
            self._send(HTTPStatus.OK, {"ok": True})
            return

        competition_match = re.fullmatch(r"/api/admin/competitions/(\d+)", path)
        if competition_match:
            competition_id = int(competition_match.group(1))
            status = body.get("status")
            winners = []
            receipt = None
            try:
                with connect_db() as db:
                    lock_pool(db, competition_id=competition_id)
                    competition = db.execute(
                        "SELECT * FROM competitions WHERE id = ?",
                        (competition_id,),
                    ).fetchone()
                    if competition is None:
                        self._send(HTTPStatus.NOT_FOUND, {"error": "Campeonato não encontrado."})
                        return
                    if status != "finished":
                        self._send(
                            HTTPStatus.BAD_REQUEST,
                            {"error": "Ação de campeonato inválida."},
                        )
                        return
                    if competition["status"] == "finished":
                        existing = get_pool_settlement(db, competition_id=competition_id)
                        if existing:
                            self._send(HTTPStatus.OK, {"ok": True, "alreadySettled": True, "settlement": settlement_info(existing)})
                            return
                        self._send(
                            HTTPStatus.CONFLICT,
                            {"error": "Esta temporada já foi encerrada."},
                        )
                        return
                    competition_rounds = db.execute(
                        """
                        SELECT id, status FROM rounds
                        WHERE competition_id = ?
                        ORDER BY competition_round_number, id
                        """,
                        (competition_id,),
                    ).fetchall()
                    issues = []
                    if len(competition_rounds) != competition["round_count"]:
                        issues.append(
                            f"faltam {competition['round_count'] - len(competition_rounds)} rodada(s)"
                        )
                    open_rounds = sum(
                        row["status"] != "finished" for row in competition_rounds
                    )
                    if open_rounds:
                        issues.append(f"{open_rounds} rodada(s) ainda não encerrada(s)")
                    empty_rounds = db.execute(
                        """
                        SELECT COUNT(*) FROM rounds r
                        WHERE r.competition_id = ? AND NOT EXISTS (
                            SELECT 1 FROM matches m
                            WHERE m.round_id = r.id AND m.cancelled = FALSE
                        )
                        """,
                        (competition_id,),
                    ).fetchone()[0]
                    if empty_rounds:
                        issues.append(f"{empty_rounds} rodada(s) sem partidas válidas")
                    incomplete = db.execute(
                        """
                        SELECT COUNT(*) FROM matches m
                        JOIN rounds r ON r.id = m.round_id
                        WHERE r.competition_id = ? AND m.cancelled = FALSE
                          AND (m.home_result IS NULL OR m.away_result IS NULL)
                        """,
                        (competition_id,),
                    ).fetchone()[0]
                    if incomplete:
                        issues.append(f"{incomplete} partida(s) sem resultado")
                    if issues:
                        self._send(
                            HTTPStatus.CONFLICT,
                            {
                                "error": (
                                    "Não é possível encerrar a temporada: "
                                    + "; ".join(issues)
                                    + "."
                                )
                            },
                        )
                        return
                    db.execute(
                        "UPDATE competitions SET status = 'finished' WHERE id = ?",
                        (competition_id,),
                    )
                    self._record_admin_audit(
                        db,
                        "finished",
                        "competition",
                        competition_id,
                        {
                            "name": competition["name"],
                            "season": competition["season"],
                        },
                    )
                    final_round = competition_rounds[-1]
                    receipt, winners = settle_pool(db, final_round["id"], competition_id, self._audit_actor)
            except SettlementError as exc:
                self._send(HTTPStatus.CONFLICT, {"error": str(exc)})
                return
            except DB_INTEGRITY_ERRORS:
                self._send(HTTPStatus.CONFLICT, {"error": "A liquidação não foi concluída; nenhum crédito parcial foi registrado."})
                return
            notify_settlement_winners(winners)
            self._send(HTTPStatus.OK, {"ok": True, "settlement": receipt})
            return

        round_match = re.fullmatch(r"/api/admin/rounds/(\d+)", path)
        if round_match:
            round_id = int(round_match.group(1))
            name = str(body.get("name", "")).strip()
            date_range = str(body.get("dateRange", "")).strip()
            prize_cents = body.get("prizeCents")
            status = body.get("status")
            if not name or len(name) > 50 or not date_range or len(date_range) > 50:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Informe o nome e o período da rodada."})
                return
            if not isinstance(prize_cents, int) or isinstance(prize_cents, bool) or not 0 <= prize_cents <= 100_000_000:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "O valor do bolão é inválido."})
                return
            if status not in ("active", "finished"):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "O status da rodada é inválido."})
                return
            winners = []
            receipt = None
            try:
                with connect_db() as db:
                    if status == "active":
                        # Catalog lock must precede the individual round lock.
                        scope = db.execute("SELECT competition_id FROM rounds WHERE id=?", (round_id,)).fetchone()
                        if scope and scope["competition_id"] is None:
                            if isinstance(db, PostgresConnection):
                                db.execute("SELECT pg_advisory_xact_lock(hashtextextended('futscores:weekly-catalog',0))").fetchone()
                            elif not db.in_transaction:
                                db.execute("BEGIN IMMEDIATE")
                    lock_pool(db, round_id=round_id)
                    if not db.execute("SELECT 1 FROM rounds WHERE id = ?", (round_id,)).fetchone():
                        self._send(HTTPStatus.NOT_FOUND, {"error": "Rodada não encontrada."})
                        return
                    old_round = db.execute(
                        "SELECT name, date_range, prize_cents, status, competition_id "
                        "FROM rounds WHERE id = ?",
                        (round_id,),
                    ).fetchone()
                    if old_round["competition_id"] is not None:
                        prize_cents = 0
                    settled = get_pool_settlement(db, round_id=round_id)
                    if settled:
                        if status == old_round["status"] and prize_cents == old_round["prize_cents"] and name == old_round["name"] and date_range == old_round["date_range"]:
                            self._send(HTTPStatus.OK, {"ok": True, "alreadySettled": True, "settlement": settlement_info(settled)})
                        else:
                            self._send(HTTPStatus.CONFLICT, {"error": "Bolão liquidado. O encerramento e os valores não podem ser alterados."})
                        return
                    if db.execute("SELECT 1 FROM prize_payouts WHERE round_id=? LIMIT 1", (round_id,)).fetchone() and status != old_round["status"]:
                        self._send(HTTPStatus.CONFLICT, {"error": "Reverta as premiações antes de iniciar novamente a rodada."})
                        return
                    if prize_cents != old_round["prize_cents"] and db.execute("SELECT 1 FROM payments WHERE round_id=? AND paid=1 LIMIT 1",(round_id,)).fetchone():
                        self._send(HTTPStatus.CONFLICT, {"error": "O valor da inscrição não pode mudar depois de pagamentos confirmados."})
                        return
                    closing = status == "finished" and old_round["status"] == "active"
                    if closing:
                        require_pool_results(db, round_id)
                    if status == "active" and old_round["competition_id"] is None:
                        archive_unfunded_other_weeklies(db, round_id)
                    db.execute(
                        """
                        UPDATE rounds SET name = ?, date_range = ?, prize_cents = ?, status = ?
                        WHERE id = ?
                        """,
                        (name, date_range, prize_cents, status, round_id),
                    )
                    self._record_admin_audit(
                        db,
                        "updated",
                        "round",
                        round_id,
                        {
                            "nameBefore": old_round["name"],
                            "nameAfter": name,
                            "statusBefore": old_round["status"],
                            "statusAfter": status,
                            "dateRange": date_range,
                            "prizeCents": prize_cents,
                        },
                    )
                    if closing and old_round["competition_id"] is None:
                        receipt, winners = settle_pool(db, round_id, None, self._audit_actor)
            except SettlementError as exc:
                self._send(HTTPStatus.CONFLICT, {"error": str(exc)})
                return
            except DB_INTEGRITY_ERRORS:
                self._send(HTTPStatus.CONFLICT, {"error": "A liquidação não foi concluída; nenhum crédito parcial foi registrado."})
                return
            notify_settlement_winners(winners)
            self._send(HTTPStatus.OK, {"ok": True, "settlement": receipt})
            return

        match_update = re.fullmatch(r"/api/admin/matches/(\d+)", path)
        if match_update:
            match_id = int(match_update.group(1))
            starts_at = normalize_datetime(body.get("startsAt"))
            home = body.get("home")
            away = body.get("away")
            home_result, away_result = body.get("homeResult"), body.get("awayResult")
            cancelled_value = body.get("cancelled")
            is_final_value = body.get("isFinal")
            sofascore_id = body.get("sofascoreId")
            if sofascore_id is not None and not isinstance(sofascore_id, str):
                self._send(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "O ID da API-Football deve ser um texto."},
                )
                return
            if "cancelled" in body and not isinstance(cancelled_value, bool):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "O status de anulação é inválido."})
                return
            if "isFinal" in body and not isinstance(is_final_value, bool):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "A seleção da partida final é inválida."})
                return
            tournament_id = body.get("tournamentId")
            if "tournamentId" in body and tournament_id is not None and (
                not isinstance(tournament_id, int)
                or isinstance(tournament_id, bool)
                or tournament_id <= 0
            ):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Escolha um torneio válido."})
                return
            if (home_result is None) != (away_result is None):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Informe os dois placares do resultado ou deixe ambos vazios."})
                return
            if home_result is not None and (not valid_score(home_result) or not valid_score(away_result)):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Os resultados devem ser números inteiros de 0 a 20."})
                return
            if not starts_at or not isinstance(home, str) or not isinstance(away, str) or home == away:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Confira os times e a data da partida."})
                return
            with connect_db() as db:
                scope=db.execute("SELECT round_id FROM matches WHERE id=?", (match_id,)).fetchone()
                if scope is None:
                    self._send(HTTPStatus.NOT_FOUND, {"error":"Partida não encontrada."})
                    return
                lock_pool(db, round_id=scope["round_id"])
                if get_pool_settlement(db, round_id=scope["round_id"]):
                    self._send(HTTPStatus.CONFLICT, {"error": "Bolão liquidado. Os resultados e dados das partidas estão protegidos."})
                    return
                if isinstance(db, PostgresConnection):
                    db.execute("SELECT id FROM matches WHERE id=? FOR UPDATE", (match_id,)).fetchone()
                elif not db.in_transaction:
                    db.execute("BEGIN IMMEDIATE")
                existing = db.execute(
                    """
                    SELECT round_id, starts_at, home_team, away_team, tournament_id,
                           home_result, away_result, result_updated_at,
                           cancelled, is_final, sofascore_id
                    FROM matches WHERE id = ?
                    """,
                    (match_id,),
                ).fetchone()
                if existing is None:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "Partida não encontrada."})
                    return
                if cancelled_value is not True and home_result is not None and not match_has_started(starts_at) and (home_result != existing["home_result"] or away_result != existing["away_result"]):
                    self._send(HTTPStatus.CONFLICT, {"error": "O resultado oficial só pode ser registrado após o início da partida."})
                    return
                if match_has_started(existing["starts_at"]) and not match_has_started(starts_at):
                    self._send(HTTPStatus.CONFLICT, {"error": "Uma partida já iniciada não pode voltar a aceitar palpites. Anule-a e cadastre outra se necessário."})
                    return
                if (existing["home_result"] is not None or existing["away_result"] is not None) and not match_has_started(starts_at):
                    self._send(HTTPStatus.CONFLICT, {"error": "Uma partida com resultado não pode ser reaberta."})
                    return
                cancelled = (
                    cancelled_value
                    if "cancelled" in body
                    else bool(existing["cancelled"])
                )
                is_final = (
                    is_final_value
                    if "isFinal" in body
                    else bool(existing["is_final"])
                )
                if cancelled:
                    is_final = False
                if is_final and not bool(existing["is_final"]):
                    round_row = db.execute(
                        "SELECT status, scoring_version FROM rounds WHERE id = ?",
                        (existing["round_id"],),
                    ).fetchone()
                    deadline = round_payment_deadline(db, existing["round_id"])
                    if round_row["scoring_version"] < CURRENT_SCORING_VERSION:
                        self._send(
                            HTTPStatus.CONFLICT,
                            {"error": "A partida final está disponível apenas nas novas rodadas."},
                        )
                        return
                    if round_row["status"] != "active" or (
                        deadline is not None and match_has_started(deadline)
                    ):
                        self._send(
                            HTTPStatus.CONFLICT,
                            {"error": "Defina a partida final antes do início do primeiro jogo."},
                        )
                        return
                    if db.execute(
                        "SELECT 1 FROM matches WHERE round_id = ? AND id != ? "
                        "AND is_final = TRUE AND cancelled = FALSE LIMIT 1",
                        (existing["round_id"], match_id),
                    ).fetchone():
                        self._send(
                            HTTPStatus.CONFLICT,
                            {"error": "Já existe uma partida final nesta rodada."},
                        )
                        return
                elif bool(existing["is_final"]) and not is_final and not cancelled:
                    deadline = round_payment_deadline(db, existing["round_id"])
                    round_status = db.execute(
                        "SELECT status FROM rounds WHERE id = ?",
                        (existing["round_id"],),
                    ).fetchone()["status"]
                    if round_status != "active" or (
                        deadline is not None and match_has_started(deadline)
                    ):
                        self._send(
                            HTTPStatus.CONFLICT,
                            {"error": "A partida final não pode ser alterada após o início da rodada."},
                        )
                        return
                changes_outcome = (bool(existing["cancelled"]) != cancelled
                    or home_result != existing["home_result"] or away_result != existing["away_result"]
                    or home != existing["home_team"] or away != existing["away_team"]
                    or datetime_utc_sort_key(starts_at) != datetime_utc_sort_key(existing["starts_at"]))
                if changes_outcome and db.execute(
                    """SELECT 1 FROM prize_payouts p JOIN rounds pr ON pr.id=p.round_id
                       JOIN rounds r ON r.id=?
                       WHERE pr.id=r.id OR (r.competition_id IS NOT NULL AND pr.competition_id=r.competition_id)
                       LIMIT 1""",
                    (existing["round_id"],),
                ).fetchone():
                    self._send(
                        HTTPStatus.CONFLICT,
                        {
                            "error": (
                                "Reverta os prêmios já registrados antes de alterar "
                                "o resultado ou dados desta partida."
                            )
                        },
                    )
                    return
                if cancelled:
                    home_result, away_result = None, None
                result_updated_at = existing["result_updated_at"]
                if home_result is None:
                    result_updated_at = None
                elif (
                    home_result != existing["home_result"]
                    or away_result != existing["away_result"]
                ):
                    result_updated_at = datetime.now(timezone.utc).isoformat()
                active_teams = {
                    row["name"]
                    for row in db.execute("SELECT name FROM teams")
                }
                legacy_teams = {existing["home_team"], existing["away_team"]}
                if (
                    home not in active_teams | legacy_teams
                    or away not in active_teams | legacy_teams
                ):
                    self._send(HTTPStatus.BAD_REQUEST, {"error": "Escolha times cadastrados no bolão."})
                    return
                if "tournamentId" not in body:
                    tournament_id = existing["tournament_id"]
                if tournament_id is not None and not db.execute(
                    "SELECT 1 FROM tournaments WHERE id = ?", (tournament_id,)
                ).fetchone():
                    self._send(HTTPStatus.BAD_REQUEST, {"error": "Escolha um torneio cadastrado."})
                    return
                cursor = db.execute(
                    """
                    UPDATE matches
                    SET starts_at = ?, tournament_id = ?, home_team = ?, away_team = ?,
                        home_result = ?, away_result = ?, result_updated_at = ?,
                        cancelled = ?, is_final = ?, sofascore_id = ?
                    WHERE id = ?
                    """,
                    (
                        starts_at, tournament_id, home, away,
                        home_result, away_result, result_updated_at,
                        cancelled, is_final, sofascore_id, match_id,
                    ),
                )
                if cursor.rowcount == 0:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "Partida não encontrada."})
                    return
                if cancelled and not match_has_started(existing["starts_at"]):
                    db.execute(
                        "DELETE FROM round_boosters WHERE round_id = ? AND match_id = ?",
                        (existing["round_id"], match_id),
                    )
                self._record_admin_audit(
                    db,
                    (
                        "match_cancelled"
                        if cancelled and not existing["cancelled"]
                        else "match_reinstated"
                        if not cancelled and existing["cancelled"]
                        else "result_saved"
                        if home_result is not None
                        else "updated"
                    ),
                    "match",
                    match_id,
                    {
                        "roundId": existing["round_id"],
                        "home": home,
                        "away": away,
                        "startsAt": starts_at,
                        "resultBefore": [existing["home_result"], existing["away_result"]],
                        "resultAfter": [home_result, away_result],
                        "cancelledBefore": bool(existing["cancelled"]),
                        "cancelledAfter": cancelled,
                        "isFinalBefore": bool(existing["is_final"]),
                        "isFinalAfter": is_final,
                    },
                )
            self._send(HTTPStatus.OK, {"ok": True})
            return

        payment_update = re.fullmatch(r"/api/admin/payments/(\d+)/(\d+)", path)
        if payment_update:
            round_id, user_id = map(int, payment_update.groups())
            paid = body.get("paid")
            if not isinstance(paid, bool):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "O status de pagamento é inválido."})
                return
            with connect_db() as db:
                lock_pool(db, round_id=round_id)
                round_row = db.execute(
                    "SELECT id, name, status, competition_id, prize_cents FROM rounds WHERE id = ?",
                    (round_id,),
                ).fetchone()
                if round_row is None:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "Rodada não encontrada."})
                    return
                if round_row["competition_id"] is not None:
                    self._send(
                        HTTPStatus.CONFLICT,
                        {
                            "error": (
                                "Campeonatos por temporada têm uma única inscrição; "
                                "confirme o pagamento na lista de participantes do campeonato."
                            )
                        },
                    )
                    return
                if not db.execute(
                    "SELECT 1 FROM users WHERE id = ? AND role = 'player'", (user_id,)
                ).fetchone():
                    self._send(HTTPStatus.NOT_FOUND, {"error": "Participante não encontrado."})
                    return
                lock_wallet(db, user_id)
                existing_payment = db.execute(
                    """
                    SELECT paid, paid_at FROM payments
                    WHERE round_id = ? AND user_id = ?
                    """,
                    (round_id, user_id),
                ).fetchone()
                old_paid = bool(existing_payment and existing_payment["paid"])
                deadline = round_payment_deadline(db, round_id)
                already_eligible = bool(
                    existing_payment
                    and payment_is_eligible(
                        bool(existing_payment["paid"]),
                        existing_payment["paid_at"],
                        deadline,
                    )
                )
                if paid and not already_eligible and (
                    round_row["status"] != "active"
                    or (deadline is not None and match_has_started(deadline))
                ):
                    self._send(
                        HTTPStatus.CONFLICT,
                        {"error": "O prazo para confirmar pagamentos terminou no início do primeiro jogo."},
                    )
                    return
                if get_pool_settlement(db, round_id=round_id):
                    if old_paid == paid:
                        self._send(HTTPStatus.OK, {"ok": True})
                    else:
                        self._send(HTTPStatus.CONFLICT, {"error": "Bolão já liquidado."})
                    return
                entry_reference = f"entry:round:{round_id}:{user_id}"
                if old_paid and not paid and (round_row["status"] != "active" or (deadline is not None and match_has_started(deadline))):
                    self._send(HTTPStatus.CONFLICT, {"error": "O prazo para alterar inscrições terminou no início do primeiro jogo."})
                    return
                if paid and not old_paid:
                    debited = debit_wallet_for_entry(
                        db, user_id, int(round_row["prize_cents"]), entry_reference,
                        f"Inscrição no bolão {round_row['name']}", self._audit_actor[0],
                    )
                    if not debited:
                        available_cents = wallet_balance_cents(db, user_id)
                        self._send(HTTPStatus.CONFLICT, {"error": (
                            "Não é possível confirmar a inscrição: saldo insuficiente. "
                            f"Disponível: R$ {available_cents / 100:.2f}; "
                            f"necessário: R$ {int(round_row['prize_cents']) / 100:.2f}."
                        )})
                        return
                elif not paid and old_paid:
                    db.execute(
                        "DELETE FROM wallet_transactions WHERE reference_key = ?",
                        (entry_reference,),
                    )
                paid_at = (
                    existing_payment["paid_at"]
                    if paid and existing_payment and existing_payment["paid"]
                    else datetime.now(timezone.utc).isoformat() if paid else None
                )
                db.execute(
                    """
                    INSERT INTO payments(round_id, user_id, paid, paid_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(round_id, user_id) DO UPDATE SET
                        paid = excluded.paid, paid_at = excluded.paid_at
                    """,
                    (round_id, user_id, int(paid), paid_at),
                )
                if old_paid != paid:
                    self._record_admin_audit(
                        db,
                        "payment_confirmed" if paid else "payment_reverted",
                        "payment",
                        f"{round_id}:{user_id}",
                        {"roundId": round_id, "userId": user_id},
                    )
            if old_paid != paid:
                send_push("player_entry",user_id)
            self._send(HTTPStatus.OK, {"ok": True})
            return
        self._send(HTTPStatus.NOT_FOUND, {"error": "Ação administrativa não encontrada."})

    def _admin_delete(self, path: str) -> None:
        competition_match = re.fullmatch(r"/api/admin/competitions/(\d+)", path)
        if competition_match:
            competition_id = int(competition_match.group(1))
            with connect_db() as db:
                competition = db.execute(
                    "SELECT name, season FROM competitions WHERE id = ?",
                    (competition_id,),
                ).fetchone()
                if competition is None:
                    self._send(
                        HTTPStatus.NOT_FOUND,
                        {"error": "Campeonato não encontrado."},
                    )
                    return
                round_count = db.execute(
                    "SELECT COUNT(*) FROM rounds WHERE competition_id = ?",
                    (competition_id,),
                ).fetchone()[0]
                participant_count = db.execute(
                    """
                    SELECT COUNT(*) FROM competition_participants
                    WHERE competition_id = ?
                    """,
                    (competition_id,),
                ).fetchone()[0]
                if round_count or participant_count:
                    self._send(
                        HTTPStatus.CONFLICT,
                        {
                            "error": (
                                "Só é possível excluir um campeonato sem rodadas "
                                "e sem solicitações de inscrição."
                            )
                        },
                    )
                    return
                db.execute(
                    "DELETE FROM competitions WHERE id = ?", (competition_id,)
                )
                self._record_admin_audit(
                    db,
                    "deleted",
                    "competition",
                    competition_id,
                    {
                        "name": competition["name"],
                        "season": competition["season"],
                    },
                )
            self._send(HTTPStatus.OK, {"ok": True})
            return

        tournament_match = re.fullmatch(r"/api/admin/tournaments/(\d+)", path)
        if tournament_match:
            tournament_id = int(tournament_match.group(1))
            with connect_db() as db:
                tournament = db.execute(
                    "SELECT name FROM tournaments WHERE id = ?", (tournament_id,)
                ).fetchone()
                cursor = db.execute(
                    "DELETE FROM tournaments WHERE id = ?",
                    (tournament_id,),
                )
                if cursor.rowcount == 0:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "Torneio não encontrado."})
                    return
                self._record_admin_audit(
                    db, "deleted", "tournament", tournament_id,
                    {"name": tournament["name"]},
                )
            self._send(HTTPStatus.OK, {"ok": True})
            return

        round_match = re.fullmatch(r"/api/admin/rounds/(\d+)", path)
        if round_match:
            round_id = int(round_match.group(1))
            with connect_db() as db:
                lock_pool(db, round_id=round_id)
                round_row = db.execute(
                    """
                    SELECT name, date_range, competition_id
                    FROM rounds WHERE id = ?
                    """,
                    (round_id,),
                ).fetchone()
                if round_row is None:
                    self._send(
                        HTTPStatus.NOT_FOUND,
                        {"error": "Rodada não encontrada."},
                    )
                    return
                if get_pool_settlement(db, round_id=round_id):
                    self._send(HTTPStatus.CONFLICT, {"error": "Bolão liquidado. Preserve o histórico financeiro."})
                    return
                if round_row["competition_id"] is not None and db.execute(
                    """
                    SELECT 1 FROM competition_participants
                    WHERE competition_id = ? LIMIT 1
                    """,
                    (round_row["competition_id"],),
                ).fetchone():
                    self._send(
                        HTTPStatus.CONFLICT,
                        {
                            "error": (
                                "Não é possível excluir uma rodada de uma temporada "
                                "que já tem solicitações de inscrição."
                            )
                        },
                    )
                    return
                if db.execute("SELECT 1 FROM prize_payouts WHERE round_id=? LIMIT 1",(round_id,)).fetchone() or db.execute(
                    "SELECT 1 FROM wallet_transactions WHERE kind='entry' AND reference_key LIKE ? LIMIT 1",
                    (f"entry:round:{round_id}:%",),
                ).fetchone():
                    self._send(HTTPStatus.CONFLICT, {"error": "A rodada possui registros financeiros. Preserve o histórico e encerre a rodada."})
                    return
                cursor = db.execute(
                    "DELETE FROM rounds WHERE id = ?", (round_id,)
                )
                if cursor.rowcount == 0:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "Rodada não encontrada."})
                    return
                self._record_admin_audit(
                    db,
                    "deleted",
                    "round",
                    round_id,
                    {"name": round_row["name"], "dateRange": round_row["date_range"]},
                )
            self._send(HTTPStatus.OK, {"ok": True})
            return

        team_match = re.fullmatch(r"/api/admin/teams/(\d+)", path)
        if team_match:
            team_id = int(team_match.group(1))
            with connect_db() as db:
                team = db.execute(
                    "SELECT name FROM teams WHERE id = ?", (team_id,)
                ).fetchone()
                cursor = db.execute(
                    "DELETE FROM teams WHERE id = ?", (team_id,)
                )
                if cursor.rowcount == 0:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "Time não encontrado."})
                    return
                self._record_admin_audit(
                    db, "deleted", "team", team_id, {"name": team["name"]}
                )
            self._send(HTTPStatus.OK, {"ok": True})
            return

        member_match = re.fullmatch(r"/api/admin/members/(\d+)", path)
        if member_match:
            user_id = int(member_match.group(1))
            with connect_db() as db:
                member = db.execute(
                    "SELECT name, email FROM users WHERE id = ? AND role = 'player'",
                    (user_id,),
                ).fetchone()
                lock_wallet(db, user_id)
                if db.execute("SELECT 1 FROM wallet_withdrawals WHERE user_id = ? LIMIT 1", (user_id,)).fetchone():
                    self._send(HTTPStatus.CONFLICT, {"error": "Este participante tem histórico de saques. Bloqueie a conta em vez de excluir o registro financeiro."})
                    return
                if db.execute("SELECT 1 FROM wallet_transactions WHERE user_id=? AND kind IN ('deposit','entry','prize') LIMIT 1",(user_id,)).fetchone() or db.execute("SELECT 1 FROM wallet_deposits WHERE user_id=? LIMIT 1",(user_id,)).fetchone():
                    self._send(HTTPStatus.CONFLICT, {"error": "Este participante possui histórico financeiro. Bloqueie a conta em vez de excluí-la."})
                    return
                cursor = db.execute(
                    "DELETE FROM users WHERE id = ? AND role = 'player'",
                    (user_id,),
                )
                if cursor.rowcount == 0:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "Participante não encontrado."})
                    return
                self._record_admin_audit(
                    db,
                    "deleted",
                    "member",
                    user_id,
                    {"name": member["name"], "email": member["email"]},
                )
            self._send(HTTPStatus.OK, {"ok": True})
            return

        match = re.fullmatch(r"/api/admin/matches/(\d+)", path)
        if not match:
            self._send(HTTPStatus.NOT_FOUND, {"error": "Ação administrativa não encontrada."})
            return
        match_id = int(match.group(1))
        with connect_db() as db:
            scope=db.execute("SELECT round_id FROM matches WHERE id=?",(match_id,)).fetchone()
            if scope:
                lock_pool(db, round_id=scope["round_id"])
                if get_pool_settlement(db, round_id=scope["round_id"]):
                    self._send(HTTPStatus.CONFLICT, {"error": "Bolão liquidado. Não é possível excluir a partida."})
                    return
                if db.execute("SELECT 1 FROM prize_payouts p JOIN rounds pr ON pr.id=p.round_id JOIN rounds r ON r.id=? WHERE pr.id=r.id OR (r.competition_id IS NOT NULL AND pr.competition_id=r.competition_id) LIMIT 1",(scope["round_id"],)).fetchone():
                    self._send(HTTPStatus.CONFLICT, {"error":"Reverta as premiações antes de excluir a partida."})
                    return
            match_row = db.execute(
                "SELECT round_id, starts_at, home_team, away_team FROM matches WHERE id = ?",
                (match_id,),
            ).fetchone()
            if match_row is None:
                self._send(HTTPStatus.NOT_FOUND, {"error": "Partida não encontrada."})
                return
            if match_has_started(match_row["starts_at"]) and db.execute(
                "SELECT 1 FROM round_boosters WHERE match_id = ? LIMIT 1",
                (match_id,),
            ).fetchone():
                self._send(
                    HTTPStatus.CONFLICT,
                    {"error": "Não é possível excluir uma partida que já iniciou e está escolhida para o bônus 2×."},
                )
                return
            cursor = db.execute("DELETE FROM matches WHERE id = ?", (match_id,))
            if cursor.rowcount == 0:
                self._send(HTTPStatus.NOT_FOUND, {"error": "Partida não encontrada."})
                return
            self._record_admin_audit(
                db,
                "deleted",
                "match",
                match_id,
                {
                    "roundId": match_row["round_id"],
                    "home": match_row["home_team"],
                    "away": match_row["away_team"],
                },
            )
        self._send(HTTPStatus.OK, {"ok": True})

    def _support_get(self, path: str) -> None:
        user = self._require_user()
        if not user:
            return
        query = parse_qs(urlsplit(self.path).query)
        role = user["role"]
        if path == "/api/support/status":
            with connect_db() as db:
                snapshot = support_unread_snapshot(db, user)
                notices = admin_notification_summary(db) if role == "admin" else None
            self._send(HTTPStatus.OK, {"unreadCount": snapshot["count"], "latestUnreadId":snapshot["latestId"],
                "availability": support_availability(), **({"adminNotifications":notices} if notices is not None else {})})
            return
        if path == "/api/support/inbox":
            if role != "admin":
                self._send(HTTPStatus.FORBIDDEN, {"error": "Acesso exclusivo para administradores."})
                return
            search = query.get("q", [""])[0].strip().lower()[:100]
            try:
                page = int(query.get("page", ["1"])[0])
                if not 1 <= page <= 10000:
                    raise ValueError
            except ValueError:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Página inválida."})
                return
            inbox_filter = query.get("status", ["all"])[0]
            if inbox_filter not in ("all","open","closed"):
                self._send(HTTPStatus.BAD_REQUEST, {"error":"Filtro de atendimento inválido."})
                return
            # Search also includes participants with no previous conversation,
            # so the administrator can initiate a private message.
            params = []
            where = "u.role='player' AND t.latest_id IS NOT NULL"
            if search:
                where = "u.role='player' AND (LOWER(u.name) LIKE ? ESCAPE '!' OR LOWER(u.email) LIKE ? ESCAPE '!')"
                like = "%" + search.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
                params.extend((like, like))
            if inbox_filter == "open":
                where += " AND sc.closed_at IS NULL"
            elif inbox_filter == "closed":
                where += " AND sc.closed_at IS NOT NULL"
            with connect_db() as db:
                rows = db.execute(f"""SELECT u.id,u.name,u.email,u.is_blocked,t.latest_id,
                    COALESCE(t.unread,0) AS unread,m.sender_role,m.topic,sc.closed_at,
                    SUBSTR(m.message,1,120) AS preview,m.created_at
                    FROM users u LEFT JOIN (
                        SELECT user_id,MAX(id) AS latest_id,
                            SUM(CASE WHEN sender_role='player' AND read_at IS NULL THEN 1 ELSE 0 END) AS unread
                        FROM support_messages GROUP BY user_id
                    ) t ON t.user_id=u.id
                    LEFT JOIN support_messages m ON m.id=t.latest_id
                    LEFT JOIN support_conversations sc ON sc.user_id=u.id
                    WHERE {where}
                    ORDER BY CASE WHEN COALESCE(t.unread,0)>0 THEN 0 ELSE 1 END,
                        COALESCE(t.latest_id,0) DESC, LOWER(u.name),u.id
                    LIMIT 21 OFFSET ?""", (*params, (page-1)*20)).fetchall()
                snapshot = support_unread_snapshot(db, user)
                notices = admin_notification_summary(db)
            self._send(HTTPStatus.OK, {"unreadCount": snapshot["count"], "latestUnreadId":snapshot["latestId"],
                "adminNotifications":notices, "availability": support_availability(), "page": page, "hasMore": len(rows)>20,
                "threads": [{"userId":r["id"],"name":r["name"],"email":r["email"],
                             "blocked":bool(r["is_blocked"]),"unreadCount":int(r["unread"] or 0),
                             "lastId":r["latest_id"],"senderRole":r["sender_role"],
                             "topic":r["topic"],"preview":r["preview"],"createdAt":r["created_at"],
                             "status":"closed" if r["closed_at"] else "open","closedAt":r["closed_at"]}
                            for r in rows[:20]]})
            return
        match = re.fullmatch(r"/api/support/conversation/(\d{1,12})", path)
        if path == "/api/support/messages" and role == "player":
            target = user["id"]
        elif match and role == "admin":
            target = int(match.group(1))
        else:
            self._send(HTTPStatus.FORBIDDEN, {"error":"Você não tem acesso a esta conversa."})
            return
        try:
            before = int(query.get("before", ["0"])[0])
            after = int(query.get("after", ["0"])[0])
            if min(before,after)<0 or max(before,after)>2**63-1 or (before and after):
                raise ValueError
            raw_receipts = query.get("receipts", [""])[0]
            receipt_ids = []
            if raw_receipts:
                pieces = raw_receipts.split(",")
                if len(pieces) > 40 or any(not re.fullmatch(r"[0-9]{1,19}", piece) for piece in pieces):
                    raise ValueError
                receipt_ids = list(set(int(piece) for piece in pieces))
                if any(not 1 <= ident <= 2**63-1 for ident in receipt_ids):
                    raise ValueError
        except ValueError:
            self._send(HTTPStatus.BAD_REQUEST, {"error":"Filtro de mensagens inválido."})
            return
        with connect_db() as db:
            participant = db.execute("SELECT id,name,email,is_blocked FROM users WHERE id=? AND role='player'", (target,)).fetchone()
            if not participant:
                self._send(HTTPStatus.NOT_FOUND, {"error":"Participante não encontrado."})
                return
            condition = " AND id<?" if before else " AND id>?" if after else ""
            params = (target, before or after) if condition else (target,)
            order = "ASC" if after else "DESC"
            rows = db.execute(f"SELECT id,sender_role,topic,message,created_at,read_at,agent_alias,next_service_at FROM support_messages WHERE user_id=?{condition} ORDER BY id {order} LIMIT 41", params).fetchall()
            # Poll only the caller's pending outgoing message IDs, not the full history.
            receipts = []
            if receipt_ids:
                placeholders = ",".join("?" for _ in receipt_ids)
                receipts = [{"id":r["id"],"readAt":r["read_at"]} for r in db.execute(
                    f"SELECT id,read_at FROM support_messages WHERE user_id=? AND sender_role=? AND read_at IS NOT NULL AND id IN ({placeholders})",
                    (target,role,*receipt_ids)).fetchall()]
            alias_info = {}
            if role == "admin" and not before and not after:
                previous_alias = db.execute("""SELECT agent_alias FROM support_messages
                    WHERE user_id=? AND sender_role='admin' AND agent_alias IS NOT NULL
                    ORDER BY id DESC LIMIT 1""", (target,)).fetchone()
                alias = previous_alias["agent_alias"] if previous_alias else None
                alias_info = {"agentAliases":{"male":SUPPORT_AGENT_MALE_ALIASES,"female":SUPPORT_AGENT_FEMALE_ALIASES},
                              "suggestedAgentAlias":alias if alias in SUPPORT_AGENT_ALIASES else support_default_alias(target)}
            count = support_unread_count(db, user)
            conversation = support_conversation_state(db,target)
        messages = rows[:40] if after else list(reversed(rows[:40]))
        self._send(HTTPStatus.OK, {"messages":[support_message_payload(r) for r in messages],
            "hasMore":len(rows)>40, "unreadCount":count, "receipts":receipts,
            "availability":support_availability(), "conversation":conversation, **alias_info,
            **({"participant":{"id":participant["id"],"name":participant["name"],"email":participant["email"],
                                 "blocked":bool(participant["is_blocked"])}} if role=="admin" else {})})

    def _push_post(self, path: str) -> None:
        user = self._require_user()
        if not user:
            return
        token = self._cookie("futscores_session")
        try:
            body = self._json_body()
        except ValueError as exc:
            self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        if path not in ("/api/push/status", "/api/push/subscribe", "/api/push/unsubscribe", "/api/push/test"):
            self._send(HTTPStatus.NOT_FOUND, {"error":"Rota não encontrada."})
            return
        config = push_config()
        endpoint = body.get("endpoint")
        if path == "/api/push/status":
            enabled = False
            if config and valid_push_endpoint(endpoint):
                with connect_db() as db:
                    enabled = bool(db.execute("SELECT 1 FROM push_subscriptions WHERE endpoint=? AND session_token=? AND vapid_key=?",
                        (endpoint,token,config["public"])).fetchone())
            self._send(HTTPStatus.OK, {"configured":bool(config),"publicKey":config["public"] if config else None,"enabled":enabled})
            return
        if path == "/api/push/unsubscribe":
            with connect_db() as db:
                db.execute("DELETE FROM push_subscriptions WHERE session_token=?", (token,))
            self._send(HTTPStatus.OK, {"ok":True})
            return
        if not config:
            self._send(HTTPStatus.SERVICE_UNAVAILABLE, {"error":"Notificações push ainda não configuradas."})
            return
        if not auth_rate_allowed([("push:"+path+":"+str(user["id"]),60,12 if path == "/api/push/subscribe" else 3)]):
            self._send(HTTPStatus.TOO_MANY_REQUESTS, {"error":"Aguarde um minuto antes de tentar novamente."})
            return
        if path == "/api/push/test":
            if not valid_push_endpoint(endpoint):
                self._send(HTTPStatus.BAD_REQUEST, {"error":"Ative as notificações primeiro."})
                return
            with connect_db() as db:
                enabled = db.execute("SELECT 1 FROM push_subscriptions WHERE endpoint=? AND session_token=? AND vapid_key=?", (endpoint,token,config["public"])).fetchone()
            if enabled and send_push("test",user["id"],token):
                self._send(HTTPStatus.OK, {"ok":True})
            else:
                self._send(HTTPStatus.SERVICE_UNAVAILABLE, {"error":"Não foi possível entregar o teste. Confira a permissão ou reative as notificações."})
            return
        try:
            endpoint, public, auth = parse_push_subscription(body)
        except (ValueError, binascii.Error):
            self._send(HTTPStatus.BAD_REQUEST, {"error":"Inscrição de notificações inválida ou navegador incompatível."})
            return
        now = int(time.time())
        try:
            with connect_db() as db:
                locked_auth_user(db,user["id"])
                if not db.execute("SELECT 1 FROM sessions WHERE token=? AND user_id=? AND expires_at>?",(token,user["id"],now)).fetchone():
                    self._send(HTTPStatus.UNAUTHORIZED, {"error":"Entre novamente na sua conta."})
                    return
                saved = db.execute("SELECT p256dh,auth FROM push_subscriptions WHERE endpoint=?",(endpoint,)).fetchone()
                if saved and (saved["p256dh"] != public or saved["auth"] != auth):
                    self._send(HTTPStatus.CONFLICT, {"error":"Inscrição do dispositivo inválida. Desative e reative as notificações."})
                    return
                count = db.execute("""SELECT COUNT(*) FROM push_subscriptions ps JOIN sessions s ON s.token=ps.session_token
                    WHERE s.user_id=? AND s.expires_at>? AND ps.session_token<>? AND ps.endpoint<>?""",(user["id"],now,token,endpoint)).fetchone()[0]
                if count >= PUSH_DEVICE_LIMIT:
                    self._send(HTTPStatus.CONFLICT, {"error":"Limite de 5 dispositivos ativos. Desative as notificações em outro dispositivo ou encerre outras sessões."})
                    return
                db.execute("DELETE FROM push_subscriptions WHERE session_token=? AND endpoint<>?",(token,endpoint))
                row = db.execute("""INSERT INTO push_subscriptions(endpoint,session_token,p256dh,auth,vapid_key,updated_at)
                    VALUES (?,?,?,?,?,?) ON CONFLICT(endpoint) DO UPDATE SET session_token=excluded.session_token,vapid_key=excluded.vapid_key,updated_at=excluded.updated_at
                    WHERE push_subscriptions.p256dh=excluded.p256dh AND push_subscriptions.auth=excluded.auth RETURNING endpoint""",
                    (endpoint,token,public,auth,config["public"],now)).fetchone()
                if not row:
                    raise ValueError("Inscrição concorrente.")
        except (ValueError, *DB_INTEGRITY_ERRORS):
            self._send(HTTPStatus.CONFLICT, {"error":"Não foi possível vincular este dispositivo. Tente novamente."})
            return
        self._send(HTTPStatus.OK, {"ok":True,"enabled":True})

    def _support_post(self, path: str) -> None:
        user = self._require_user()
        if not user:
            return
        role = user["role"]
        lifecycle = re.fullmatch(r"/api/support/conversation/(\d{1,12})/(close|reopen)", path)
        if lifecycle:
            if role != "admin":
                self._send(HTTPStatus.FORBIDDEN, {"error":"Somente a administração pode encerrar ou reabrir atendimentos."})
                return
            target, action = int(lifecycle.group(1)), lifecycle.group(2)
            try:
                body = self._json_body()
            except ValueError as exc:
                self._send(HTTPStatus.BAD_REQUEST, {"error":str(exc)})
                return
            expected_id, expected_revision = body.get("lastId"), body.get("revision")
            if any(type(value) is not int or not 0 <= value <= 2**63-1 for value in (expected_id,expected_revision)):
                self._send(HTTPStatus.BAD_REQUEST, {"error":"Atualize a conversa antes de alterar o atendimento."})
                return
            with connect_db() as db:
                if not db.execute("SELECT id FROM users WHERE id=? AND role='player'", (target,)).fetchone():
                    self._send(HTTPStatus.NOT_FOUND, {"error":"Participante não encontrado."})
                    return
                lock_support_conversation(db,target)
                current = support_conversation_state(db,target)
                latest = db.execute("SELECT COALESCE(MAX(id),0) FROM support_messages WHERE user_id=?", (target,)).fetchone()[0]
                if current["revision"] != expected_revision or latest != expected_id:
                    self._send(HTTPStatus.CONFLICT, {"error":"A conversa foi atualizada. Confira as mensagens e tente novamente.","conversation":current})
                    return
                if not latest:
                    self._send(HTTPStatus.CONFLICT, {"error":"Ainda não existe atendimento para encerrar."})
                    return
                should_close = action == "close"
                if should_close != (current["status"] == "closed"):
                    # Do not mark unread messages as read just because a thread was closed.
                    if should_close and db.execute("SELECT 1 FROM support_messages WHERE user_id=? AND sender_role='player' AND read_at IS NULL LIMIT 1", (target,)).fetchone():
                        self._send(HTTPStatus.CONFLICT, {"error":"Leia as mensagens pendentes antes de encerrar o atendimento."})
                        return
                    db.execute("UPDATE support_conversations SET closed_at=?,closed_by=?,revision=revision+1 WHERE user_id=?",
                        (support_clock().isoformat() if should_close else None, user["id"] if should_close else None, target))
                conversation = support_conversation_state(db,target)
            self._send(HTTPStatus.OK, {"conversation":conversation})
            return
        match = re.fullmatch(r"/api/support/conversation/(\d{1,12})(/read)?", path)
        own = re.fullmatch(r"/api/support/messages(/read)?", path)
        if own and role == "player":
            target, reading = user["id"], bool(own.group(1))
        elif match and role == "admin":
            target, reading = int(match.group(1)), bool(match.group(2))
        else:
            self._send(HTTPStatus.FORBIDDEN, {"error":"Você não tem acesso a esta conversa."})
            return
        try:
            body = self._json_body()
        except ValueError as exc:
            self._send(HTTPStatus.BAD_REQUEST, {"error":str(exc)})
            return
        opposite = "player" if role == "admin" else "admin"
        if reading:
            ids = body.get("ids")
            if not isinstance(ids,list) or not 1<=len(ids)<=40 or any(type(i) is not int or not 1<=i<=2**63-1 for i in ids):
                self._send(HTTPStatus.BAD_REQUEST, {"error":"Identificadores de mensagens inválidos."})
                return
            ids = list(set(ids))
            placeholders = ",".join("?" for _ in ids)
            read_at = support_clock().isoformat()
            with connect_db() as db:
                db.execute(f"""UPDATE support_messages SET read_at=?
                    WHERE user_id=? AND sender_role=? AND read_at IS NULL AND id IN ({placeholders})""",
                    (read_at,target,opposite,*ids))
                count = support_unread_count(db,user)
            self._send(HTTPStatus.OK, {"ok":True,"unreadCount":count,"readAt":read_at,"availability":support_availability()})
            return
        message, topic, key = body.get("message"), body.get("topic"), body.get("requestKey")
        if (not isinstance(message,str) or not 1<=len(message.strip())<=2000
                or any(ord(c)<32 and c not in "\n\r\t" or ord(c)==127 or 0xD800<=ord(c)<=0xDFFF for c in message)
                or not isinstance(topic,str) or topic not in SUPPORT_TOPICS
                or not isinstance(key,str) or not re.fullmatch(r"[a-fA-F0-9-]{20,64}",key)):
            self._send(HTTPStatus.BAD_REQUEST, {"error":"Escolha o assunto e escreva uma mensagem de até 2.000 caracteres."})
            return
        message = message.strip()
        requested_alias = body.get("agentAlias")
        if role == "admin" and requested_alias is not None and (
                not isinstance(requested_alias,str) or requested_alias not in SUPPORT_AGENT_ALIASES):
            self._send(HTTPStatus.BAD_REQUEST, {"error":"Escolha um nome de atendimento válido."})
            return
        # Check previously delivered requests before applying the spam limit.
        with connect_db() as db:
            previous = db.execute("SELECT * FROM support_messages WHERE sender_id=? AND request_key=?",(user["id"],key)).fetchone()
            retry_conversation = support_conversation_state(db,target) if previous else None
        if previous:
            if (previous["user_id"]!=target or previous["topic"]!=topic or previous["message"]!=message
                    or (role=="admin" and requested_alias is not None and previous["agent_alias"]!=requested_alias)):
                self._send(HTTPStatus.CONFLICT, {"error":"Identificador de envio já utilizado."})
                return
            self._send(HTTPStatus.OK, {"message":support_message_payload(previous),"availability":support_availability(),"conversation":retry_conversation})
            return
        hours = support_availability()
        if role == "admin" and not hours["open"]:
            self._send(HTTPStatus.CONFLICT, {"error":"Atendimento encerrado. As respostas são permitidas das 06h às 18h, todos os dias.",
                                            "code":"SUPPORT_CLOSED","availability":hours})
            return
        if not auth_rate_allowed([("support-minute:"+str(user["id"]),60,30 if role=="admin" else 12),
                                  ("support-hour:"+str(user["id"]),3600,300 if role=="admin" else 100)]):
            self._send(HTTPStatus.TOO_MANY_REQUESTS, {"error":"Muitas mensagens enviadas. Aguarde alguns minutos."})
            return
        with connect_db() as db:
            if not db.execute("SELECT id FROM users WHERE id=? AND role='player'",(target,)).fetchone():
                self._send(HTTPStatus.NOT_FOUND, {"error":"Participante não encontrado."})
                return
            lock_support_conversation(db,target)
            conversation = support_conversation_state(db,target)
            # Idempotent retransmissions must not reopen an already closed conversation.
            concurrent = db.execute("SELECT * FROM support_messages WHERE sender_id=? AND request_key=?", (user["id"],key)).fetchone()
            if concurrent:
                if (concurrent["user_id"]!=target or concurrent["topic"]!=topic or concurrent["message"]!=message
                        or (role=="admin" and requested_alias is not None and concurrent["agent_alias"]!=requested_alias)):
                    self._send(HTTPStatus.CONFLICT, {"error":"Identificador de envio já utilizado."})
                    return
                self._send(HTTPStatus.OK, {"message":support_message_payload(concurrent),"availability":support_availability(),"conversation":conversation})
                return
            if conversation["status"] == "closed" and role == "admin":
                self._send(HTTPStatus.CONFLICT, {"error":"Reabra o atendimento antes de enviar uma resposta.","conversation":conversation})
                return
            now = support_clock()
            hours = support_availability(now)
            if role == "admin" and not hours["open"]:
                self._send(HTTPStatus.CONFLICT, {"error":"Atendimento encerrado. As respostas são permitidas das 06h às 18h, todos os dias.",
                                                "code":"SUPPORT_CLOSED","availability":hours})
                return
            alias = (requested_alias or support_default_alias(target)) if role == "admin" else None
            next_service = hours["nextOpeningAt"] if role == "player" and not hours["open"] else None
            row = db.execute("""INSERT INTO support_messages(user_id,sender_id,sender_role,topic,message,request_key,created_at,agent_alias,next_service_at)
                VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(sender_id,request_key) DO NOTHING RETURNING *""",
                (target,user["id"],role,topic,message,key,now.isoformat(),alias,next_service)).fetchone()
            new_message = row is not None
            if row is None:
                row = db.execute("SELECT * FROM support_messages WHERE sender_id=? AND request_key=?",(user["id"],key)).fetchone()
            if (row["user_id"]!=target or row["topic"]!=topic or row["message"]!=message
                    or (role=="admin" and requested_alias is not None and row["agent_alias"]!=requested_alias)):
                self._send(HTTPStatus.CONFLICT, {"error":"Identificador de envio já utilizado."})
                return
            if conversation["status"] == "closed" and role == "player":
                db.execute("UPDATE support_conversations SET closed_at=NULL,closed_by=NULL,revision=revision+1 WHERE user_id=?", (target,))
                conversation = support_conversation_state(db,target)
        if new_message:
            send_push("player_support",target) if role == "admin" else send_push("admin_support")
        self._send(HTTPStatus.OK, {"message":support_message_payload(row),"availability":hours,"conversation":conversation})

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path.startswith("/api/support/"):
            self._support_get(path)
            return
        if path == "/institucional":
            try:
                content, version, _ = current_policy_document()
            except OSError:
                self._send(HTTPStatus.NOT_FOUND, {"error": "Página não encontrada."})
                return
            self._send(HTTPStatus.OK, content, "text/html; charset=utf-8", {
                "Cache-Control": "no-store", "X-Futscores-Policy-Version": version,
            })
            return
        live_match = re.fullmatch(r"/api/live-score/(\d{1,12})", path)
        if live_match:
            user = self._require_user()
            if user is None:
                return
            try:
                self._send(HTTPStatus.OK, get_authorized_live_score(live_match.group(1), user))
            except PermissionError as exc:
                self._send(HTTPStatus.FORBIDDEN, {"error": str(exc)})
            except ValueError as exc:
                self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except RuntimeError as exc:
                self._send(HTTPStatus.BAD_GATEWAY, {"error": str(exc)})
            return
        logo_match = re.fullmatch(r"/api/pool-logo/(competition|weekly)/(\d+)", path)
        if logo_match:
            kind, raw_id = logo_match.groups()
            key = public_cache_key(path)
            hit, generation = cached_public_get(key)
            if hit is None:
                table = "competitions" if kind == "competition" else "rounds"
                extra = "" if kind == "competition" else " AND competition_id IS NULL"
                with connect_db() as db:
                    row = db.execute(f"SELECT logo_data_url FROM {table} WHERE id=?{extra}", (int(raw_id),)).fetchone()
                try:
                    logo = normalize_pool_logo_data_url(row["logo_data_url"] if row else None)
                except ValueError:
                    logo = None
                if not logo:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "Logo não encontrada."})
                    return
                header, encoded = logo.split(",", 1)
                hit = (base64.b64decode(encoded), header[5:].split(";")[0])
                cached_public_put(key, hit, generation, 3600)
            self._send(HTTPStatus.OK, hit[0], hit[1], {"Cache-Control": "public, max-age=3600"})
            return
        public_pool_match = re.fullmatch(r"/api/public/boloes/(competition|weekly)/(\d+)", path)
        if public_pool_match:
            pool_kind, raw_pool_id = public_pool_match.groups()
            pool_id = int(raw_pool_id)
            compact = parse_qs(urlsplit(self.path).query).get("compact") == ["1"]
            key = public_cache_key(path, compact)
            hit, generation = cached_public_get(key) if compact else (None, 0)
            if hit is not None:
                self._send(HTTPStatus.OK, hit)
                return
            with connect_db() as db:
                crest_by_team = {
                    str(row["name"]).strip().casefold(): row["crest_url"]
                    for row in db.execute(
                        "SELECT name, crest_url FROM teams WHERE crest_url IS NOT NULL AND crest_url <> ''"
                    )
                }
                if pool_kind == "competition":
                    competition = db.execute(
                        f"SELECT {COMPETITION_FIELDS}, " + (pool_logo_projection("competition") if compact else "logo_data_url") + " FROM competitions WHERE id = ?", (pool_id,)
                    ).fetchone()
                    if competition is None:
                        self._send(HTTPStatus.NOT_FOUND, {"error": "Bolão não encontrado."})
                        return
                    rounds = db.execute(
                        f"SELECT {ROUND_FIELDS} FROM rounds WHERE competition_id = ? ORDER BY competition_round_number, id",
                        (pool_id,),
                    ).fetchall()
                    round_ids = [row["id"] for row in rounds]
                    preferred_id = preferred_competition_round_ids(db, {pool_id}).get(pool_id)
                    initial_round_number = next(
                        (r["competition_round_number"] for r in rounds if r["id"] == preferred_id), 1
                    )
                    matches = []
                    for round_row in rounds:
                        for match in db.execute(
                            """SELECT m.id, m.starts_at, m.home_team, m.away_team,
                                      m.home_result, m.away_result, m.cancelled,
                                      t.name AS tournament
                               FROM matches m LEFT JOIN tournaments t ON t.id = m.tournament_id
                               WHERE m.round_id = ? ORDER BY m.starts_at, m.id""",
                            (round_row["id"],),
                        ):
                            matches.append({
                                "roundName": round_row["name"],
                                "roundNumber": round_row["competition_round_number"],
                                "roundStatus": round_row["status"],
                                "id": match["id"], "startsAt": match["starts_at"],
                                "home": match["home_team"], "away": match["away_team"],
                                "homeCrestUrl": crest_by_team.get(str(match["home_team"] or "").strip().casefold()),
                                "awayCrestUrl": crest_by_team.get(str(match["away_team"] or "").strip().casefold()),
                                "homeResult": match["home_result"], "awayResult": match["away_result"],
                                "cancelled": bool(match["cancelled"]), "tournament": match["tournament"] or "",
                            })
                    financials = competition_financials(db, competition)
                    standings = make_competition_standings(db, competition)
                    if competition["status"] == "finished" and rounds:
                        actual_payouts = {
                            row["user_id"]: row["amount_cents"]
                            for row in db.execute(
                                "SELECT user_id, amount_cents FROM prize_payouts WHERE round_id = ?",
                                (rounds[-1]["id"],),
                            )
                        }
                        for entry in standings:
                            entry["payoutCents"] = actual_payouts.get(entry["id"], 0)
                        financials["prizePoolCents"] = sum(actual_payouts.values())
                    position_prizes = []
                    for place in range(1, 4):
                        winners_at_place = [x for x in standings if x["rank"] == place]
                        amount = sum(int(x.get("payoutCents", 0)) for x in winners_at_place)
                        position_prizes.append({"place": place, "amountCents": amount, "winnerCount": len(winners_at_place)})
                    detail = {
                        "kind": "competition", "id": competition["id"],
                        "name": competition["name"], "season": competition["season"],
                        "logoDataUrl": competition["logo_data_url"],
                        "status": competition["status"], "roundCount": competition["round_count"],
                        "entryFeeCents": competition["entry_fee_cents"],
                        "prizePoolCents": financials["prizePoolCents"],
                        "prizePoolIsActual": competition["status"] == "finished",
                        "positionPrizes": position_prizes,
                        "participantCount": financials["participantCount"],
                        "initialRoundNumber": initial_round_number,
                        "rounds": [{"id": r["id"], "name": r["name"], "number": r["competition_round_number"], "status": r["status"], "dateRange": r["date_range"]} for r in rounds],
                        "matches": matches,
                        "standings": [{"id": x["id"], "rank": x["rank"], "name": x["name"], "teamCrestUrl": crest_by_team.get(str(x.get("team") or "").strip().casefold()), "points": x["points"], "exact": x["exact"], "outcomeCorrect": x["outcomeCorrect"], "payoutCents": x.get("payoutCents", 0)} for x in standings],
                    }
                else:
                    round_row = db.execute(f"SELECT {ROUND_FIELDS}, " + (pool_logo_projection("weekly") if compact else "logo_data_url") + " FROM rounds WHERE id = ? AND competition_id IS NULL", (pool_id,)).fetchone()
                    if round_row is None:
                        self._send(HTTPStatus.NOT_FOUND, {"error": "Bolão não encontrado."})
                        return
                    rows = db.execute(
                        """SELECT m.id, m.starts_at, m.home_team, m.away_team,
                                  m.home_result, m.away_result, m.cancelled,
                                  t.name AS tournament
                           FROM matches m LEFT JOIN tournaments t ON t.id = m.tournament_id
                           WHERE m.round_id = ? ORDER BY m.starts_at, m.id""",
                        (pool_id,),
                    ).fetchall()
                    score_details = calculate_round_score_details(db, pool_id, round_row["scoring_version"])
                    standings = make_round_standings(db, pool_id, score_details)
                    eligible_payments = db.execute(
                        """SELECT p.user_id, p.paid_at FROM payments p JOIN users u ON u.id = p.user_id
                           WHERE p.round_id = ? AND p.paid = 1 AND u.role = 'player' AND u.is_blocked = 0""",
                        (pool_id,),
                    ).fetchall()
                    deadline = round_payment_deadline(db, pool_id)
                    eligible_count = sum(payment_is_eligible(True, row["paid_at"], deadline) for row in eligible_payments)
                    gross_cents = int(round_row["prize_cents"]) * eligible_count
                    admin_fee_cents = gross_cents * int(round_row["admin_fee_percent"] or 0) // 100
                    prize_pool_cents = gross_cents - admin_fee_cents
                    try:
                        payout_percentages = validate_payout_percentages(json.loads(round_row["payout_percentages"]))
                    except (json.JSONDecodeError, TypeError):
                        payout_percentages = None
                    allocate_position_payouts(standings, prize_pool_cents, payout_percentages or [100], redistribute_vacant=round_row["status"] == "active")
                    if round_row["status"] == "finished":
                        actual_payouts = {
                            row["user_id"]: row["amount_cents"]
                            for row in db.execute(
                                "SELECT user_id, amount_cents FROM prize_payouts WHERE round_id = ?", (pool_id,)
                            )
                        }
                        for entry in standings:
                            entry["payoutCents"] = actual_payouts.get(entry["id"], 0)
                        prize_pool_cents = sum(actual_payouts.values())
                    position_prizes = []
                    for place in range(1, 4):
                        winners_at_place = [x for x in standings if x["rank"] == place]
                        position_prizes.append({"place": place, "amountCents": sum(int(x.get("payoutCents", 0)) for x in winners_at_place), "winnerCount": len(winners_at_place)})
                    detail = {
                        "kind": "weekly", "id": round_row["id"], "name": round_row["name"],
                        "logoDataUrl": round_row["logo_data_url"],
                        "season": round_row["date_range"], "status": round_row["status"],
                        "entryFeeCents": round_row["prize_cents"],
                        "prizePoolCents": prize_pool_cents,
                        "prizePoolIsActual": round_row["status"] == "finished",
                        "positionPrizes": position_prizes,
                        "participantCount": eligible_count, "roundCount": 1,
                        "rounds": [{"id": round_row["id"], "name": round_row["name"], "number": 1, "status": round_row["status"], "dateRange": round_row["date_range"]}],
                        "matches": [{"id": m["id"], "startsAt": m["starts_at"], "home": m["home_team"], "away": m["away_team"], "homeCrestUrl": crest_by_team.get(str(m["home_team"] or "").strip().casefold()), "awayCrestUrl": crest_by_team.get(str(m["away_team"] or "").strip().casefold()), "homeResult": m["home_result"], "awayResult": m["away_result"], "cancelled": bool(m["cancelled"]), "tournament": m["tournament"] or "", "roundName": round_row["name"], "roundStatus": round_row["status"]} for m in rows],
                        "standings": [{"id": x["id"], "rank": x["rank"], "name": x["name"], "teamCrestUrl": crest_by_team.get(str(x.get("team") or "").strip().casefold()), "points": x["points"], "exact": x["exact"], "outcomeCorrect": x["outcomeCorrect"], "payoutCents": x.get("payoutCents", 0)} for x in standings],
                    }
            if compact:
                cached_public_put(key, detail, generation, 60 if detail["status"] == "finished" else 15)
            self._send(HTTPStatus.OK, detail)
            return
        if path == "/api/public/podium":
            # Independent of the catalog's year/status filters and used only
            # on the anonymous home. Existing admin mutations invalidate it.
            key = public_cache_key(path)
            hit, generation = cached_public_get(key)
            if hit is None:
                with connect_db() as db:
                    hit = {"podium": make_public_latest_podium(db)}
                cached_public_put(key, hit, generation, 60)
            self._send(HTTPStatus.OK, hit)
            return
        if path == "/api/public/boloes":
            query = parse_qs(urlsplit(self.path).query)
            compact = query.get("compact") == ["1"]
            try:
                season = requested_season(query)
            except ValueError as exc:
                self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            if compact and season is None:
                season = str(current_catalog_season())
            key = public_cache_key(path, season, compact)
            hit, generation = cached_public_get(key) if compact else (None, 0)
            if hit is not None:
                self._send(HTTPStatus.OK, hit)
                return
            with connect_db() as db:
                years_c, years_w, seasons = pool_season_index(db) if season not in (None, "all") else ({}, {}, [])
                c_where, c_params = in_sql("c.id", season_ids(years_c, season)) if season not in (None, "all") else ("1=1", ())
                w_where, w_params = in_sql("r.id", season_ids(years_w, season)) if season not in (None, "all") else ("1=1", ())
                competitions = db.execute(
                    f"""
                    SELECT c.id, c.name, c.season, c.status, c.round_count,
                           c.entry_fee_cents, c.prize_pool_cents, {pool_logo_projection("competition", "c") if compact else "c.logo_data_url"},
                           COUNT(DISTINCT r.id) AS created_rounds,
                           COUNT(DISTINCT CASE WHEN r.status = 'finished' THEN r.id END) AS finished_rounds,
                           COUNT(DISTINCT cp.user_id) AS participant_count
                    FROM competitions c
                    LEFT JOIN rounds r ON r.competition_id = c.id
                    LEFT JOIN competition_participants cp ON cp.competition_id = c.id
                    WHERE {c_where}
                    GROUP BY c.id
                    ORDER BY CASE WHEN c.status = 'active' THEN 0 ELSE 1 END,
                             c.season DESC, c.name COLLATE NOCASE
                    """, c_params
                ).fetchall()
                weekly_rounds = db.execute(
                    f"""
                    SELECT r.id, r.name, r.date_range, r.status, r.prize_cents, {pool_logo_projection("weekly", "r") if compact else "r.logo_data_url"},
                           MIN(julianday(m.starts_at)) AS first_kickoff,
                           COUNT(DISTINCT m.id) AS match_count,
                           COUNT(DISTINCT p.user_id) AS participant_count
                    FROM rounds r
                    LEFT JOIN matches m ON m.round_id = r.id
                    LEFT JOIN payments p ON p.round_id = r.id AND p.paid = 1
                    WHERE r.competition_id IS NULL AND {w_where}
                    GROUP BY r.id
                    ORDER BY r.id DESC
                    """, w_params
                ).fetchall()
            payload = {
                **({"seasons": seasons, "loadedSeason": season} if compact else {}),
                "currentSeason": current_catalog_season(),
                "competitions": [
                    {
                        "id": row["id"], "name": row["name"], "season": row["season"],
                        "seasonYear": catalog_text_year(row["season"]),
                        "status": row["status"], "roundCount": row["round_count"],
                        "createdRounds": row["created_rounds"],
                        "finishedRounds": row["finished_rounds"],
                        "entryFeeCents": row["entry_fee_cents"],
                        "prizePoolCents": row["prize_pool_cents"],
                        "logoDataUrl": row["logo_data_url"],
                        "participantCount": row["participant_count"],
                    }
                    for row in competitions
                ],
                "weeklyRounds": [
                    {
                        "id": row["id"], "name": row["name"],
                        "dateRange": row["date_range"], "status": row["status"],
                        "seasonYear": weekly_catalog_season(row["date_range"], row["name"], row["first_kickoff"]),
                        "entryFeeCents": row["prize_cents"],
                        "logoDataUrl": row["logo_data_url"],
                        "matchCount": row["match_count"],
                        "participantCount": row["participant_count"],
                    }
                    for row in weekly_rounds
                ],
            }
            if compact:
                cached_public_put(key, payload, generation, 20)
            self._send(HTTPStatus.OK, payload)
            return
        if path == "/api/account":
            user = self._require_user()
            if user:
                with connect_db() as db:
                    self._send(HTTPStatus.OK, make_account_overview(db, user["id"], compact=parse_qs(urlsplit(self.path).query).get("compact") == ["1"]))
            return
        if path == "/api/wallet":
            user = self._require_user()
            if user:
                with connect_db() as db:
                    self._send(HTTPStatus.OK, make_wallet_state(db, user["id"]))
            return
        if path == "/api/payment-info":
            if self._require_user():
                with connect_db() as db:
                    self._send(
                        HTTPStatus.OK,
                        get_pix_payment_settings(db),
                    )
            return
        if path == "/api/state":
            user = self._require_user()
            if user:
                query = parse_qs(urlsplit(self.path).query)
                if query.get("view") == ["history"]:
                    try:
                        season = requested_season(query) or str(current_catalog_season())
                    except ValueError as exc:
                        self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                        return
                    with connect_db() as db:
                        data = build_history_state(db, user["id"], season)
                    self._send(HTTPStatus.OK, data)
                    return
                raw_round_id = query.get("roundId", [None])[0]
                if raw_round_id is not None:
                    try:
                        round_id = int(raw_round_id)
                    except ValueError:
                        self._send(
                            HTTPStatus.BAD_REQUEST,
                            {"error": "A rodada selecionada é inválida."},
                        )
                        return
                    if round_id <= 0:
                        self._send(
                            HTTPStatus.BAD_REQUEST,
                            {"error": "A rodada selecionada é inválida."},
                        )
                        return
                else:
                    round_id = None
                self._send(
                    HTTPStatus.OK,
                    make_state(user["id"], requested_round_id=round_id, include_history=query.get("view") not in (["round"], ["brief"]), brief=query.get("view") == ["brief"]),
                )
            return
        if path == "/api/admin":
            if self._require_admin():
                query = parse_qs(urlsplit(self.path).query)
                section = query.get("section", [None])[0]
                try:
                    season = requested_season(query)
                except ValueError as exc:
                    self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                if section is not None and (section not in ("overview", "rounds", "competitions", "wallet", "prizes", "registry") or season == "all"):
                    self._send(HTTPStatus.BAD_REQUEST, {"error": "Filtro administrativo inválido."})
                    return
                self._send(HTTPStatus.OK, make_admin_state(season, section))
            return
        if path == "/api/teams":
            self._send(HTTPStatus.OK, {"teams": make_teams_state()})
            return
        if path == "/":
            file_path = ROOT / "templates" / "index.html"
            content_type = "text/html; charset=utf-8"
        elif path in ("/manifest.webmanifest", "/sw.js", "/pwa-offline"):
            # Public PWA resources must work even before a database connection.
            filename, content_type = {
                "/manifest.webmanifest": ("static/manifest.webmanifest", "application/manifest+json; charset=utf-8"),
                "/sw.js": ("static/pwa-sw.js", "text/javascript; charset=utf-8"),
                "/pwa-offline": ("templates/pwa-offline.html", "text/html; charset=utf-8"),
            }[path]
            file_path = ROOT / filename
        elif path in (
            "/static/pwa.css",
            "/static/pwa.js",
            "/static/push.js",
            "/static/push.css",
            "/static/pwa-icon-192.png",
            "/static/pwa-icon-512.png",
            "/static/pwa-icon-180.png",
            "/static/pwa-icon-maskable.png",
            "/static/style.css",
            "/static/app.js",
            "/static/futscores-logo.png",
            "/static/pool-weekly-cover.webp",
            "/static/public-podium-stadium.webp",
            "/static/SofascoreSans-Bold.ttf",
        ):
            filename = Path(path).name
            file_path = ROOT / "static" / filename
            content_type = {
                ".css": "text/css; charset=utf-8",
                ".js": "text/javascript; charset=utf-8",
                ".png": "image/png",
                ".webp": "image/webp",
                ".ttf": "font/ttf",
            }[file_path.suffix]
        else:
            self._send(HTTPStatus.NOT_FOUND, {"error": "Página não encontrada."})
            return
        try:
            content = file_path.read_bytes()
        except OSError:
            self._send(HTTPStatus.NOT_FOUND, {"error": "Arquivo não encontrado."})
            return
        if path == "/":
            try:
                _, policy_version, reviewed = current_policy_document()
            except OSError:
                # A missing policy must not break existing logins.
                policy_version, reviewed = "", False
            content = content.replace(b"{{POLICY_VERSION}}", policy_version.encode("ascii"))
            content = content.replace(b"{{POLICY_REVIEWED}}", b"1" if reviewed else b"0")
            self._send(HTTPStatus.OK, content, content_type, {"Cache-Control": "no-store"})
            return
        if path == "/sw.js":
            # The root scope is deliberate; no long-lived HTTP caching for updates.
            headers = {"Cache-Control": "no-store", "Service-Worker-Allowed": "/"}
        elif path in ("/manifest.webmanifest", "/pwa-offline"):
            headers = {"Cache-Control": "no-cache, max-age=0"}
        else:
            headers = {"Cache-Control": "public, max-age=86400"} if parse_qs(urlsplit(self.path).query).get("v") else None
        self._send(HTTPStatus.OK, content, content_type, headers)

    def _auth_client_key(self) -> str:
        # On Vercel use the platform's forwarded address, not a client-selected header.
        value = self.headers.get("x-vercel-forwarded-for", "") if os.environ.get("VERCEL") == "1" else ""
        try:
            return str(ipaddress.ip_address(value.split(",")[0].strip() or self.client_address[0]))
        except (ValueError, TypeError, IndexError, AttributeError):
            return "unknown"

    def _auth_clear_cookie(self) -> dict[str, str]:
        return {"Set-Cookie": "futscores_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0" + self._secure_cookie_suffix()}

    def _registration_mail_allowed(self, email: str) -> bool:
        return auth_rate_allowed([
            ("registration-ip:" + self._auth_client_key(), 3600, 20),
            ("registration-global", 3600, 100),
        ]) and auth_rate_allowed([
            ("registration-minute:" + email, 60, 1),
            ("registration-hour:" + email, 3600, 5),
        ])

    def _send_registration_email(self, email: str, token: str, origin: str) -> bool:
        link = f"{origin}/#confirmar-email={token}"
        message = (
            "Você está criando uma conta no FUTSCORES.\n\n"
            f"Para confirmar seu e-mail, abra o link:\n{link}\n\n"
            "Informe a senha que você escolheu no cadastro na página do FUTSCORES. "
            "O link é válido por 24 horas e só pode ser usado uma vez. "
            "Se você não solicitou este cadastro, ignore a mensagem. "
            "Nunca compartilhe o link ou a senha.\n\nEquipe FUTSCORES"
        )
        try:
            send_account_email(email, "FUTSCORES — Confirme seu e-mail", message)
            return True
        except Exception as exc:
            print("FUTSCORES: falha no envio da confirmação:", type(exc).__name__)
            return False

    def _email_resend(self, body: dict[str, object]) -> None:
        email = body.get("email")
        email = email.strip().lower() if isinstance(email, str) else ""
        password = body.get("password")
        if not valid_account_email(email) or not isinstance(password, str) or not 8 <= len(password) <= 1024:
            self._send(HTTPStatus.BAD_REQUEST, {"error": "Informe seu e-mail e a senha escolhida no cadastro."})
            return
        origin = recovery_origin()
        if not origin or not account_mail_configured():
            self._send(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Envio de confirmação temporariamente indisponível. Tente novamente mais tarde."})
            return
        if not self._registration_mail_allowed(email):
            self._send(HTTPStatus.TOO_MANY_REQUESTS, {"error": "Aguarde pelo menos um minuto antes de solicitar outro envio."})
            return
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode()).hexdigest()
        pending = None
        with connect_db() as db:
            now = int(time.time())
            db.execute("DELETE FROM pending_registrations WHERE expires_at<=?", (now,))
            candidate = db.execute("SELECT * FROM pending_registrations WHERE email=? AND expires_at>?", (email, now)).fetchone()
            if candidate and password_matches(password, candidate["password_hash"]):
                # Compare the previous token to avoid changing a concurrently replaced registration.
                pending = db.execute("""UPDATE pending_registrations SET token_hash=?, expires_at=?
                    WHERE email=? AND token_hash=? AND expires_at>? RETURNING email""",
                    (digest, now + REGISTRATION_VERIFICATION_TTL, email, candidate["token_hash"], now)).fetchone()
        if pending and not self._send_registration_email(email, token, origin):
            self._send(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Não foi possível enviar a confirmação. Tente novamente mais tarde."})
            return
        self._send(HTTPStatus.OK, {"ok": True, "message": "Se houver um cadastro pendente com os dados informados, enviaremos um novo link. Confira também o spam. Se seu cadastro expirou, faça o cadastro novamente."})

    def _email_verify(self, body: dict[str, object]) -> None:
        if not auth_rate_allowed([("verify-registration-ip:" + self._auth_client_key(), 900, 20)]):
            self._send(HTTPStatus.TOO_MANY_REQUESTS, {"error": "Muitas tentativas. Aguarde alguns minutos."})
            return
        token, password = body.get("token"), body.get("password")
        invalid = "Link inválido ou expirado. Reenvie a confirmação ou faça o cadastro novamente."
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            self._send(HTTPStatus.BAD_REQUEST, {"error": invalid})
            return
        if not isinstance(password, str) or not 8 <= len(password) <= 1024:
            self._send(HTTPStatus.BAD_REQUEST, {"error": "Informe a senha escolhida no cadastro."})
            return
        digest = hashlib.sha256(token.encode()).hexdigest()
        status, result = HTTPStatus.BAD_REQUEST, {"error": invalid}
        with connect_db() as db:
            if not DATABASE_URL:
                db.execute("BEGIN IMMEDIATE")
            pending = db.execute("SELECT * FROM pending_registrations WHERE token_hash=? AND expires_at>?" +
                (" FOR UPDATE" if DATABASE_URL else ""), (digest, int(time.time()))).fetchone()
            if pending:
                if not password_matches(password, pending["password_hash"]):
                    result = {"error": "A senha informada não corresponde à senha escolhida no cadastro."}
                elif not db.execute("SELECT 1 FROM teams WHERE name=?", (pending["team"],)).fetchone():
                    result = {"error": "O time escolhido não está mais disponível. Faça o cadastro novamente."}
                else:
                    # Consume and create the account in the same transaction; no session before proof.
                    consumed = db.execute("DELETE FROM pending_registrations WHERE token_hash=? AND expires_at>? RETURNING email",
                        (digest, int(time.time()))).fetchone()
                    if consumed:
                        user = db.execute("""INSERT INTO users(name,email,password_hash,team,phone,pix_key)
                            VALUES (?,?,?,?,?,?) ON CONFLICT DO NOTHING RETURNING id""",
                            tuple(pending[k] for k in ("name","email","password_hash","team","phone","pix_key"))).fetchone()
                        if user:
                            uid = user["id"]
                            db.execute("""INSERT INTO registration_declarations(user_id,minimum_age,declaration_version,declared_at)
                                VALUES (?,18,?,?)""", (uid, pending["declaration_version"], pending["declared_at"]))
                            db.execute("""INSERT INTO registration_policy_acceptances(user_id,document_version,terms_accepted,privacy_acknowledged,accepted_at)
                                VALUES (?,?,1,1,?)""", (uid, pending["policy_version"], pending["declared_at"]))
                            status, result = HTTPStatus.OK, {"ok": True}
                        else:
                            status, result = HTTPStatus.CONFLICT, {"error": "Este e-mail já está cadastrado. Entre na sua conta."}
        self._send(status, result)

    def _password_forgot(self, body: dict[str, object]) -> None:
        started = time.monotonic()
        email = body.get("email")
        email = email.strip().lower() if isinstance(email, str) else ""
        if not valid_account_email(email):
            self._send(HTTPStatus.BAD_REQUEST, {"error": "Informe um e-mail válido."})
            return
        origin = recovery_origin()
        if not origin or not account_mail_configured():
            self._send(HTTPStatus.SERVICE_UNAVAILABLE, {"error": RECOVERY_UNAVAILABLE})
            return
        # Apply IP/global limits before allocating per-address buckets.
        allowed = auth_rate_allowed([
            ("forgot-ip:" + self._auth_client_key(), 3600, 10),
            ("forgot-global", 3600, 100),
        ])
        if allowed:
            allowed = auth_rate_allowed([("forgot-minute:" + email, 60, 1), ("forgot-hour:" + email, 3600, 3)])
        if allowed:
            token = secrets.token_urlsafe(32)
            digest = hashlib.sha256(token.encode()).hexdigest()
            user_id = None
            with connect_db() as db:
                candidate = db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
                if candidate:
                    user = locked_auth_user(db, candidate["id"])
                    if user and user["role"] == "player" and not user["is_blocked"] and user["email"].lower() == email:
                        user_id = user["id"]
                        db.execute("DELETE FROM password_reset_tokens WHERE expires_at <= ?", (int(time.time()),))
                        db.execute("""INSERT INTO password_reset_tokens(user_id, token_hash, expires_at)
                            VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET
                            token_hash = excluded.token_hash, expires_at = excluded.expires_at""",
                            (user_id, digest, int(time.time()) + RESET_TTL))
            if user_id is not None:
                link = f"{origin}/#redefinir-senha={token}"
                message = ("Você solicitou a recuperação de acesso à sua conta FUTSCORES.\n\n"
                           f"Para criar uma nova senha, abra este link:\n{link}\n\n"
                           "O link é válido por 30 minutos, uma única vez. Se você não fez este pedido, ignore esta mensagem. "
                           "Nunca compartilhe o link ou sua senha.\n\nEquipe FUTSCORES")
                try:
                    send_account_email(email, "FUTSCORES — Redefinição de senha", message)
                except Exception as exc:
                    print("FUTSCORES: falha no envio de recuperação:", type(exc).__name__)
                    with connect_db() as db:
                        db.execute("DELETE FROM password_reset_tokens WHERE user_id=? AND token_hash=?", (user_id, digest))
        time.sleep(max(0, RESET_RESPONSE_DELAY - (time.monotonic() - started)))
        self._send(HTTPStatus.OK, {"ok": True, "message": RECOVERY_NOTICE})

    def _password_reset(self, body: dict[str, object]) -> None:
        if not auth_rate_allowed([("reset-ip:" + self._auth_client_key(), 900, 20)]):
            self._send(HTTPStatus.TOO_MANY_REQUESTS, {"error": "Muitas tentativas. Aguarde alguns minutos."})
            return
        password = new_account_password(body)
        if password is None:
            self._send(HTTPStatus.BAD_REQUEST, {"error": "Use ao menos 8 caracteres e confirme a nova senha corretamente."})
            return
        token = body.get("token")
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            self._send(HTTPStatus.BAD_REQUEST, {"error": "Link inválido ou expirado. Solicite um novo link."})
            return
        digest = hashlib.sha256(token.encode()).hexdigest()
        changed = False
        with connect_db() as db:
            candidate = db.execute("SELECT user_id FROM password_reset_tokens WHERE token_hash=? AND expires_at>?", (digest, int(time.time()))).fetchone()
            if candidate:
                uid = candidate["user_id"]
                user = locked_auth_user(db, uid)
                if user and user["role"] == "player" and not user["is_blocked"]:
                    # Recheck after taking the account lock; one request can consume the token.
                    consumed = db.execute("""DELETE FROM password_reset_tokens
                        WHERE user_id=? AND token_hash=? AND expires_at>? RETURNING user_id""",
                        (uid, digest, int(time.time()))).fetchone()
                    if consumed:
                        db.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(password), uid))
                        db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
                        changed = True
        if not changed:
            self._send(HTTPStatus.BAD_REQUEST, {"error": "Link inválido ou expirado. Solicite um novo link."})
            return
        self._send(HTTPStatus.OK, {"ok": True}, extra_headers=self._auth_clear_cookie())

    def _password_authenticated(self, path: str, body: dict[str, object]) -> None:
        user = self._require_user()
        if not user:
            return
        uid = user["id"]
        if user["role"] != "player":
            self._send(HTTPStatus.FORBIDDEN, {"error": "A senha administrativa deve ser gerenciada pela configuração segura do servidor."})
            return
        if not auth_rate_allowed([("account-security:" + str(uid), 900, 10)]):
            self._send(HTTPStatus.TOO_MANY_REQUESTS, {"error": "Muitas tentativas. Aguarde alguns minutos."})
            return
        current = body.get("currentPassword")
        if not isinstance(current, str) or not 8 <= len(current) <= 1024:
            self._send(HTTPStatus.BAD_REQUEST, {"error": "Informe sua senha atual."})
            return
        change = path == "/api/password/change"
        password = new_account_password(body) if change else None
        if change and (password is None or current == password):
            self._send(HTTPStatus.BAD_REQUEST, {"error": "Escolha uma nova senha diferente da atual, com ao menos 8 caracteres, e confirme-a."})
            return
        status = HTTPStatus.OK
        payload = {"ok": True}
        with connect_db() as db:
            fresh = locked_auth_user(db, uid)
            session = db.execute("SELECT 1 FROM sessions WHERE token=? AND user_id=? AND expires_at>?",
                                 (self._cookie("futscores_session"), uid, int(time.time()))).fetchone()
            if not session or not fresh or fresh["is_blocked"] or fresh["role"] != "player":
                status, payload = HTTPStatus.UNAUTHORIZED, {"error": "Entre na sua conta para continuar."}
            elif not password_matches(current, fresh["password_hash"]):
                status, payload = HTTPStatus.BAD_REQUEST, {"error": "Senha atual incorreta."}
            else:
                if change:
                    db.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(password), uid))
                db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
                db.execute("DELETE FROM password_reset_tokens WHERE user_id=?", (uid,))
        self._send(status, payload, extra_headers=self._auth_clear_cookie() if status == HTTPStatus.OK else None)

    def do_POST(self) -> None:
        if not self._allow_mutation(json_required=True):
            return
        path = urlparse(self.path).path
        if path.startswith("/api/push/"):
            self._push_post(path)
            return
        if path.startswith("/api/support/"):
            self._support_post(path)
            return
        # New money-moving routes only accept JSON (not browser form posts).
        if path == "/api/wallet/withdrawals" or path.startswith("/api/admin/wallet-withdrawals/"):
            if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
                self._send(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "Envie a solicitação em JSON."})
                return
        if path.startswith("/api/admin/"):
            admin = self._require_admin()
            if admin is None:
                return
            self._audit_actor = (admin["id"], admin["name"])
            try:
                body = self._json_body()
            except ValueError as exc:
                self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            self._admin_post(path, body)
            return
        participation_match = re.fullmatch(
            r"/api/competitions/(\d+)/participation", path
        )
        if path not in ("/api/login", "/api/register", "/api/logout", "/api/wallet/deposits", "/api/wallet/withdrawals", "/api/password/forgot", "/api/password/reset", "/api/password/change", "/api/password/logout-all", "/api/email/resend", "/api/email/verify") and not participation_match:
            self._send(HTTPStatus.NOT_FOUND, {"error": "Rota não encontrada."})
            return
        try:
            body = self._json_body()
        except ValueError as exc:
            self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/email/resend":
            self._email_resend(body)
            return
        if path == "/api/email/verify":
            self._email_verify(body)
            return
        if path == "/api/password/forgot":
            self._password_forgot(body)
            return
        if path == "/api/password/reset":
            self._password_reset(body)
            return
        if path in ("/api/password/change", "/api/password/logout-all"):
            self._password_authenticated(path, body)
            return

        if participation_match:
            user = self._require_user()
            if user is None:
                return
            if user["role"] != "player":
                self._send(
                    HTTPStatus.FORBIDDEN,
                    {"error": "Somente participantes podem solicitar a inscrição."},
                )
                return
            competition_id = int(participation_match.group(1))
            with connect_db() as db:
                competition = db.execute(
                    "SELECT id, name, season, status, entry_fee_cents FROM competitions WHERE id = ?",
                    (competition_id,),
                ).fetchone()
                if competition is None:
                    self._send(
                        HTTPStatus.NOT_FOUND,
                        {"error": "Campeonato não encontrado."},
                    )
                    return
                if (
                    competition["status"] != "active"
                    or not competition_entry_open(db, competition_id)
                ):
                    self._send(
                        HTTPStatus.CONFLICT,
                        {"error": "As inscrições deste campeonato já foram encerradas."},
                    )
                    return
                available_cents = wallet_balance_cents(db, user["id"])
                required_cents = int(competition["entry_fee_cents"])
                if available_cents < required_cents:
                    self._send(HTTPStatus.CONFLICT, {"error": (
                        "Saldo insuficiente para solicitar participação. "
                        f"Seu saldo é R$ {available_cents / 100:.2f}; "
                        f"a inscrição custa R$ {required_cents / 100:.2f}. "
                        "Adicione saldo à carteira via Pix e tente novamente."
                    )})
                    return
                created_entry = db.execute(
                    """
                    INSERT INTO competition_participants(
                        competition_id, user_id, paid
                    )
                    VALUES (?, ?, 0)
                    ON CONFLICT(competition_id, user_id) DO NOTHING RETURNING user_id
                    """,
                    (competition_id, user["id"]),
                ).fetchone()
                participant = db.execute(
                    """
                    SELECT paid FROM competition_participants
                    WHERE competition_id = ? AND user_id = ?
                    """,
                    (competition_id, user["id"]),
                ).fetchone()
            if created_entry:
                send_push("admin_season")
            self._send(
                HTTPStatus.OK,
                {"ok": True, "status": "paid" if participant["paid"] else "requested"},
            )
            return

        if path == "/api/wallet/withdrawals":
            user = self._require_user()
            if user is None:
                return
            if user["role"] != "player":
                self._send(HTTPStatus.FORBIDDEN, {"error": "Somente participantes podem solicitar saques."})
                return
            amount = parse_withdrawal_amount(body.get("amount"))
            pix_key = body.get("pixKey")
            request_key = body.get("requestKey")
            if (
                amount is None or not isinstance(pix_key, str)
                or not 3 <= len(pix_key.strip()) <= 140
                or any(ord(c) < 32 or ord(c) == 127 for c in pix_key)
                or not isinstance(request_key, str)
                or not re.fullmatch(r"[a-fA-F0-9-]{20,64}", request_key)
                or body.get("confirmOwnership") is not True
            ):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Informe valor entre R$ 1,00 e R$ 1.000.000,00, uma chave Pix válida e confirme a titularidade."})
                return
            pix_key = pix_key.strip()
            user_id = user["id"]
            with connect_db() as db:
                lock_wallet(db, user_id)
                if not db.execute("SELECT id FROM users WHERE id = ? AND role = 'player' AND is_blocked = 0", (user_id,)).fetchone():
                    self._send(HTTPStatus.FORBIDDEN, {"error": "Conta indisponível para saques."})
                    return
                existing = db.execute(
                    "SELECT * FROM wallet_withdrawals WHERE user_id = ? AND request_key = ?",
                    (user_id, request_key),
                ).fetchone()
                if existing:
                    if existing["amount_cents"] != amount or existing["pix_key"] != pix_key:
                        self._send(HTTPStatus.CONFLICT, {"error": "Identificador já utilizado em outro pedido."})
                        return
                    self._send(HTTPStatus.OK, {"ok": True, "withdrawalId": existing["id"], "status": existing["status"]})
                    return
                if db.execute(
                    "SELECT 1 FROM wallet_withdrawals WHERE user_id = ? AND status IN ('pending', 'processing')",
                    (user_id,),
                ).fetchone():
                    self._send(HTTPStatus.CONFLICT, {"error": "Você já tem um saque em análise ou processamento."})
                    return
                if wallet_balance_cents(db, user_id) < amount:
                    self._send(HTTPStatus.CONFLICT, {"error": "Saldo disponível insuficiente para este saque."})
                    return
                withdrawal_id = db.execute(
                    "INSERT INTO wallet_withdrawals(user_id, amount_cents, pix_key, request_key) "
                    "VALUES (?, ?, ?, ?) RETURNING id",
                    (user_id, amount, pix_key, request_key),
                ).fetchone()[0]
                # The existing immutable cents ledger is the balance source: reserve now,
                # never debit again at approval. A rejection gets a compensating credit.
                db.execute(
                    "INSERT INTO wallet_transactions(user_id, amount_cents, kind, description, reference_key) "
                    "VALUES (?, ?, 'adjustment', ?, ?)",
                    (user_id, -amount, f"Valor reservado para saque Pix #{withdrawal_id}", f"withdrawal:{withdrawal_id}"),
                )
            send_push("admin_withdrawal")
            self._send(HTTPStatus.CREATED, {"ok": True, "withdrawalId": withdrawal_id, "status": "pending"})
            return
        if path == "/api/wallet/deposits":
            user = self._require_user()
            if user is None:
                return
            if user["role"] != "player":
                self._send(HTTPStatus.FORBIDDEN, {"error": "Somente participantes podem solicitar depósitos."})
                return
            amount_cents = parse_wallet_amount_cents(body.get("amount"))
            reference = normalize_pix_reference(body.get("paymentReference"))
            if amount_cents is None or reference is None:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Informe o valor exato e o identificador único da transferência Pix (8 a 100 caracteres)."})
                return
            with connect_db() as db:
                lock_wallet(db, user["id"])
                if db.execute("SELECT 1 FROM wallet_deposit_receipts WHERE reference=?", (reference,)).fetchone():
                    self._send(HTTPStatus.CONFLICT, {"error": "Este comprovante já foi utilizado."})
                    return
                existing = db.execute(
                    "SELECT id, amount_cents, status FROM wallet_deposits WHERE user_id=? AND UPPER(TRIM(payment_reference))=? AND status IN ('pending','approved') ORDER BY id DESC LIMIT 1",
                    (user["id"],reference),
                ).fetchone()
                if existing:
                    if existing["amount_cents"] != amount_cents:
                        self._send(HTTPStatus.CONFLICT, {"error": "Este comprovante já está associado a outro valor."})
                    else:
                        if os.environ.get("FUTSCORES_VAPID_PUBLIC_KEY"):
                            print("FUTSCORES PUSH event=admin_deposit outcome=existing_request_no_repeat", flush=True)
                        self._send(HTTPStatus.OK, {"ok":True,"depositId":existing["id"],"status":existing["status"]})
                    return
                pix = get_pix_payment_settings(db)
                if not pix.get("pixKey") and not pix.get("qrImageData"):
                    self._send(HTTPStatus.CONFLICT, {"error": "O administrador ainda não configurou os dados para recebimento via Pix."})
                    return
                cursor = db.execute(
                    "INSERT INTO wallet_deposits(user_id, amount_cents, method, payment_reference) "
                    "VALUES (?, ?, 'pix', ?) RETURNING id",
                    (user["id"], amount_cents, reference or None),
                )
                deposit_id = cursor.fetchone()[0]
            send_push("admin_deposit")
            self._send(HTTPStatus.CREATED, {"ok": True, "depositId": deposit_id, "status": "pending"})
            return
        if path == "/api/logout":
            token = self._cookie("futscores_session")
            if token:
                with connect_db() as db:
                    db.execute("DELETE FROM sessions WHERE token = ?", (token,))
            self._send(
                HTTPStatus.OK,
                {"ok": True},
                extra_headers={
                    "Set-Cookie": (
                        "futscores_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
                        f"{self._secure_cookie_suffix()}"
                    )
                },
            )
            return

        email = str(body.get("email", "")).strip().lower()
        password = body.get("password", "")
        if not email or len(email) > 254 or not isinstance(password, str) or not 8 <= len(password) <= 1024:
            self._send(HTTPStatus.BAD_REQUEST, {"error": "Informe e-mail e senha com ao menos 8 caracteres."})
            return

        if path == "/api/register":
            if body.get("adultConfirmed") is not True:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Confirme que você tem 18 anos completos ou mais para criar sua conta."})
                return
            if body.get("termsAccepted") is not True or body.get("privacyAcknowledged") is not True:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Aceite os Termos de uso e o Regulamento e confirme a ciência das políticas para criar sua conta."})
                return
            try:
                policy_html, policy_version, policy_reviewed = current_policy_document()
            except OSError:
                self._send(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Os documentos do site estão temporariamente indisponíveis. Tente novamente mais tarde."})
                return
            submitted_version = body.get("policyVersion")
            if not isinstance(submitted_version, str) or submitted_version != policy_version:
                self._send(HTTPStatus.CONFLICT, {"error": "Os documentos foram atualizados ou não estão disponíveis neste cadastro. Recarregue a página, consulte a nova versão e confirme novamente."})
                return
            name = str(body.get("name", "")).strip()
            team = str(body.get("team", "")).strip()
            try:
                phone, pix_key = normalize_profile_contacts(body)
            except ValueError as exc:
                self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            if len(name) < 2 or len(name) > 60:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Seu nome deve ter entre 2 e 60 caracteres."})
                return
            if not valid_account_email(email):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Informe um e-mail válido."})
                return
            if "passwordConfirmation" in body and body["passwordConfirmation"] != password:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "As senhas não coincidem."})
                return
            with connect_db() as db:
                if not db.execute("SELECT 1 FROM teams WHERE name=?", (team,)).fetchone():
                    self._send(HTTPStatus.BAD_REQUEST, {"error": "Escolha um time da lista."})
                    return
                if db.execute("SELECT 1 FROM users WHERE LOWER(email)=?", (email,)).fetchone():
                    self._send(HTTPStatus.CONFLICT, {"error": "Este e-mail já está cadastrado."})
                    return
            origin = recovery_origin()
            if not origin or not account_mail_configured():
                self._send(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Envio de confirmação temporariamente indisponível. Tente novamente mais tarde."})
                return
            if not self._registration_mail_allowed(email):
                self._send(HTTPStatus.TOO_MANY_REQUESTS, {"error": "Aguarde pelo menos um minuto antes de solicitar outro cadastro ou reenvio."})
                return
            token = secrets.token_urlsafe(32)
            digest = hashlib.sha256(token.encode()).hexdigest()
            accepted_at = datetime.now(timezone.utc).isoformat()
            authenticated_hash = hash_password(password)
            with connect_db() as db:
                now = int(time.time())
                db.execute("DELETE FROM pending_registrations WHERE expires_at<=?", (now,))
                db.execute("""INSERT INTO legal_document_versions(version,document_html,reviewed,archived_at)
                    VALUES (?,?,?,?) ON CONFLICT(version) DO NOTHING""",
                    (policy_version, policy_html, int(policy_reviewed), accepted_at))
                db.execute("""INSERT INTO pending_registrations(email,name,password_hash,team,phone,pix_key,
                    policy_version,declaration_version,declared_at,token_hash,expires_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(email) DO UPDATE SET
                    name=excluded.name,password_hash=excluded.password_hash,team=excluded.team,
                    phone=excluded.phone,pix_key=excluded.pix_key,policy_version=excluded.policy_version,
                    declaration_version=excluded.declaration_version,declared_at=excluded.declared_at,
                    token_hash=excluded.token_hash,expires_at=excluded.expires_at""",
                    (email,name,authenticated_hash,team,phone,pix_key,policy_version,
                     AGE_DECLARATION_VERSION,accepted_at,digest,now + REGISTRATION_VERIFICATION_TTL))
            sent = self._send_registration_email(email, token, origin)
            self._send(HTTPStatus.ACCEPTED, {"verificationRequired": True, "emailSent": sent})
            return
        else:
            with connect_db() as db:
                user = db.execute(
                    "SELECT * FROM users WHERE email = ?", (email,)
                ).fetchone()
                if user is None:
                    pending = db.execute("SELECT password_hash FROM pending_registrations WHERE email=? AND expires_at>?",
                                         (email, int(time.time()))).fetchone()
                    if pending and password_matches(password, pending["password_hash"]):
                        self._send(HTTPStatus.FORBIDDEN, {"error": "Confirme seu e-mail antes de entrar.", "code": "EMAIL_VERIFICATION_REQUIRED"})
                        return
                if user is None or not password_matches(password, user["password_hash"]):
                    self._send(HTTPStatus.UNAUTHORIZED, {"error": "E-mail ou senha incorretos."})
                    return
                if user["is_blocked"]:
                    self._send(HTTPStatus.FORBIDDEN, {"error": "Esta conta foi bloqueada pelo administrador."})
                    return
                user_id = user["id"]
                authenticated_hash = user["password_hash"]

        token = secrets.token_urlsafe(32)
        expires_at = int(time.time()) + SESSION_SECONDS
        with connect_db() as db:
            user = locked_auth_user(db, user_id)
            if not user or user["is_blocked"] or not hmac.compare_digest(user["password_hash"], authenticated_hash):
                self._send(HTTPStatus.UNAUTHORIZED, {"error": "E-mail ou senha incorretos. Entre novamente."})
                return
            previous_token = self._cookie("futscores_session")
            if previous_token:
                db.execute("DELETE FROM push_subscriptions WHERE session_token=?", (previous_token,))
            db.execute("INSERT INTO sessions(token, user_id, expires_at) VALUES (?, ?, ?)", (token, user_id, expires_at))
        self._send(
            HTTPStatus.OK,
            {"user": public_user(user)},
            extra_headers={
                "Set-Cookie": (
                    f"futscores_session={token}; Path=/; HttpOnly; SameSite=Lax; "
                    f"Max-Age={SESSION_SECONDS}{self._secure_cookie_suffix()}"
                )
            },
        )

    def do_PUT(self) -> None:
        if not self._allow_mutation(json_required=True):
            return
        path = urlparse(self.path).path
        if path.startswith("/api/admin/"):
            admin = self._require_admin()
            if admin is None:
                return
            self._audit_actor = (admin["id"], admin["name"])
            try:
                body = self._json_body()
            except ValueError as exc:
                self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            self._admin_put(path, body)
            return
        if path == "/api/profile":
            user = self._require_user()
            if user is None:
                return
            try:
                body = self._json_body()
                phone, pix_key = normalize_profile_contacts(body)
            except ValueError as exc:
                self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            with connect_db() as db:
                db.execute(
                    "UPDATE users SET phone = ?, pix_key = ? WHERE id = ?",
                    (phone, pix_key, user["id"]),
                )
            self._send(HTTPStatus.OK, {"ok": True})
            return
        if path == "/api/boost":
            user = self._require_user()
            if user is None:
                return
            if user["role"] != "player":
                self._send(HTTPStatus.FORBIDDEN, {"error": "Somente participantes podem escolher o bônus."})
                return
            try:
                body = self._json_body()
            except ValueError as exc:
                self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            match_id = body.get("matchId")
            requested_round_id = body.get("roundId")
            if match_id is not None and (
                not isinstance(match_id, int)
                or isinstance(match_id, bool)
                or match_id <= 0
            ):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "Escolha uma partida válida para o bônus 2x."})
                return
            if requested_round_id is not None and (
                not isinstance(requested_round_id, int)
                or isinstance(requested_round_id, bool)
                or requested_round_id <= 0
            ):
                self._send(HTTPStatus.BAD_REQUEST, {"error": "A rodada selecionada é inválida."})
                return
            try:
                with connect_db() as db:
                    lock_wallet(db, user["id"])
                    round_row = (
                        db.execute(
                            "SELECT id, scoring_version, competition_id, prize_cents FROM rounds "
                            "WHERE status = 'active' AND id = ?",
                            (requested_round_id,),
                        ).fetchone()
                        if requested_round_id is not None
                        else db.execute(
                            """
                            SELECT id, scoring_version, competition_id, prize_cents FROM rounds
                            WHERE status = 'active'
                            ORDER BY CASE WHEN competition_id IS NULL THEN 0 ELSE 1 END,
                                     id DESC LIMIT 1
                            """
                        ).fetchone()
                    )
                    if round_row is None:
                        self._send(HTTPStatus.CONFLICT, {"error": "Não há rodada aberta para escolher o bônus 2x."})
                        return
                    if round_row["scoring_version"] < CURRENT_SCORING_VERSION:
                        self._send(HTTPStatus.CONFLICT, {"error": "O bônus 2x está disponível apenas nas novas rodadas."})
                        return
                    current_boost = db.execute(
                        """
                        SELECT rb.match_id, m.starts_at
                        FROM round_boosters rb
                        JOIN matches m ON m.id = rb.match_id
                        WHERE rb.round_id = ? AND rb.user_id = ?
                        """,
                        (round_row["id"], user["id"]),
                    ).fetchone()
                    if current_boost and match_has_started(current_boost["starts_at"]):
                        self._send(
                            HTTPStatus.CONFLICT,
                            {"error": "A partida escolhida já começou; o bônus 2× está travado nela."},
                        )
                        return
                    deadline = (
                        competition_entry_deadline(db, round_row["competition_id"])
                        if round_row["competition_id"] is not None
                        else round_payment_deadline(db, round_row["id"])
                    )
                    if match_id is not None:
                        user_payment = db.execute(
                            (
                                "SELECT paid, paid_at FROM competition_participants "
                                "WHERE competition_id = ? AND user_id = ?"
                                if round_row["competition_id"] is not None
                                else "SELECT paid, paid_at FROM payments "
                                "WHERE round_id = ? AND user_id = ?"
                            ),
                            (
                                round_row["competition_id"]
                                if round_row["competition_id"] is not None
                                else round_row["id"],
                                user["id"],
                            ),
                        ).fetchone()
                        eligible = bool(
                            user_payment
                            and payment_is_eligible(
                                bool(user_payment["paid"]),
                                user_payment["paid_at"],
                                deadline,
                            )
                        )
                        if round_row["competition_id"] is None and not eligible:
                            available_cents = wallet_balance_cents(db, user["id"])
                            required_cents = int(round_row["prize_cents"] or 0)
                            if available_cents < required_cents:
                                self._send(
                                    HTTPStatus.CONFLICT,
                                    {"error": (
                                        "Saldo insuficiente para participar desta rodada. "
                                        f"Seu saldo é R$ {available_cents / 100:.2f}; "
                                        f"a inscrição custa R$ {required_cents / 100:.2f}. "
                                        "Adicione saldo à carteira para escolher o bônus 2×."
                                    )},
                                )
                                return
                        if (
                            round_row["competition_id"] is not None and not eligible
                        ) or (
                            deadline is not None
                            and match_has_started(deadline)
                            and not eligible
                        ):
                            self._send(
                                HTTPStatus.CONFLICT,
                                {
                                    "error": (
                                        "Só participantes com inscrição confirmada podem "
                                        "escolher o bônus desta temporada."
                                        if round_row["competition_id"] is not None and not eligible
                                        else "O prazo para participar desta rodada já terminou."
                                    )
                                },
                            )
                            return
                        match = db.execute(
                            "SELECT starts_at, cancelled, home_result, away_result FROM matches "
                            "WHERE id = ? AND round_id = ?",
                            (match_id, round_row["id"]),
                        ).fetchone()
                        if match is None:
                            self._send(HTTPStatus.BAD_REQUEST, {"error": "A partida escolhida não pertence à rodada atual."})
                            return
                        if match["cancelled"] or match["home_result"] is not None or match["away_result"] is not None or match_has_started(match["starts_at"]):
                            self._send(HTTPStatus.CONFLICT, {"error": "O bônus 2× só pode ser escolhido para uma partida válida ainda não iniciada."})
                            return
                        db.execute(
                            """
                            INSERT INTO round_boosters(round_id, user_id, match_id)
                            VALUES (?, ?, ?)
                            ON CONFLICT(round_id, user_id) DO UPDATE SET
                                match_id = excluded.match_id
                            """,
                            (round_row["id"], user["id"], match_id),
                        )
                    else:
                        db.execute(
                            "DELETE FROM round_boosters WHERE round_id = ? AND user_id = ?",
                            (round_row["id"], user["id"]),
                        )
            except DB_INTEGRITY_ERRORS:
                self._send(HTTPStatus.CONFLICT, {"error": "O prazo ou a situação da partida mudou; nenhuma alteração foi salva."})
                return
            self._send(HTTPStatus.OK, {"ok": True, "boostMatchId": match_id})
            return
        if path != "/api/picks":
            self._send(HTTPStatus.NOT_FOUND, {"error": "Rota não encontrada."})
            return
        user = self._require_user()
        if user is None:
            return
        if user["role"] != "player":
            self._send(HTTPStatus.FORBIDDEN, {"error": "Somente participantes podem enviar palpites."})
            return
        try:
            body = self._json_body()
        except ValueError as exc:
            self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        picks = body.get("picks")
        requested_round_id = body.get("roundId")
        if not isinstance(picks, list) or len(picks) > 200:
            self._send(HTTPStatus.BAD_REQUEST, {"error": "A lista de palpites é inválida."})
            return
        if requested_round_id is not None and (
            not isinstance(requested_round_id, int)
            or isinstance(requested_round_id, bool)
            or requested_round_id <= 0
        ):
            self._send(HTTPStatus.BAD_REQUEST, {"error": "A rodada selecionada é inválida."})
            return
        try:
            with connect_db() as db:
                lock_wallet(db, user["id"])
                round_row = (
                    db.execute(
                        "SELECT id, competition_id, prize_cents FROM rounds "
                        "WHERE id = ? AND status = 'active'",
                        (requested_round_id,),
                    ).fetchone()
                    if requested_round_id is not None
                    else db.execute(
                        """
                        SELECT id, competition_id, prize_cents FROM rounds WHERE status = 'active'
                        ORDER BY CASE WHEN competition_id IS NULL THEN 0 ELSE 1 END,
                                 id DESC LIMIT 1
                        """
                    ).fetchone()
                )
                if round_row is None:
                    self._send(HTTPStatus.CONFLICT, {"error": "Não há uma rodada aberta para palpites."})
                    return
                match_rows = db.execute(
                    "SELECT id, starts_at, cancelled, home_result, away_result FROM matches WHERE round_id = ?",
                    (round_row["id"],),
                ).fetchall()
                deadline = (
                    competition_entry_deadline(db, round_row["competition_id"])
                    if round_row["competition_id"] is not None
                    else round_payment_deadline(db, round_row["id"])
                )
                payment = db.execute(
                    (
                        "SELECT paid, paid_at FROM competition_participants "
                        "WHERE competition_id = ? AND user_id = ?"
                        if round_row["competition_id"] is not None
                        else "SELECT paid, paid_at FROM payments WHERE round_id = ? AND user_id = ?"
                    ),
                    (
                        round_row["competition_id"]
                        if round_row["competition_id"] is not None
                        else round_row["id"],
                        user["id"],
                    ),
                ).fetchone()
                user_eligible = bool(
                    payment
                    and payment_is_eligible(bool(payment["paid"]), payment["paid_at"], deadline)
                )
                if round_row["competition_id"] is not None and not user_eligible:
                    self._send(
                        HTTPStatus.FORBIDDEN,
                        {
                            "error": (
                                "Apenas participantes com inscrição confirmada podem "
                                "enviar palpites para esta temporada."
                            )
                        },
                    )
                    return
                if round_row["competition_id"] is None and not user_eligible:
                    required_cents = int(round_row["prize_cents"])
                    available_cents = wallet_balance_cents(db, user["id"])
                    if available_cents < required_cents:
                        self._send(HTTPStatus.CONFLICT, {"error": (
                            "Saldo insuficiente para participar deste bolão. "
                            f"Seu saldo é R$ {available_cents / 100:.2f}; "
                            f"a inscrição custa R$ {required_cents / 100:.2f}. "
                            "Adicione saldo à carteira via Pix para enviar seus palpites."
                        )})
                        return
                if (
                    deadline is not None
                    and match_has_started(deadline)
                    and not user_eligible
                ):
                    self._send(
                        HTTPStatus.CONFLICT,
                        {
                            "error": (
                                "O prazo de pagamento terminou no início do primeiro jogo. "
                                "Você pode acompanhar a rodada, mas não pode mais palpitar."
                            )
                        },
                    )
                    return
                matches = {match["id"]: match for match in match_rows}
                now = datetime.now(timezone.utc)
                open_match_ids = {
                    match_id
                    for match_id, match in matches.items()
                    if not match["cancelled"]
                    and match["home_result"] is None and match["away_result"] is None
                    and not match_has_started(match["starts_at"], now)
                }
                submitted = set()
                to_save = []
                for pick in picks:
                    if not isinstance(pick, dict):
                        self._send(HTTPStatus.BAD_REQUEST, {"error": "Um dos palpites é inválido."})
                        return
                    match_id, home_score, away_score = (
                        pick.get("matchId"), pick.get("home"), pick.get("away")
                    )
                    if (
                        not isinstance(match_id, int)
                        or isinstance(match_id, bool)
                        or match_id not in matches
                        or match_id in submitted
                    ):
                        self._send(
                            HTTPStatus.BAD_REQUEST,
                            {"error": "Um dos palpites não corresponde a um jogo aberto da rodada."},
                        )
                        return
                    if match_id not in open_match_ids:
                        self._send(
                            HTTPStatus.CONFLICT,
                            {
                                "error": (
                                    "Esta partida foi anulada e não aceita palpites."
                                    if matches[match_id]["cancelled"]
                                    else "O prazo para palpitar neste jogo terminou porque a partida já começou."
                                )
                            },
                        )
                        return
                    if (
                        not isinstance(home_score, int)
                        or isinstance(home_score, bool)
                        or not isinstance(away_score, int)
                        or isinstance(away_score, bool)
                        or not 0 <= home_score <= 20
                        or not 0 <= away_score <= 20
                    ):
                        self._send(HTTPStatus.BAD_REQUEST, {"error": "Confira os placares: use números de 0 a 20."})
                        return
                    submitted.add(match_id)
                    to_save.append((user["id"], match_id, home_score, away_score))
                first_weekly = bool(to_save and round_row["competition_id"] is None and not (payment and payment["paid"])
                    and push_config() and not db.execute("""SELECT 1 FROM picks p JOIN matches m ON m.id=p.match_id
                        WHERE p.user_id=? AND m.round_id=? LIMIT 1""",(user["id"],round_row["id"])).fetchone())
                db.executemany(
                    """
                    INSERT INTO picks(user_id, match_id, home_score, away_score)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(user_id, match_id) DO UPDATE SET
                        home_score = excluded.home_score, away_score = excluded.away_score
                    """,
                    to_save,
                )
        except DB_INTEGRITY_ERRORS:
            self._send(HTTPStatus.CONFLICT, {"error": "O prazo ou a situação da partida mudou; nenhuma alteração foi salva."})
            return
        if first_weekly:
            send_push("admin_weekly")
        self._send(HTTPStatus.OK, {"ok": True})

    def do_DELETE(self) -> None:
        if not self._allow_mutation(json_required=False):
            return
        path = urlparse(self.path).path
        if not path.startswith("/api/admin/"):
            self._send(HTTPStatus.NOT_FOUND, {"error": "Rota não encontrada."})
            return
        admin = self._require_admin()
        if admin is None:
            return
        self._audit_actor = (admin["id"], admin["name"])
        self._admin_delete(path)

    def log_message(self, format: str, *args: object) -> None:
        print(f"{self.log_date_time_string()} {format % args}")


def main() -> None:
    host = os.environ.get("FUTSCORES_HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    if host not in ("127.0.0.1", "localhost", "::1") and not os.environ.get("FUTSCORES_ADMIN_PASSWORD"):
        raise RuntimeError(
            "Defina FUTSCORES_ADMIN_PASSWORD antes de disponibilizar o servidor na rede."
        )
    init_database()
    server = ThreadingHTTPServer((host, port), FutScoresHandler)
    print(f"Fut Scores disponível em http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor encerrado.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
