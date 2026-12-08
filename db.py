"""Ma'lumotlar bazasi qatlami: SQLite (lokal) va PostgreSQL (hosting) uchun bitta interfeys."""
import os
import sqlite3

DATABASE_URL = os.environ.get('DATABASE_URL')
if DATABASE_URL and DATABASE_URL.startswith('postgres://'):
    DATABASE_URL = 'postgresql://' + DATABASE_URL[len('postgres://'):]
if DATABASE_URL:
    import psycopg2

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# Vercel'da fayl tizimi faqat o'qish uchun, shuning uchun vaqtincha /tmp ishlatiladi
SQLITE_PATH = os.environ.get('SQLITE_PATH') or (
    '/tmp/database.db' if os.environ.get('VERCEL') else os.path.join(BASE_DIR, 'database.db'))


class DB:
    """with DB() as db: ... — chiqishda avtomatik commit/rollback va close."""

    def __init__(self):
        self.pg = bool(DATABASE_URL)
        if self.pg:
            extra = {} if 'sslmode=' in DATABASE_URL else {'sslmode': 'require'}
            self.conn = psycopg2.connect(DATABASE_URL, **extra)
        else:
            self.conn = sqlite3.connect(SQLITE_PATH)
            self.conn.row_factory = sqlite3.Row

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type:
                self.conn.rollback()
            else:
                self.conn.commit()
        finally:
            self.conn.close()

    def _sql(self, sql):
        return sql.replace('?', '%s') if self.pg else sql

    def all(self, sql, params=()):
        cur = self.conn.cursor()
        cur.execute(self._sql(sql), tuple(params))
        if self.pg:
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        else:
            rows = [dict(r) for r in cur.fetchall()]
        cur.close()
        return rows

    def one(self, sql, params=()):
        rows = self.all(sql, params)
        return rows[0] if rows else None

    def run(self, sql, params=()):
        cur = self.conn.cursor()
        cur.execute(self._sql(sql), tuple(params))
        n = cur.rowcount
        cur.close()
        return n

    def insert(self, sql, params=()):
        """INSERT qilib, yangi qator id sini qaytaradi."""
        cur = self.conn.cursor()
        if self.pg:
            cur.execute(self._sql(sql) + ' RETURNING id', tuple(params))
            new_id = cur.fetchone()[0]
        else:
            cur.execute(sql, tuple(params))
            new_id = cur.lastrowid
        cur.close()
        return new_id


def init_db():
    from seed import seed_demo
    try:
        with DB() as db:
            idc = 'SERIAL PRIMARY KEY' if db.pg else 'INTEGER PRIMARY KEY AUTOINCREMENT'

            if not db.pg:
                cols = [r[1] for r in db.conn.execute('PRAGMA table_info(users)').fetchall()]
                if cols and 'email' not in cols:      # juda eski sxema
                    db.run('DROP TABLE users')
                    db.run('DROP TABLE IF EXISTS progress')

            db.run(f'''CREATE TABLE IF NOT EXISTS users (
                id {idc}, username TEXT, email TEXT UNIQUE NOT NULL, phone TEXT,
                role TEXT DEFAULT 'student', created_at TEXT)''')
            # Oldingi versiyada yaratilgan users jadvaliga yangi ustunlarni qo'shish
            if db.pg:
                db.run("ALTER TABLE users ADD COLUMN IF NOT EXISTS role TEXT DEFAULT 'student'")
                db.run("ALTER TABLE users ADD COLUMN IF NOT EXISTS created_at TEXT")
            else:
                cols = [r[1] for r in db.conn.execute('PRAGMA table_info(users)').fetchall()]
                if 'role' not in cols:
                    db.run("ALTER TABLE users ADD COLUMN role TEXT DEFAULT 'student'")
                if 'created_at' not in cols:
                    db.run("ALTER TABLE users ADD COLUMN created_at TEXT")

            db.run(f'''CREATE TABLE IF NOT EXISTS subjects (
                id {idc}, name TEXT NOT NULL, icon TEXT DEFAULT '📘')''')
            db.run(f'''CREATE TABLE IF NOT EXISTS tests (
                id {idc}, subject_id INTEGER, title TEXT NOT NULL, description TEXT DEFAULT '',
                duration_min INTEGER DEFAULT 10, pass_percent INTEGER DEFAULT 60,
                is_published INTEGER DEFAULT 1, created_at TEXT)''')
            db.run(f'''CREATE TABLE IF NOT EXISTS questions (
                id {idc}, test_id INTEGER, text TEXT NOT NULL, options TEXT NOT NULL,
                correct INTEGER NOT NULL, explanation TEXT DEFAULT '', position INTEGER DEFAULT 0)''')
            db.run(f'''CREATE TABLE IF NOT EXISTS attempts (
                id {idc}, user_id INTEGER, test_id INTEGER, status TEXT DEFAULT 'in_progress',
                started_at TEXT, finished_at TEXT, limit_sec INTEGER DEFAULT 0,
                q_order TEXT, answers TEXT DEFAULT '{{}}',
                score INTEGER DEFAULT 0, total INTEGER DEFAULT 0, percent INTEGER DEFAULT 0,
                passed INTEGER DEFAULT 0, duration_sec INTEGER DEFAULT 0)''')
            db.run('CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)')
            db.run('CREATE INDEX IF NOT EXISTS idx_att_user ON attempts(user_id)')
            db.run('CREATE INDEX IF NOT EXISTS idx_att_test ON attempts(test_id)')
            db.run('CREATE INDEX IF NOT EXISTS idx_q_test ON questions(test_id)')

            if not db.one("SELECT v FROM meta WHERE k = 'seeded'"):
                if not db.one('SELECT id FROM tests LIMIT 1'):
                    seed_demo(db)
                db.run("INSERT INTO meta (k, v) VALUES ('seeded', '1')")
    except Exception as e:
        print('init_db xatosi:', e)