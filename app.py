import hmac
import json
import os
import random
import re
from datetime import datetime, timedelta, timezone
from functools import wraps
from secrets import token_hex

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)
from markupsafe import Markup

from db import DB, init_db

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'dev-only-change-me')
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=30)
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

ADMIN_EMAILS = {e.strip().lower() for e in os.environ.get('ADMIN_EMAILS', '').split(',') if e.strip()}
TZ_OFFSET = int(os.environ.get('TZ_OFFSET', '5'))      # O'zbekiston: UTC+5
GRACE_SEC = 20                                          # vaqt tugagandan keyin javob qabul qilish zaxirasi
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')

init_db()


# ───────────────────────── Yordamchilar ─────────────────────────

def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(dt):
    return dt.isoformat(timespec='seconds')


def parse(s):
    return datetime.fromisoformat(s)


@app.template_filter('dt')
def fmt_dt(s):
    if not s:
        return '—'
    try:
        return (parse(s) + timedelta(hours=TZ_OFFSET)).strftime('%d.%m.%Y %H:%M')
    except ValueError:
        return s


@app.template_filter('dur')
def fmt_dur(sec):
    sec = int(sec or 0)
    m, s = divmod(sec, 60)
    return f'{m} daq {s:02d} s' if m else f'{s} s'


def csrf_token():
    if 'csrf' not in session:
        session['csrf'] = token_hex(16)
    return session['csrf']


@app.before_request
def check_csrf():
    if request.method == 'POST':
        sent = request.form.get('_csrf') or request.headers.get('X-CSRF-Token') or ''
        token = session.get('csrf') or ''
        if not token or not hmac.compare_digest(token, sent):
            abort(400)


def current_user():
    if 'user' in g:
        return g.user
    g.user = None
    uid = session.get('uid')
    if uid:
        with DB() as db:
            g.user = db.one('SELECT id, username, email, phone, role, created_at FROM users WHERE id = ?', (uid,))
        if not g.user:
            session.pop('uid', None)
    return g.user


@app.context_processor
def inject_globals():
    return {
        'me': current_user(),
        'csrf': lambda: Markup(f'<input type="hidden" name="_csrf" value="{csrf_token()}">'),
        'csrf_token': csrf_token,
    }


def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if not current_user():
            return redirect(url_for('login', next=request.path))
        return fn(*a, **kw)
    return wrapper


def admin_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        user = current_user()
        if not user:
            return redirect(url_for('login', next=request.path))
        if user['role'] != 'admin':
            abort(403)
        return fn(*a, **kw)
    return wrapper


def safe_next(default='dashboard'):
    nxt = request.values.get('next') or ''
    if nxt.startswith('/') and not nxt.startswith('//'):
        return nxt
    return url_for(default)


def to_int(value, default, lo, hi):
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def log_in(user_id):
    session['uid'] = user_id
    session.permanent = True
    csrf_token()


# ───────────────────────── Test topshirish mantiqi ─────────────────────────

def remaining_sec(a):
    """Qolgan vaqt (soniya). Vaqt cheklanmagan bo'lsa None."""
    if not a['limit_sec']:
        return None
    elapsed = (utcnow() - parse(a['started_at'])).total_seconds()
    return int(a['limit_sec'] - elapsed)


def grade_and_finish(db, a, answers):
    """Javoblarni serverda tekshirib, urinishni yakunlaydi."""
    order = json.loads(a['q_order'] or '[]')
    ids = [o['id'] for o in order]
    qs = {}
    if ids:
        marks = ','.join('?' * len(ids))
        qs = {q['id']: q for q in db.all(f'SELECT id, options, correct FROM questions WHERE id IN ({marks})', ids)}
    score, clean = 0, {}
    for o in order:
        q = qs.get(o['id'])
        if not q:
            continue
        v = answers.get(str(o['id']))
        if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < len(json.loads(q['options'])):
            clean[str(o['id'])] = v
            if v == q['correct']:
                score += 1
    total = len(qs)
    percent = int(100 * score / total + 0.5) if total else 0
    test = db.one('SELECT pass_percent FROM tests WHERE id = ?', (a['test_id'],))
    passed = 1 if percent >= (test['pass_percent'] if test else 60) else 0
    spent = int((utcnow() - parse(a['started_at'])).total_seconds())
    if a['limit_sec']:
        spent = min(spent, a['limit_sec'])
    db.run('UPDATE attempts SET status = ?, finished_at = ?, answers = ?, score = ?, total = ?, '
           'percent = ?, passed = ?, duration_sec = ? WHERE id = ? AND status = ?',
           ('finished', iso(utcnow()), json.dumps(clean), score, total, percent, passed, spent, a['id'], 'in_progress'))
    return db.one('SELECT * FROM attempts WHERE id = ?', (a['id'],))


