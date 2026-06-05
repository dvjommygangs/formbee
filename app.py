import os
import json
import hashlib
import smtplib
import sqlite3
from email.mime.text import MIMEText
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

DB = "formbee.db"
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", 587))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASS = os.environ.get("SMTP_PASS", "")
FROM_EMAIL = os.environ.get("FROM_EMAIL", "forms@formbee.io")

def init_db():
    conn = sqlite3.connect(DB)
    c = conn.cursor()
    c.execute("""CREATE TABLE IF NOT EXISTS forms (
        id TEXT PRIMARY KEY,
        email TEXT NOT NULL,
        created_at TEXT DEFAULT (datetime('now'))
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS submissions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        form_id TEXT NOT NULL,
        data TEXT NOT NULL,
        created_at TEXT DEFAULT (datetime('now'))
    )""")
    conn.commit()
    conn.close()

def generate_id():
    return hashlib.sha256(os.urandom(16)).hexdigest()[:12]

def send_email(to, subject, body):
    if not SMTP_USER:
        print(f"[EMAIL SIMULATED] To: {to} | Subject: {subject}")
        return True
    msg = MIMEText(body, "html")
    msg["Subject"] = subject
    msg["From"] = FROM_EMAIL
    msg["To"] = to
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as s:
            s.starttls()
            s.login(SMTP_USER, SMTP_PASS)
            s.send_message(msg)
        return True
    except Exception as e:
        print(f"Email error: {e}")
        return False

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        if path == "" or path == "/index.html":
            self.send_html(open("index.html").read())
        elif path == "/forms/new":
            self.send_html(open("new_form.html").read())
        elif path.startswith("/forms/") and len(path.split("/")) == 3:
            form_id = path.split("/")[2]
            conn = sqlite3.connect(DB)
            c = conn.cursor()
            c.execute("SELECT * FROM forms WHERE id=?", (form_id,))
            form = c.fetchone()
            if form:
                c.execute("SELECT * FROM submissions WHERE form_id=? ORDER BY created_at DESC", (form_id,))
                subs = c.fetchall()
                conn.close()
                rows = "".join(
                    f"<tr><td>{s[0]}</td><td>{s[2][:60]}...</td><td>{s[3]}</td></tr>"
                    for s in subs
                ) if subs else "<tr><td colspan='3'>No submissions yet</td></tr>"
                html = f"""<!DOCTYPE html><html><head><title>FormBee - {form_id}</title>
                <meta name="viewport" content="width=device-width,initial-scale=1">
                <link rel="preconnect" href="https://fonts.googleapis.com">
                <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700&display=swap" rel="stylesheet">
                <style>
                * {{margin:0;padding:0;box-sizing:border-box;}}
                body {{font-family:'Inter',sans-serif;background:#f5f7fa;color:#1a1a2e;padding:40px 20px;}}
                .container {{max-width:800px;margin:0 auto;}}
                h1 {{margin-bottom:4px;}}
                .form-id {{color:#6366f1;font-size:0.9rem;margin-bottom:24px;}}
                .endpoint {{background:#fff;padding:16px;border-radius:8px;margin-bottom:24px;border:1px solid #e2e8f0;}}
                .endpoint code {{background:#f1f5f9;padding:4px 8px;border-radius:4px;font-size:0.85rem;}}
                table {{width:100%;background:#fff;border-radius:8px;overflow:hidden;}}
                th {{background:#f8fafc;padding:10px 16px;text-align:left;font-size:0.8rem;color:#64748b;}}
                td {{padding:10px 16px;border-top:1px solid #f1f5f9;font-size:0.85rem;}}
                pre {{background:#1e293b;color:#e2e8f0;padding:16px;border-radius:8px;overflow-x:auto;font-size:0.85rem;}}
                </style></head><body>
                <div class="container">
                <h1>FormBee</h1>
                <p class="form-id">Form: {form_id} &middot; Submissions to: {form[1]}</p>
                <div class="endpoint">
                <strong>POST endpoint:</strong>
                <code>https://formbee.io/submit/{form_id}</code>
                </div>
                <table><thead><tr><th>#</th><th>Data</th><th>Date</th></tr></thead>
                <tbody>{rows}</tbody></table>
                <br><a href="/forms/new" style="color:#6366f1;text-decoration:none;font-weight:600;">&larr; New Form</a>
                </div></body></html>"""
                self.send_html(html)
            else:
                self.send_html("<h1>Form not found</h1>", 404)
        elif path == "/api":
            self.send_json({"status": "ok", "message": "FormBee API"})
        else:
            self.send_html("<h1>404 Not Found</h1>", 404)

    def do_POST(self):
        content_len = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_len).decode()
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        if path == "/forms/create":
            data = parse_qs(body) if self.headers.get("Content-Type", "").startswith("application/x-www-form-urlencoded") else json.loads(body) if body else {}
            email = data.get("email") if isinstance(data, dict) else data.get("email", "")
            if isinstance(email, list):
                email = email[0]
            if not email:
                self.send_json({"error": "email required"}, 400)
                return
            form_id = generate_id()
            conn = sqlite3.connect(DB)
            c = conn.cursor()
            c.execute("INSERT INTO forms (id, email) VALUES (?,?)", (form_id, email))
            conn.commit()
            conn.close()
            self.send_response(302)
            self.send_header("Location", f"/forms/{form_id}")
            self.end_headers()

        elif path.startswith("/submit/"):
            form_id = path.split("/")[2]
            conn = sqlite3.connect(DB)
            c = conn.cursor()
            c.execute("SELECT email FROM forms WHERE id=?", (form_id,))
            row = c.fetchone()
            if not row:
                conn.close()
                self.send_json({"error": "form not found"}, 404)
                return
            owner_email = row[0]
            data = parse_qs(body) if self.headers.get("Content-Type", "").startswith("application/x-www-form-urlencoded") else json.loads(body) if body else {}
            data_str = json.dumps(data, default=str)
            c.execute("INSERT INTO submissions (form_id, data) VALUES (?,?)", (form_id, data_str))
            conn.commit()
            conn.close()
            html_rows = "".join(f"<tr><td><strong>{k}</strong></td><td>{v}</td></tr>" for k, v in (data.items() if isinstance(data, dict) else []))
            email_html = f"<h2>New Form Submission</h2><table border='1' cellpadding='8' style='border-collapse:collapse;width:100%'>{html_rows}</table>"
            send_email(owner_email, f"New Form Submission - {form_id}", email_html)
            if self.headers.get("Accept") == "application/json" or self.headers.get("Content-Type", "").startswith("application/json"):
                self.send_json({"status": "ok", "message": "Form submitted"})
            else:
                self.send_response(302)
                self.send_header("Location", "/forms/new?success=1")
                self.end_headers()
        else:
            self.send_json({"error": "not found"}, 404)

    def send_html(self, html, code=200):
        self.send_response(code)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(html.encode())

    def send_json(self, data, code=200):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

PORT = int(os.environ.get("PORT", 8000))
if __name__ == "__main__":
    init_db()
    print(f"FormBee running on http://0.0.0.0:{PORT}")
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
