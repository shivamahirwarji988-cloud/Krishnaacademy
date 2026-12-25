#!/usr/bin/env python3
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sqlite3
import threading
from email import policy
from email.parser import BytesParser
from base64 import urlsafe_b64encode, urlsafe_b64decode
import binascii
from datetime import date, datetime, timedelta, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / "public"
UPLOADS = Path(os.environ.get("COACHING_UPLOADS", ROOT / "uploads"))
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
DATABASE = Path(os.environ.get("COACHING_DB", ROOT / "results.sqlite3"))
ADMIN_PASSWORD = os.environ.get("COACHING_ADMIN_PASSWORD", "")
SESSION_SECONDS = 8 * 60 * 60
COOKIE_SECURE = os.environ.get("COACHING_SECURE_COOKIES", "0") == "1"
PBKDF2_ROUNDS = 310_000
PASSWORD_SALT = secrets.token_bytes(16)
FAILURES = {}
LOOKUPS = {}
FAILURE_LOCK = threading.Lock()

if len(ADMIN_PASSWORD) < 14:
    raise SystemExit("Set COACHING_ADMIN_PASSWORD to a password of at least 14 characters.")
PASSWORD_HASH = hashlib.pbkdf2_hmac(
    "sha256", ADMIN_PASSWORD.encode(), PASSWORD_SALT, PBKDF2_ROUNDS
)


if DATABASE_URL:
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:
        raise SystemExit("Install the packages in requirements.txt to use DATABASE_URL.") from exc
    DB_INTEGRITY_ERROR = psycopg.IntegrityError
else:
    DB_INTEGRITY_ERROR = sqlite3.IntegrityError


class PostgresConnection:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, query, params=()):
        return self.connection.execute(query.replace("?", "%s"), params)

    def __enter__(self):
        self.connection.__enter__()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return self.connection.__exit__(exc_type, exc_value, traceback)