def ensure_fresh(db, a):
    """Vaqti o'tib ketgan urinishni avtomatik yakunlaydi."""
    if a['status'] == 'in_progress':
        r = remaining_sec(a)
        if r is not None and r < -GRACE_SEC:
            return grade_and_finish(db, a, json.loads(a['answers'] or '{}'))
    return a


def clean_answers(raw, order):
    allowed = {str(o['id']) for o in order}
    out = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            if str(k) in allowed and isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 10:
                out[str(k)] = v
    return out


# ───────────────────────── Ochiq sahifalar ─────────────────────────

@app.route('/')
def landing():
    if current_user():
        return redirect(url_for('dashboard'))
    with DB() as db:
        subjects = db.all('SELECT s.id, s.name, s.icon, '
                          '(SELECT COUNT(*) FROM tests t WHERE t.subject_id = s.id AND t.is_published = 1) AS n '
                          'FROM subjects s ORDER BY s.id')
    return render_template('landing.html', subjects=[s for s in subjects if s['n']])


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user():
        return redirect(url_for('dashboard'))
    ctx = {'mode': 'login', 'next': request.values.get('next', '')}
    if request.method == 'POST':
        email = (request.form.get('email') or '').strip().lower()
        ctx['email'] = email
        if not EMAIL_RE.match(email):
            flash('To‘g‘ri email manzil kiriting.', 'error')
            return render_template('auth.html', **ctx)
        with DB() as db:
            user = db.one('SELECT id, role FROM users WHERE email = ?', (email,))
            if user and email in ADMIN_EMAILS and user['role'] != 'admin':
                db.run("UPDATE users SET role = 'admin' WHERE id = ?", (user['id'],))
        if not user:
            flash('Bu email bilan akkaunt topilmadi.', 'error')
            ctx['suggest_register'] = True
            return render_template('auth.html', **ctx)
        log_in(user['id'])
        return redirect(safe_next())
    return render_template('auth.html', **ctx)


@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user():
        return redirect(url_for('dashboard'))
    ctx = {'mode': 'register', 'next': request.values.get('next', '')}
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        email = (request.form.get('email') or '').strip().lower()
        phone = (request.form.get('phone') or '').strip()
        ctx.update(username=username, email=email, phone=phone)
        digits = re.sub(r'\D', '', phone)
        error = None
        if not 2 <= len(username) <= 30:
            error = 'Ismingiz 2 tadan 30 tagacha belgidan iborat bo‘lsin.'
        elif not EMAIL_RE.match(email):
            error = 'To‘g‘ri email manzil kiriting.'
        elif phone and not 9 <= len(digits) <= 15:
            error = 'Telefon raqamni to‘liq kiriting yoki bo‘sh qoldiring.'
        if error:
            flash(error, 'error')
            return render_template('auth.html', **ctx)
        with DB() as db:
            if db.one('SELECT id FROM users WHERE email = ?', (email,)):
                flash('Bu email allaqachon ro‘yxatdan o‘tgan.', 'error')
                ctx['suggest_login'] = True
                return render_template('auth.html', **ctx)
            first = db.one('SELECT COUNT(*) AS n FROM users')['n'] == 0
            role = 'admin' if first or email in ADMIN_EMAILS else 'student'
            uid = db.insert('INSERT INTO users (username, email, phone, role, created_at) VALUES (?, ?, ?, ?, ?)',
                            (username, email, phone, role, iso(utcnow())))
        log_in(uid)
        if role == 'admin':
            flash('Siz birinchi foydalanuvchisiz, shuning uchun sizga administrator huquqi berildi.', 'success')
        return redirect(safe_next())
    return render_template('auth.html', **ctx)


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('landing'))


# ───────────────────────── Talaba sahifalari ─────────────────────────

def user_stats(db, user_id):
    rows = db.all("SELECT test_id, percent, passed FROM attempts WHERE user_id = ? AND status = 'finished'", (user_id,))
    best = {}
    for r in rows:
        best[r['test_id']] = max(best.get(r['test_id'], 0), r['percent'])
    return {
        'taken': len(rows),
        'tests': len(best),
        'avg': int(sum(r['percent'] for r in rows) / len(rows) + 0.5) if rows else 0,
        'best': max((r['percent'] for r in rows), default=0),
        'passed': sum(1 for r in rows if r['passed']),
        'best_by_test': best,
    }


@app.route('/dashboard')
@login_required
def dashboard():
    user = current_user()
    with DB() as db:
        tests = db.all(
            'SELECT t.id, t.title, t.description, t.duration_min, t.pass_percent, s.id AS subject_id, '
            's.name AS subject_name, s.icon AS subject_icon, '
            '(SELECT COUNT(*) FROM questions q WHERE q.test_id = t.id) AS qcount '
            'FROM tests t JOIN subjects s ON s.id = t.subject_id WHERE t.is_published = 1 ORDER BY s.id, t.id')
        tests = [t for t in tests if t['qcount']]
        subjects = db.all('SELECT id, name, icon FROM subjects ORDER BY id')
        used = {t['subject_id'] for t in tests}
        subjects = [s for s in subjects if s['id'] in used]

        # tugallanmagan urinishlar (vaqti o'tganlari avtomatik yakunlanadi)
        pending = []
        for a in db.all("SELECT a.*, t.title FROM attempts a JOIN tests t ON t.id = a.test_id "
                        "WHERE a.user_id = ? AND a.status = 'in_progress' ORDER BY a.id DESC", (user['id'],)):
            fresh = ensure_fresh(db, a)
            if fresh['status'] == 'in_progress':
                a['left'] = remaining_sec(a)
                pending.append(a)
        stats = user_stats(db, user['id'])
    return render_template('dashboard.html', tests=tests, subjects=subjects, pending=pending,
                           stats=stats, best=stats['best_by_test'])


@app.route('/test/<int:tid>')
@login_required
def test_intro(tid):
    user = current_user()
    with DB() as db:
        t = db.one('SELECT t.*, s.name AS subject_name, s.icon AS subject_icon FROM tests t '
                   'JOIN subjects s ON s.id = t.subject_id WHERE t.id = ?', (tid,))
        if not t or (not t['is_published'] and user['role'] != 'admin'):
            abort(404)
        qcount = db.one('SELECT COUNT(*) AS n FROM questions WHERE test_id = ?', (tid,))['n']
        history = db.all("SELECT id, percent, score, total, passed, duration_sec, finished_at FROM attempts "
                         "WHERE user_id = ? AND test_id = ? AND status = 'finished' ORDER BY id DESC LIMIT 10",
                         (user['id'], tid))
        cur = db.one("SELECT * FROM attempts WHERE user_id = ? AND test_id = ? AND status = 'in_progress' "
                     "ORDER BY id DESC", (user['id'], tid))
        if cur:
            cur = ensure_fresh(db, cur)
            if cur['status'] != 'in_progress':
                cur = None
                history = db.all("SELECT id, percent, score, total, passed, duration_sec, finished_at FROM attempts "
                                 "WHERE user_id = ? AND test_id = ? AND status = 'finished' ORDER BY id DESC LIMIT 10",
                                 (user['id'], tid))
        stats = user_stats(db, user['id'])
    best = max((h['percent'] for h in history), default=None)
    return render_template('test_intro.html', t=t, qcount=qcount, history=history, cur=cur, best=best, stats=stats)


@app.route('/test/<int:tid>/start', methods=['POST'])
@login_required
def start_test(tid):
    user = current_user()
    with DB() as db:
        t = db.one('SELECT * FROM tests WHERE id = ?', (tid,))
        if not t or (not t['is_published'] and user['role'] != 'admin'):
            abort(404)
        cur = db.one("SELECT * FROM attempts WHERE user_id = ? AND test_id = ? AND status = 'in_progress' "
                     "ORDER BY id DESC", (user['id'], tid))
        if cur:
            cur = ensure_fresh(db, cur)
            if cur['status'] == 'in_progress':
                return redirect(url_for('attempt_page', aid=cur['id']))
        qs = db.all('SELECT id, options FROM questions WHERE test_id = ? ORDER BY position, id', (tid,))
        if not qs:
            flash('Bu testda hali savollar yo‘q.', 'error')
            return redirect(url_for('test_intro', tid=tid))
        random.shuffle(qs)
        order = []
        for q in qs:
            n = len(json.loads(q['options']))
            order.append({'id': q['id'], 'opts': random.sample(range(n), n)})
        aid = db.insert('INSERT INTO attempts (user_id, test_id, status, started_at, limit_sec, q_order, answers) '
                        'VALUES (?, ?, ?, ?, ?, ?, ?)',
                        (user['id'], tid, 'in_progress', iso(utcnow()), (t['duration_min'] or 0) * 60,
                         json.dumps(order), '{}'))
    return redirect(url_for('attempt_page', aid=aid))


@app.route('/attempt/<int:aid>')
@login_required
def attempt_page(aid):
    user = current_user()
    with DB() as db:
        a = db.one('SELECT * FROM attempts WHERE id = ?', (aid,))
        if not a or a['user_id'] != user['id']:
            abort(404)
        a = ensure_fresh(db, a)
        if a['status'] == 'finished':
            return redirect(url_for('result', aid=aid))
        t = db.one('SELECT id, title, pass_percent FROM tests WHERE id = ?', (a['test_id'],))
        order = json.loads(a['q_order'])
        ids = [o['id'] for o in order]
        marks = ','.join('?' * len(ids))
        qs = {q['id']: q for q in db.all(f'SELECT id, text, options FROM questions WHERE id IN ({marks})', ids)}
    data = []
    for o in order:
        q = qs.get(o['id'])
        if not q:
            continue
        opts = json.loads(q['options'])
        data.append({'id': q['id'], 'text': q['text'],
                     'options': [{'i': i, 't': opts[i]} for i in o['opts'] if i < len(opts)]})
    return render_template('attempt.html', a=a, t=t, data=data,
                           answers=json.loads(a['answers'] or '{}'), left=remaining_sec(a))