def connect():
    if DATABASE_URL:
        return PostgresConnection(
            psycopg.connect(
                DATABASE_URL,
                connect_timeout=10,
                prepare_threshold=None,
                row_factory=dict_row,
            )
        )
    db = sqlite3.connect(DATABASE, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def initialize():
    if not DATABASE_URL:
        DATABASE.parent.mkdir(parents=True, exist_ok=True)
    UPLOADS.mkdir(parents=True, exist_ok=True)
    schema = """
            CREATE TABLE IF NOT EXISTS students (
                id INTEGER PRIMARY KEY,
                class TEXT NOT NULL CHECK(class IN ('11', '12')),
                name TEXT NOT NULL,
                roll TEXT NOT NULL COLLATE NOCASE,
                dob TEXT NOT NULL,
                UNIQUE(class, roll)
            );
            CREATE TABLE IF NOT EXISTS tests (
                id INTEGER PRIMARY KEY,
                class TEXT NOT NULL CHECK(class IN ('11', '12')),
                title TEXT NOT NULL,
                held_on TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS results (
                student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
                test_id INTEGER NOT NULL REFERENCES tests(id) ON DELETE CASCADE,
                marks REAL NOT NULL,
                max_marks REAL NOT NULL,
                PRIMARY KEY(student_id, test_id)
            );
            CREATE TABLE IF NOT EXISTS result_pages (
                id INTEGER PRIMARY KEY,
                student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
                test_id INTEGER NOT NULL REFERENCES tests(id) ON DELETE CASCADE,
                page_number INTEGER NOT NULL,
                file_name TEXT NOT NULL,
                mime_type TEXT NOT NULL,
                original_name TEXT NOT NULL,
                data BLOB,
                UNIQUE(student_id, test_id, page_number)
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                csrf TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS login_attempts (
                address TEXT PRIMARY KEY,
                count INTEGER NOT NULL,
                window_start TEXT NOT NULL
            );
            """
    if DATABASE_URL:
        schema = (
            schema.replace("id INTEGER PRIMARY KEY", "id BIGSERIAL PRIMARY KEY")
            .replace("student_id INTEGER NOT NULL REFERENCES", "student_id BIGINT NOT NULL REFERENCES")
            .replace("test_id INTEGER NOT NULL REFERENCES", "test_id BIGINT NOT NULL REFERENCES")
            .replace("roll TEXT NOT NULL COLLATE NOCASE", "roll TEXT NOT NULL")
            .replace("data BLOB", "data BYTEA")
        )
        with connect() as db:
            for statement in schema.split(";"):
                if statement.strip():
                    db.execute(statement)
            db.execute("ALTER TABLE result_pages ADD COLUMN IF NOT EXISTS data BYTEA")
    else:
        with connect() as db:
            db.executescript(schema)
            columns = {
                row["name"] for row in db.execute("PRAGMA table_info(result_pages)").fetchall()
            }
            if "data" not in columns:
                db.execute("ALTER TABLE result_pages ADD COLUMN data BLOB")


def valid_date(value):
    try:
        date.fromisoformat(value)
        return True
    except (TypeError, ValueError):
        return False


def sign_result_page(page_id, student_id, test_id):
    expires = int(datetime.now(timezone.utc).timestamp()) + 3600
    payload = f"{page_id}.{student_id}.{test_id}.{expires}"
    signature = hmac.new(PASSWORD_HASH, payload.encode(), hashlib.sha256).digest()
    token = (
        urlsafe_b64encode(payload.encode()).decode().rstrip("=")
        + "."
        + urlsafe_b64encode(signature).decode().rstrip("=")
    )
    return token


def verify_result_page_token(token):
    try:
        payload_part, signature_part = token.rsplit(".", 1)
        payload = urlsafe_b64decode(payload_part + "=" * (-len(payload_part) % 4))
        signature = urlsafe_b64decode(signature_part + "=" * (-len(signature_part) % 4))
        expected = hmac.new(PASSWORD_HASH, payload, hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected):
            return None
        page_id, student_id, test_id, expires = payload.decode().split(".")
        if int(expires) < int(datetime.now(timezone.utc).timestamp()):
            return None
        return int(page_id), int(student_id), int(test_id)
    except (ValueError, binascii.Error, UnicodeDecodeError):
        return None


class AppHandler(BaseHTTPRequestHandler):
    server_version = "CoachingResults/1.0"
    sys_version = ""

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args))

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
            "form-action 'self'; base-uri 'self'",
        )
        super().end_headers()

    def send_json(self, status, value, headers=None):
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def error(self, status, message):
        self.send_json(status, {"error": message})

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("Invalid request size.")
        if length < 1 or length > 16_384:
            raise ValueError("Request is empty or too large.")
        try:
            data = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ValueError("Request must contain valid JSON.")
        if not isinstance(data, dict):
            raise ValueError("Request must be a JSON object.")
        return data

    def read_multipart(self):
        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type:
            raise ValueError("Please upload image files.")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("Invalid upload size.")
        if length < 1 or length > 40_000_000:
            raise ValueError("Upload must contain files and be smaller than 40 MB.")
        body = self.rfile.read(length)
        raw = (
            f"Content-Type: {content_type}\r\n"
            "MIME-Version: 1.0\r\n\r\n"
        ).encode() + body
        message = BytesParser(policy=policy.default).parsebytes(raw)
        if not message.is_multipart():
            raise ValueError("Could not read the selected files.")
        fields = {}
        files = []
        for part in message.iter_parts():
            name = part.get_param("name", header="content-disposition")
            filename = part.get_filename()
            payload = part.get_payload(decode=True)
            if filename:
                files.append((filename, payload or b"", part.get_content_type()))
            elif name:
                fields[name] = (payload or b"").decode("utf-8", "replace").strip()
        return fields, files

    def request_path(self):
        return urlparse(self.path).path

    def query(self):
        return parse_qs(urlparse(self.path).query)

    def cookie_value(self, key):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except Exception:
            return ""
        return cookie[key].value if key in cookie else ""

    def current_session(self):
        token = self.cookie_value("coaching_session")
        if not token:
            return None
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        with connect() as db:
            row = db.execute(
                "SELECT csrf, expires_at FROM sessions WHERE token_hash = ?",
                (token_hash,),
            ).fetchone()
            if not row:
                return None
            if row["expires_at"] <= datetime.now(timezone.utc).isoformat():
                db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
                return None
            return {"token_hash": token_hash, "csrf": row["csrf"]}

    def require_admin(self):
        session = self.current_session()
        if not session:
            self.error(401, "Please sign in again.")
            return None
        if not hmac.compare_digest(
            self.headers.get("X-CSRF-Token", ""), session["csrf"]
        ):
            self.error(403, "Security token expired. Refresh and try again.")
            return None
        return session

    def do_GET(self):
        routes = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/results": ("index.html", "text/html; charset=utf-8"),
            "/result": ("index.html", "text/html; charset=utf-8"),
            "/student-results": ("index.html", "text/html; charset=utf-8"),
            "/admin": ("admin.html", "text/html; charset=utf-8"),
            "/platform": ("platform.html", "text/html; charset=utf-8"),
            "/platform.js": ("platform.js", "text/javascript; charset=utf-8"),
            "/platform.css": ("platform.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/styles.css": ("styles.css", "text/css; charset=utf-8"),
        }
        path = self.request_path()
        if path in routes:
            filename, content_type = routes[path]
            body = (PUBLIC / filename).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/me":
            session = self.current_session()
            self.send_json(200, {"authenticated": bool(session), "csrf": session["csrf"] if session else ""})
            return
        if path == "/api/tests":
            class_name = self.query().get("class", [""])[0]
            if class_name not in ("11", "12"):
                return self.error(400, "Choose class 11 or 12.")
            with connect() as db:
                rows = db.execute(
                    "SELECT id, class, title, held_on FROM tests WHERE class = ? "
                    "ORDER BY held_on DESC, id DESC",
                    (class_name,),
                ).fetchall()
            self.send_json(200, {"tests": [dict(row) for row in rows]})
            return
        if path.startswith("/api/result-page/"):
            try:
                page_id = int(path.rsplit("/", 1)[1])
            except ValueError:
                return self.error(404, "Page not found.")
            verified = verify_result_page_token(self.query().get("token", [""])[0])
            if not verified or verified[0] != page_id:
                return self.error(403, "This page link has expired or is invalid.")
            _, student_id, test_id = verified
            with connect() as db:
                row = db.execute(
                    "SELECT file_name, mime_type, original_name, data FROM result_pages "
                    "WHERE id = ? AND student_id = ? AND test_id = ?",
                    (page_id, student_id, test_id),
                ).fetchone()
            if not row:
                return self.error(404, "Page not found.")
            body = row["data"]
            if body is None:
                file_path = UPLOADS / row["file_name"]
                if not file_path.is_file():
                    return self.error(404, "Page file is unavailable.")
                body = file_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", row["mime_type"])
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "private, max-age=300")
            self.send_header("Content-Disposition", 'inline; filename="answer-page"')
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/students":
            if not self.require_admin():
                return
            search = self.query().get("q", [""])[0].strip()[:80]
            with connect() as db:
                rows = db.execute(
                    "SELECT id, class, name, roll FROM students "
                    "WHERE LOWER(name) LIKE LOWER(?) OR LOWER(roll) LIKE LOWER(?) "
                    "ORDER BY class, roll LIMIT 100",
                    (f"%{search}%", f"%{search}%"),
                ).fetchall()
            self.send_json(200, {"students": [dict(row) for row in rows]})
            return
        return self.error(404, "Not found.")

    def login_allowed(self):
        address = self.client_address[0]
        now = datetime.now(timezone.utc)
        with FAILURE_LOCK:
            for entry in list(FAILURES):
                if now - FAILURES[entry][1] >= timedelta(minutes=15):
                    del FAILURES[entry]
            count, window_start = FAILURES.get(address, (0, now))
            if now - window_start >= timedelta(minutes=15):
                count, window_start = 0, now
            FAILURES[address] = (count, window_start)
            return count < 5

    def lookup_allowed(self):
        address = self.client_address[0]
        now = datetime.now(timezone.utc)
        with FAILURE_LOCK:
            for entry in list(LOOKUPS):
                if now - LOOKUPS[entry][1] >= timedelta(minutes=15):
                    del LOOKUPS[entry]
            count, window_start = LOOKUPS.get(address, (0, now))
            if now - window_start >= timedelta(minutes=15):
                count, window_start = 0, now
            LOOKUPS[address] = (count, window_start)
            if count >= 30:
                return False
            LOOKUPS[address] = (count + 1, window_start)
            return True

    def register_login_failure(self):
        address = self.client_address[0]
        now = datetime.now(timezone.utc)
        with FAILURE_LOCK:
            count, window_start = FAILURES.get(address, (0, now))
            if now - window_start >= timedelta(minutes=15):
                count, window_start = 0, now
            FAILURES[address] = (count + 1, window_start)

    def do_POST(self):
        path = self.request_path()
        if path == "/api/result-pages":
            return self.upload_result_pages()
        try:
            data = self.read_json()
        except ValueError as exc:
            return self.error(400, str(exc))

        if path == "/api/login":
            if not self.login_allowed():
                return self.error(429, "Too many sign-in attempts. Try again in 15 minutes.")
            candidate = data.get("password", "")
            if not isinstance(candidate, str) or len(candidate) > 1024:
                candidate = ""
            candidate_hash = hashlib.pbkdf2_hmac(
                "sha256", candidate.encode(), PASSWORD_SALT, PBKDF2_ROUNDS
            )
            if not hmac.compare_digest(candidate_hash, PASSWORD_HASH):
                self.register_login_failure()
                return self.error(401, "Incorrect password.")
            with FAILURE_LOCK:
                FAILURES.pop(self.client_address[0], None)
            token = secrets.token_urlsafe(32)
            csrf = secrets.token_urlsafe(24)
            expires = datetime.now(timezone.utc) + timedelta(seconds=SESSION_SECONDS)
            with connect() as db:
                db.execute(
                    "INSERT INTO sessions(token_hash, csrf, expires_at) VALUES (?, ?, ?)",
                    (
                        hashlib.sha256(token.encode()).hexdigest(),
                        csrf,
                        expires.isoformat(),
                    ),
                )
            cookie = (
                f"coaching_session={token}; HttpOnly; SameSite=Strict; "
                f"Path=/; Max-Age={SESSION_SECONDS}"
            )
            if COOKIE_SECURE:
                cookie += "; Secure"
            return self.send_json(200, {"authenticated": True, "csrf": csrf}, {"Set-Cookie": cookie})

        if path == "/api/logout":
            session = self.require_admin()
            if not session:
                return
            with connect() as db:
                db.execute(
                    "DELETE FROM sessions WHERE token_hash = ?", (session["token_hash"],)
                )
            return self.send_json(
                200,
                {"authenticated": False},
                {"Set-Cookie": "coaching_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"},
            )

        if path in ("/api/students", "/api/tests", "/api/results"):
            if not self.require_admin():
                return
            try:
                if path == "/api/students":
                    return self.create_student(data)
                if path == "/api/tests":
                    return self.create_test(data)
                return self.save_result(data)
            except ValueError as exc:
                return self.error(400, str(exc))
            except DB_INTEGRITY_ERROR:
                return self.error(409, "That record already exists or refers to missing data.")
        if path == "/api/lookup":
            if not self.lookup_allowed():
                return self.error(429, "Too many searches. Please try again in 15 minutes.")
            return self.lookup_result(data)
        return self.error(404, "Not found.")

    def upload_result_pages(self):
        if not self.require_admin():
            return
        try:
            fields, files = self.read_multipart()
        except ValueError as exc:
            return self.error(400, str(exc))
        class_name = fields.get("class", "")
        roll = fields.get("roll", "").strip().upper()
        try:
            test_id = int(fields.get("test_id", ""))
        except (TypeError, ValueError, OverflowError):
            return self.error(400, "Choose a test.")
        if class_name not in ("11", "12") or not re.fullmatch(r"[A-Z0-9/-]{1,20}", roll):
            return self.error(400, "Enter a valid class and roll number.")
        if not files:
            return self.error(400, "Select at least one answer-copy image.")
        if len(files) > 20:
            return self.error(400, "Upload up to 20 pages at a time.")
        with connect() as db:
            student = db.execute(
                "SELECT id FROM students WHERE class = ? AND roll = ?", (class_name, roll)
            ).fetchone()
            if not student:
                return self.error(404, "No student found with that class and roll number.")
            test = db.execute(
                "SELECT id FROM tests WHERE id = ? AND class = ?", (test_id, class_name)
            ).fetchone()
            if not test:
                return self.error(404, "That test was not found.")
            result = db.execute(
                "SELECT 1 FROM results WHERE student_id = ? AND test_id = ?",
                (student["id"], test["id"]),
            ).fetchone()
            if not result:
                return self.error(400, "Save this student's marks before uploading answer-copy pages.")
            page_row = db.execute(
                "SELECT COALESCE(MAX(page_number), 0) AS max_page FROM result_pages "
                "WHERE student_id = ? AND test_id = ?",
                (student["id"], test["id"]),
            ).fetchone()
            next_page = page_row["max_page"] + 1
            saved = []
            for filename, content, claimed_type in files:
                if len(content) > 8_000_000:
                    return self.error(400, f"{filename} is larger than 8 MB.")
                if content.startswith(b"\xff\xd8\xff"):
                    mime_type, extension = "image/jpeg", ".jpg"
                elif content.startswith(b"\x89PNG\r\n\x1a\n"):
                    mime_type, extension = "image/png", ".png"
                elif len(content) >= 12 and content.startswith(b"RIFF") and content[8:12] == b"WEBP":
                    mime_type, extension = "image/webp", ".webp"
                else:
                    return self.error(400, f"{filename} is not a valid JPG, PNG or WEBP image.")
                safe_name = f"{secrets.token_hex(16)}{extension}"
                cursor = db.execute(
                    "INSERT INTO result_pages(student_id, test_id, page_number, file_name, mime_type, original_name, data) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING id",
                    (
                        student["id"], test["id"], next_page, safe_name, mime_type,
                        filename[:150], content,
                    ),
                ).fetchone()
                saved.append({"id": cursor["id"], "page": next_page, "name": filename[:150]})
                next_page += 1
        self.send_json(201, {"uploaded": len(saved), "pages": saved})

    def create_student(self, data):
        class_name = str(data.get("class", ""))
        name = data.get("name", "").strip() if isinstance(data.get("name"), str) else ""
        roll = data.get("roll", "").strip().upper() if isinstance(data.get("roll"), str) else ""
        dob = data.get("dob", "")
        if class_name not in ("11", "12"):
            raise ValueError("Choose class 11 or 12.")
        if not name or len(name) > 100:
            raise ValueError("Student name must be between 1 and 100 characters.")
        if not re.fullmatch(r"[A-Z0-9/-]{1,20}", roll):
            raise ValueError("Roll number can contain letters, numbers, / and - (up to 20 characters).")
        if not valid_date(dob) or dob > date.today().isoformat():
            raise ValueError("Enter a valid date of birth.")
        with connect() as db:
            cursor = db.execute(
                "INSERT INTO students(class, name, roll, dob) VALUES (?, ?, ?, ?) RETURNING id",
                (class_name, name, roll, dob),
            ).fetchone()
        self.send_json(201, {"id": cursor["id"], "name": name, "roll": roll})

    def create_test(self, data):
        class_name = str(data.get("class", ""))
        title = data.get("title", "").strip() if isinstance(data.get("title"), str) else ""
        held_on = data.get("held_on", "")
        if class_name not in ("11", "12"):
            raise ValueError("Choose class 11 or 12.")
        if not title or len(title) > 80:
            raise ValueError("Test name must be between 1 and 80 characters.")
        if not valid_date(held_on):
            raise ValueError("Enter the test date.")
        with connect() as db:
            cursor = db.execute(
                "INSERT INTO tests(class, title, held_on) VALUES (?, ?, ?) RETURNING id",
                (class_name, title, held_on),
            ).fetchone()
        self.send_json(201, {"id": cursor["id"], "class": class_name, "title": title, "held_on": held_on})

    def save_result(self, data):
        class_name = str(data.get("class", ""))
        roll = data.get("roll", "").strip().upper() if isinstance(data.get("roll"), str) else ""
        test_id = data.get("test_id")
        try:
            test_id = int(test_id)
            marks = float(data.get("marks"))
            max_marks = float(data.get("max_marks"))
        except (TypeError, ValueError, OverflowError):
            raise ValueError("Enter valid marks, maximum marks and test.")
        if class_name not in ("11", "12"):
            raise ValueError("Choose class 11 or 12.")
        if not re.fullmatch(r"[A-Z0-9/-]{1,20}", roll):
            raise ValueError("Enter a valid roll number.")
        if not math.isfinite(marks) or not math.isfinite(max_marks) or max_marks <= 0 or marks < 0 or marks > max_marks:
            raise ValueError("Marks must be between 0 and the maximum marks.")
        with connect() as db:
            student = db.execute(
                "SELECT id FROM students WHERE class = ? AND roll = ?", (class_name, roll)
            ).fetchone()
            test = db.execute(
                "SELECT id FROM tests WHERE id = ? AND class = ?", (test_id, class_name)
            ).fetchone()
            if not student:
                raise ValueError("No student found with that class and roll number.")
            if not test:
                raise ValueError("That test does not belong to the selected class.")
            db.execute(
                "INSERT INTO results(student_id, test_id, marks, max_marks) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(student_id, test_id) DO UPDATE SET marks=excluded.marks, max_marks=excluded.max_marks",
                (student["id"], test["id"], marks, max_marks),
            )
        self.send_json(200, {"saved": True})

    def lookup_result(self, data):
        class_name = str(data.get("class", ""))
        roll = data.get("roll", "").strip().upper() if isinstance(data.get("roll"), str) else ""
        dob = data.get("dob", "")
        try:
            test_id = int(data.get("test_id"))
        except (TypeError, ValueError, OverflowError):
            return self.error(400, "Choose a test.")
        if class_name not in ("11", "12") or not re.fullmatch(r"[A-Z0-9/-]{1,20}", roll):
            return self.error(400, "Enter a valid class and roll number.")
        if not valid_date(dob) or dob > date.today().isoformat():
            return self.error(400, "Enter a valid date of birth.")
        with connect() as db:
            row = db.execute(
                "SELECT s.id AS student_id, s.name, s.roll, s.class, t.id AS test_id, "
                "t.title, t.held_on, r.marks, r.max_marks "
                "FROM students s JOIN results r ON r.student_id = s.id "
                "JOIN tests t ON t.id = r.test_id "
                "WHERE s.class = ? AND s.roll = ? AND s.dob = ? AND t.id = ? AND t.class = ?",
                (class_name, roll, dob, test_id, class_name),
            ).fetchone()
        if not row:
            return self.error(404, "No result found. Check the details or contact your coaching centre.")
        result = dict(row)
        student_id = result.pop("student_id")
        test_id_value = result.pop("test_id")
        with connect() as db:
            pages = db.execute(
                "SELECT id, page_number, original_name FROM result_pages "
                "WHERE student_id = ? AND test_id = ? ORDER BY page_number",
                (student_id, test_id_value),
            ).fetchall()
        result["pages"] = [
            {
                "page": page["page_number"],
                "name": page["original_name"],
                "url": (
                    f"/api/result-page/{page['id']}?"
                    f"token={sign_result_page(page['id'], student_id, test_id_value)}"
                ),
            }
            for page in pages
        ]
        self.send_json(200, {"result": result})

    def do_HEAD(self):
        self.send_error(405)

    def do_PUT(self):
        return self.error(405, "Method not allowed.")

    def do_DELETE(self):
        return self.error(405, "Method not allowed.")


if __name__ == "__main__":
    initialize()
    host = os.environ.get("COACHING_HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer((host, port), AppHandler)
    print(f"Coaching results ready at http://{host}:{port}/ (admin: /admin)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server.")
        server.server_close()