@app.route('/api/attempt/<int:aid>/save', methods=['POST'])
@login_required
def api_save(aid):
    user = current_user()
    body = request.get_json(silent=True) or {}
    with DB() as db:
        a = db.one('SELECT * FROM attempts WHERE id = ?', (aid,))
        if not a or a['user_id'] != user['id']:
            return jsonify(error='not found'), 404
        a = ensure_fresh(db, a)
        if a['status'] == 'finished':
            return jsonify(finished=True, redirect=url_for('result', aid=aid))
        saved = json.loads(a['answers'] or '{}')
        saved.update(clean_answers(body.get('answers'), json.loads(a['q_order'])))
        db.run('UPDATE attempts SET answers = ? WHERE id = ?', (json.dumps(saved), aid))
        return jsonify(ok=True, saved=len(saved), left=remaining_sec(a))


@app.route('/api/attempt/<int:aid>/submit', methods=['POST'])
@login_required
def api_submit(aid):
    user = current_user()
    body = request.get_json(silent=True) or {}
    with DB() as db:
        a = db.one('SELECT * FROM attempts WHERE id = ?', (aid,))
        if not a or a['user_id'] != user['id']:
            return jsonify(error='not found'), 404
        if a['status'] == 'in_progress':
            saved = json.loads(a['answers'] or '{}')
            r = remaining_sec(a)
            if r is None or r >= -GRACE_SEC:        # kechikmagan bo'lsa, oxirgi javoblarni ham qo'shamiz
                saved.update(clean_answers(body.get('answers'), json.loads(a['q_order'])))
            grade_and_finish(db, a, saved)
    return jsonify(redirect=url_for('result', aid=aid))


@app.route('/result/<int:aid>')
@login_required
def result(aid):
    user = current_user()
    with DB() as db:
        a = db.one('SELECT * FROM attempts WHERE id = ?', (aid,))
        if not a or (a['user_id'] != user['id'] and user['role'] != 'admin'):
            abort(404)
        if a['status'] != 'finished':
            a = ensure_fresh(db, a)
            if a['status'] != 'finished':
                return redirect(url_for('attempt_page', aid=aid))
        t = db.one('SELECT t.id, t.title, t.pass_percent, s.name AS subject_name FROM tests t '
                   'JOIN subjects s ON s.id = t.subject_id WHERE t.id = ?', (a['test_id'],))
        owner = db.one('SELECT username FROM users WHERE id = ?', (a['user_id'],))
        order = json.loads(a['q_order'])
        ids = [o['id'] for o in order]
        marks = ','.join('?' * len(ids)) if ids else "''"
        qs = {q['id']: q for q in db.all(
            f'SELECT id, text, options, correct, explanation FROM questions WHERE id IN ({marks})', ids)} if ids else {}
        best = db.one("SELECT MAX(percent) AS b FROM attempts WHERE user_id = ? AND test_id = ? AND status = 'finished'",
                      (a['user_id'], a['test_id']))['b']
    answers = json.loads(a['answers'] or '{}')
    review = []
    for n, o in enumerate(order, 1):
        q = qs.get(o['id'])
        if not q:
            continue
        opts = json.loads(q['options'])
        chosen = answers.get(str(q['id']))
        review.append({
            'n': n, 'text': q['text'], 'explanation': q['explanation'],
            'status': 'skip' if chosen is None else ('ok' if chosen == q['correct'] else 'bad'),
            'options': [{'t': x, 'correct': i == q['correct'], 'chosen': i == chosen} for i, x in enumerate(opts)],
        })
    wrong = sum(1 for r in review if r['status'] == 'bad')
    skipped = sum(1 for r in review if r['status'] == 'skip')
    return render_template('result.html', a=a, t=t, owner=owner, review=review, wrong=wrong,
                           skipped=skipped, best=best, own=a['user_id'] == user['id'])


@app.route('/history')
@login_required
def history():
    user = current_user()
    with DB() as db:
        rows = db.all("SELECT a.id, a.percent, a.score, a.total, a.passed, a.duration_sec, a.finished_at, "
                      "t.id AS test_id, t.title FROM attempts a JOIN tests t ON t.id = a.test_id "
                      "WHERE a.user_id = ? AND a.status = 'finished' ORDER BY a.id DESC LIMIT 200", (user['id'],))
        stats = user_stats(db, user['id'])
    return render_template('history.html', rows=rows, stats=stats)


@app.route('/leaderboard')
@login_required
def leaderboard():
    user = current_user()
    with DB() as db:
        users = {u['id']: u['username'] for u in db.all('SELECT id, username FROM users')}
        rows = db.all("SELECT user_id, test_id, MAX(percent) AS best FROM attempts "
                      "WHERE status = 'finished' GROUP BY user_id, test_id")
    agg = {}
    for r in rows:
        x = agg.setdefault(r['user_id'], {'points': 0, 'tests': 0})
        x['points'] += r['best']
        x['tests'] += 1
    board = [{'id': uid, 'username': users.get(uid, '—'), 'points': x['points'], 'tests': x['tests'],
              'avg': int(x['points'] / x['tests'] + 0.5)} for uid, x in agg.items()]
    board.sort(key=lambda r: (-r['points'], -r['avg'], r['id']))
    board = board[:50]
    mine = next((i for i, r in enumerate(board, 1) if r['id'] == user['id']), None)
    return render_template('leaderboard.html', board=board, mine=mine)


@app.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    user = current_user()
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        phone = (request.form.get('phone') or '').strip()
        digits = re.sub(r'\D', '', phone)
        if not 2 <= len(username) <= 30:
            flash('Ismingiz 2 tadan 30 tagacha belgidan iborat bo‘lsin.', 'error')
        elif phone and not 9 <= len(digits) <= 15:
            flash('Telefon raqamni to‘liq kiriting yoki bo‘sh qoldiring.', 'error')
        else:
            with DB() as db:
                db.run('UPDATE users SET username = ?, phone = ? WHERE id = ?', (username, phone, user['id']))
            flash('Ma’lumotlar saqlandi.', 'success')
        return redirect(url_for('profile'))
    with DB() as db:
        stats = user_stats(db, user['id'])
        recent = db.all("SELECT a.id, a.percent, a.passed, a.finished_at, t.title FROM attempts a "
                        "JOIN tests t ON t.id = a.test_id WHERE a.user_id = ? AND a.status = 'finished' "
                        "ORDER BY a.id DESC LIMIT 5", (user['id'],))
    return render_template('profile.html', stats=stats, recent=recent)


# ───────────────────────── Admin panel ─────────────────────────

@app.route('/admin')
@admin_required
def admin_home():
    with DB() as db:
        counts = {
            'users': db.one('SELECT COUNT(*) AS n FROM users')['n'],
            'tests': db.one('SELECT COUNT(*) AS n FROM tests')['n'],
            'questions': db.one('SELECT COUNT(*) AS n FROM questions')['n'],
            'attempts': db.one("SELECT COUNT(*) AS n FROM attempts WHERE status = 'finished'")['n'],
        }
        recent = db.all("SELECT a.id, a.percent, a.passed, a.finished_at, u.username, t.title FROM attempts a "
                        "JOIN users u ON u.id = a.user_id JOIN tests t ON t.id = a.test_id "
                        "WHERE a.status = 'finished' ORDER BY a.id DESC LIMIT 8")
    return render_template('admin/home.html', counts=counts, recent=recent)


@app.route('/admin/tests')
@admin_required
def admin_tests():
    with DB() as db:
        tests = db.all('SELECT t.id, t.title, t.duration_min, t.pass_percent, t.is_published, '
                       's.name AS subject_name, s.icon AS subject_icon, '
                       '(SELECT COUNT(*) FROM questions q WHERE q.test_id = t.id) AS qcount, '
                       "(SELECT COUNT(*) FROM attempts a WHERE a.test_id = t.id AND a.status = 'finished') AS acount "
                       'FROM tests t JOIN subjects s ON s.id = t.subject_id ORDER BY t.id DESC')
        subjects = db.all('SELECT s.id, s.name, s.icon, '
                          '(SELECT COUNT(*) FROM tests t WHERE t.subject_id = s.id) AS n FROM subjects s ORDER BY s.id')
    return render_template('admin/tests.html', tests=tests, subjects=subjects)


@app.route('/admin/subjects', methods=['POST'])
@admin_required
def admin_subject_add():
    name = (request.form.get('name') or '').strip()
    icon = (request.form.get('icon') or '').strip() or '📘'
    if not 2 <= len(name) <= 40:
        flash('Fan nomi 2 tadan 40 tagacha belgidan iborat bo‘lsin.', 'error')
    else:
        with DB() as db:
            db.run('INSERT INTO subjects (name, icon) VALUES (?, ?)', (name, icon[:4]))
        flash('Fan qo‘shildi.', 'success')
    return redirect(url_for('admin_tests'))


@app.route('/admin/subjects/<int:sid>/delete', methods=['POST'])
@admin_required
def admin_subject_delete(sid):
    with DB() as db:
        if db.one('SELECT id FROM tests WHERE subject_id = ?', (sid,)):
            flash('Ichida testlari bor fanni o‘chirib bo‘lmaydi. Avval testlarni o‘chiring yoki boshqa fanga o‘tkazing.', 'error')
        else:
            db.run('DELETE FROM subjects WHERE id = ?', (sid,))
            flash('Fan o‘chirildi.', 'success')
    return redirect(url_for('admin_tests'))


def read_test_form():
    return {
        'title': (request.form.get('title') or '').strip(),
        'description': (request.form.get('description') or '').strip(),
        'subject_id': to_int(request.form.get('subject_id'), 0, 0, 10**9),
        'duration_min': to_int(request.form.get('duration_min'), 10, 0, 300),
        'pass_percent': to_int(request.form.get('pass_percent'), 60, 1, 100),
        'is_published': 1 if request.form.get('is_published') else 0,
    }


@app.route('/admin/tests/new', methods=['GET', 'POST'])
@admin_required
def admin_test_new():
    with DB() as db:
        subjects = db.all('SELECT id, name, icon FROM subjects ORDER BY id')
        if request.method == 'POST':
            f = read_test_form()
            if not 3 <= len(f['title']) <= 120:
                flash('Test nomi 3 tadan 120 tagacha belgidan iborat bo‘lsin.', 'error')
            elif not any(s['id'] == f['subject_id'] for s in subjects):
                flash('Fanni tanlang. Fan yo‘q bo‘lsa, avval “Testlar” sahifasida fan qo‘shing.', 'error')
            else:
                tid = db.insert('INSERT INTO tests (subject_id, title, description, duration_min, pass_percent, '
                                'is_published, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
                                (f['subject_id'], f['title'], f['description'], f['duration_min'],
                                 f['pass_percent'], f['is_published'], iso(utcnow())))
                flash('Test yaratildi. Endi savollarni qo‘shing.', 'success')
                return redirect(url_for('admin_questions', tid=tid))
            return render_template('admin/test_form.html', t=f, subjects=subjects, is_new=True)
    return render_template('admin/test_form.html', t={'duration_min': 10, 'pass_percent': 60, 'is_published': 1},
                           subjects=subjects, is_new=True)


@app.route('/admin/tests/<int:tid>/edit', methods=['GET', 'POST'])
@admin_required
def admin_test_edit(tid):
    with DB() as db:
        t = db.one('SELECT * FROM tests WHERE id = ?', (tid,))
        if not t:
            abort(404)
        subjects = db.all('SELECT id, name, icon FROM subjects ORDER BY id')
        if request.method == 'POST':
            f = read_test_form()
            if not 3 <= len(f['title']) <= 120:
                flash('Test nomi 3 tadan 120 tagacha belgidan iborat bo‘lsin.', 'error')
                f['id'] = tid
                return render_template('admin/test_form.html', t=f, subjects=subjects, is_new=False)
            db.run('UPDATE tests SET subject_id = ?, title = ?, description = ?, duration_min = ?, '
                   'pass_percent = ?, is_published = ? WHERE id = ?',
                   (f['subject_id'], f['title'], f['description'], f['duration_min'],
                    f['pass_percent'], f['is_published'], tid))
            flash('Test saqlandi.', 'success')
            return redirect(url_for('admin_tests'))
    return render_template('admin/test_form.html', t=t, subjects=subjects, is_new=False)


@app.route('/admin/tests/<int:tid>/delete', methods=['POST'])
@admin_required
def admin_test_delete(tid):
    with DB() as db:
        db.run('DELETE FROM attempts WHERE test_id = ?', (tid,))
        db.run('DELETE FROM questions WHERE test_id = ?', (tid,))
        db.run('DELETE FROM tests WHERE id = ?', (tid,))
    flash('Test va uning natijalari o‘chirildi.', 'success')
    return redirect(url_for('admin_tests'))


@app.route('/admin/tests/<int:tid>/questions')
@admin_required
def admin_questions(tid):
    with DB() as db:
        t = db.one('SELECT id, title FROM tests WHERE id = ?', (tid,))
        if not t:
            abort(404)
        qs = db.all('SELECT id, text, options, correct FROM questions WHERE test_id = ? ORDER BY position, id', (tid,))
    for q in qs:
        q['options'] = json.loads(q['options'])
    return render_template('admin/questions.html', t=t, qs=qs)


def read_question_form():
    text = (request.form.get('text') or '').strip()
    explanation = (request.form.get('explanation') or '').strip()
    raw = [(request.form.get(f'opt{i}') or '').strip() for i in range(6)]
    correct_raw = to_int(request.form.get('correct'), -1, -1, 5)
    options, correct = [], -1
    for i, text_opt in enumerate(raw):
        if text_opt:
            if i == correct_raw:
                correct = len(options)
            options.append(text_opt)
    error = None
    if len(text) < 3:
        error = 'Savol matnini yozing.'
    elif len(options) < 2:
        error = 'Kamida 2 ta javob varianti kiriting.'
    elif len(set(options)) != len(options):
        error = 'Javob variantlari bir-biridan farq qilsin.'
    elif correct < 0:
        error = 'To‘g‘ri javobni belgilang (u bo‘sh bo‘lmasligi kerak).'
    return {'text': text, 'explanation': explanation, 'options': options, 'correct': correct}, error, raw, correct_raw


@app.route('/admin/tests/<int:tid>/questions/new', methods=['GET', 'POST'])
@admin_required
def admin_question_new(tid):
    with DB() as db:
        t = db.one('SELECT id, title FROM tests WHERE id = ?', (tid,))
        if not t:
            abort(404)
        if request.method == 'POST':
            f, error, raw, correct_raw = read_question_form()
            if error:
                flash(error, 'error')
                q = {'text': f['text'], 'explanation': f['explanation'], 'raw': raw, 'correct_raw': correct_raw}
                return render_template('admin/question_form.html', t=t, q=q, is_new=True)
            pos = db.one('SELECT COALESCE(MAX(position), 0) AS p FROM questions WHERE test_id = ?', (tid,))['p'] + 1
            db.run('INSERT INTO questions (test_id, text, options, correct, explanation, position) '
                   'VALUES (?, ?, ?, ?, ?, ?)',
                   (tid, f['text'], json.dumps(f['options'], ensure_ascii=False), f['correct'], f['explanation'], pos))
            flash('Savol qo‘shildi.', 'success')
            if request.form.get('again'):
                return redirect(url_for('admin_question_new', tid=tid))
            return redirect(url_for('admin_questions', tid=tid))
    q = {'text': '', 'explanation': '', 'raw': ['', '', '', '', '', ''], 'correct_raw': 0}
    return render_template('admin/question_form.html', t=t, q=q, is_new=True)


@app.route('/admin/questions/<int:qid>/edit', methods=['GET', 'POST'])
@admin_required
def admin_question_edit(qid):
    with DB() as db:
        row = db.one('SELECT * FROM questions WHERE id = ?', (qid,))
        if not row:
            abort(404)
        t = db.one('SELECT id, title FROM tests WHERE id = ?', (row['test_id'],))
        if request.method == 'POST':
            f, error, raw, correct_raw = read_question_form()
            if error:
                flash(error, 'error')
                q = {'id': qid, 'text': f['text'], 'explanation': f['explanation'], 'raw': raw, 'correct_raw': correct_raw}
                return render_template('admin/question_form.html', t=t, q=q, is_new=False)
            db.run('UPDATE questions SET text = ?, options = ?, correct = ?, explanation = ? WHERE id = ?',
                   (f['text'], json.dumps(f['options'], ensure_ascii=False), f['correct'], f['explanation'], qid))
            flash('Savol saqlandi.', 'success')
            return redirect(url_for('admin_questions', tid=t['id']))
    opts = json.loads(row['options'])
    q = {'id': qid, 'text': row['text'], 'explanation': row['explanation'],
         'raw': opts + [''] * (6 - len(opts)), 'correct_raw': row['correct']}
    return render_template('admin/question_form.html', t=t, q=q, is_new=False)


@app.route('/admin/questions/<int:qid>/delete', methods=['POST'])
@admin_required
def admin_question_delete(qid):
    with DB() as db:
        row = db.one('SELECT test_id FROM questions WHERE id = ?', (qid,))
        if not row:
            abort(404)
        db.run('DELETE FROM questions WHERE id = ?', (qid,))
    flash('Savol o‘chirildi.', 'success')
    return redirect(url_for('admin_questions', tid=row['test_id']))


def parse_import(text):
    """Savollarni matndan o'qiydi. Qaytaradi: (savollar ro'yxati, xatolar ro'yxati)."""
    blocks = [b.strip() for b in re.split(r'\n\s*\n', text.replace('\r', '')) if b.strip()]
    result, errors = [], []
    opt_re = re.compile(r'^\s*([A-Fa-f])\s*[\)\.\:]\s*(.+)$')
    for n, block in enumerate(blocks, 1):
        q_lines, opts, answer, expl = [], {}, None, ''
        for line in block.split('\n'):
            line = line.strip()
            low = line.lower()
            m = opt_re.match(line)
            if low.startswith(('javob:', 'answer:', 'to‘g‘ri javob:', "to'g'ri javob:")):
                answer = line.split(':', 1)[1].strip()[:1].upper()
            elif low.startswith(('izoh:', 'explanation:')):
                expl = line.split(':', 1)[1].strip()
            elif m:
                opts[m.group(1).upper()] = m.group(2).strip()
            elif not opts:
                q_lines.append(line)
        q_text = re.sub(r'^\s*\d+\s*[\.\)]\s*', '', ' '.join(q_lines)).strip()
        letters = sorted(opts)
        if len(q_text) < 3:
            errors.append(f'{n}-blok: savol matni topilmadi.')
        elif len(letters) < 2:
            errors.append(f'{n}-blok: kamida 2 ta variant (A), B)) kerak.')
        elif answer not in opts:
            errors.append(f'{n}-blok: "Javob: A" ko‘rinishidagi to‘g‘ri javob yo‘q yoki variantlarda mavjud emas.')
        else:
            options = [opts[l] for l in letters]
            if len(set(options)) != len(options):
                errors.append(f'{n}-blok: variantlar takrorlanyapti.')
            else:
                result.append({'text': q_text, 'options': options, 'correct': letters.index(answer), 'explanation': expl})
    return result, errors


@app.route('/admin/tests/<int:tid>/import', methods=['GET', 'POST'])
@admin_required
def admin_import(tid):
    with DB() as db:
        t = db.one('SELECT id, title FROM tests WHERE id = ?', (tid,))
        if not t:
            abort(404)
        if request.method == 'POST':
            raw = request.form.get('bulk') or ''
            items, errors = parse_import(raw)
            if errors:
                for e in errors[:8]:
                    flash(e, 'error')
                if len(errors) > 8:
                    flash(f'Yana {len(errors) - 8} ta xato bor.', 'error')
                flash('Xatolarni to‘g‘rilab, qayta yuboring. Hech narsa saqlanmadi.', 'error')
                return render_template('admin/import.html', t=t, bulk=raw)
            if not items:
                flash('Savollar topilmadi. Namunaga qarang.', 'error')
                return render_template('admin/import.html', t=t, bulk=raw)
            pos = db.one('SELECT COALESCE(MAX(position), 0) AS p FROM questions WHERE test_id = ?', (tid,))['p']
            for i, it in enumerate(items, 1):
                db.run('INSERT INTO questions (test_id, text, options, correct, explanation, position) '
                       'VALUES (?, ?, ?, ?, ?, ?)',
                       (tid, it['text'], json.dumps(it['options'], ensure_ascii=False), it['correct'],
                        it['explanation'], pos + i))
            flash(f'{len(items)} ta savol qo‘shildi.', 'success')
            return redirect(url_for('admin_questions', tid=tid))
    return render_template('admin/import.html', t=t, bulk='')


@app.route('/admin/users')
@admin_required
def admin_users():
    with DB() as db:
        users = db.all("SELECT u.id, u.username, u.email, u.role, u.created_at, "
                       "(SELECT COUNT(*) FROM attempts a WHERE a.user_id = u.id AND a.status = 'finished') AS n "
                       "FROM users u ORDER BY u.id DESC")
    return render_template('admin/users.html', users=users)


@app.route('/admin/users/<int:uid>/role', methods=['POST'])
@admin_required
def admin_user_role(uid):
    me = current_user()
    if uid == me['id']:
        flash('O‘zingizning huquqingizni o‘zgartirib bo‘lmaydi.', 'error')
    else:
        role = 'admin' if request.form.get('role') == 'admin' else 'student'
        with DB() as db:
            db.run('UPDATE users SET role = ? WHERE id = ?', (role, uid))
        flash('Foydalanuvchi huquqi yangilandi.', 'success')
    return redirect(url_for('admin_users'))


@app.route('/admin/results')
@admin_required
def admin_results():
    with DB() as db:
        rows = db.all("SELECT a.id, a.percent, a.score, a.total, a.passed, a.duration_sec, a.finished_at, "
                      "u.username, t.title FROM attempts a JOIN users u ON u.id = a.user_id "
                      "JOIN tests t ON t.id = a.test_id WHERE a.status = 'finished' "
                      "ORDER BY a.id DESC LIMIT 300")
    return render_template('admin/results.html', rows=rows)


# ───────────────────────── Xato sahifalari ─────────────────────────

@app.errorhandler(400)
def err400(e):
    return render_template('error.html', code=400, title='So‘rov bajarilmadi',
                           text='Sahifa muddati tugagan bo‘lishi mumkin. Sahifani yangilab, qayta urinib ko‘ring.'), 400


@app.errorhandler(403)
def err403(e):
    return render_template('error.html', code=403, title='Ruxsat yo‘q',
                           text='Bu sahifa faqat administratorlar uchun.'), 403


@app.errorhandler(404)
def err404(e):
    return render_template('error.html', code=404, title='Sahifa topilmadi',
                           text='Manzil noto‘g‘ri yoki sahifa o‘chirib yuborilgan.'), 404


@app.errorhandler(500)
def err500(e):
    return render_template('error.html', code=500, title='Serverda xatolik',
                           text='Nimadir noto‘g‘ri ketdi. Birozdan keyin qayta urinib ko‘ring.'), 500


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=os.environ.get('FLASK_DEBUG') == '1')