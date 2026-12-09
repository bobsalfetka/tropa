import math
import os
import re
import secrets
import sqlite3
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from seed import CATEGORIES, DESCRIPTIONS, GEAR

ROOT = Path(__file__).resolve().parent
STATES = ('Новая', 'Подтверждена', 'Отклонена')
TRIPS = {'weekend': 'Поход выходного дня', 'trek': 'Многодневный маршрут', 'camp': 'Кемпинг'}
SEASONS = ['Лето', 'Весна / осень', 'Зима']


def create_app(config=None):
    app = Flask(__name__, instance_path=str(ROOT / 'instance'))
    Path(app.instance_path).mkdir(exist_ok=True)
    app.config.from_mapping(DATABASE=Path(app.instance_path) / 'tropnik.sqlite',
                            SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                            PERMANENT_SESSION_LIFETIME=timedelta(hours=8), MAX_CONTENT_LENGTH=64_000)
    if config:
        app.config.update(config)
    if not app.secret_key:
        key = Path(app.instance_path) / 'session.key'
        try:
            with key.open('x', encoding='ascii') as handle:
                handle.write(secrets.token_hex(32))
        except FileExistsError:
            pass
        app.secret_key = key.read_text(encoding='ascii')

    def db():
        if 'db' not in g:
            g.db = sqlite3.connect(app.config['DATABASE'])
            g.db.row_factory = sqlite3.Row
            g.db.execute('PRAGMA foreign_keys=ON')
        return g.db

    def query(sql, *args):
        return db().execute(sql, args)

    @app.teardown_appcontext
    def close_db(_error):
        if 'db' in g:
            g.db.close()

    @app.cli.command('init-db')
    def init_db_command():
        init_db()
        print('Демонстрационная база готова.')

    def init_db():
        db().executescript((ROOT / 'schema.sql').read_text(encoding='utf-8'))
        with db():
            for column, (category, group) in enumerate(zip(CATEGORIES, GEAR), 1):
                query('INSERT OR IGNORE INTO categories VALUES (?,?)', column, category)
                for row, (name, price, grams, season, capacity, spec) in enumerate(group, 1):
                    query('INSERT OR IGNORE INTO products VALUES (?,?,?,?,?,?,?,?,?,?,?,0)',
                          (column - 1) * 4 + row, column, name, DESCRIPTIONS[column - 1],
                          price, grams, 0 if (column, row) == (5, 4) else 12, season, capacity,
                          spec, f'{column}-{row}.webp')
            for name, email, password, admin in [
                ('Мария', 'demo@tropnik.local', 'TropnikDemo2026', 0),
                ('Администратор', 'admin@tropnik.local', 'TropnikAdmin2026', 1),
            ]:
                if not query('SELECT id FROM users WHERE email=?', email).fetchone():
                    query('INSERT INTO users(name,email,password,admin) VALUES (?,?,?,?)',
                          name, email, generate_password_hash(password), admin)

    app.extensions['init_db'] = init_db

    @app.before_request
    def load_user():
        if request.endpoint == 'static':
            return
        g.user = query('SELECT id,name,email,admin FROM users WHERE id=?', session.get('user')).fetchone()
        if 'csrf' not in session:
            session['csrf'] = secrets.token_urlsafe(24)
        if request.method == 'POST' and not secrets.compare_digest(
            session['csrf'].encode(), request.form.get('csrf', '').encode()
        ):
            abort(400, 'Срок действия формы истёк. Обновите страницу и повторите действие.')

    @app.context_processor
    def context():
        return dict(csrf=session.get('csrf'), trips=TRIPS, seasons=SEASONS, states=STATES,
                    kit_count=sum(session.get('kit', {}).values()))

    @app.template_filter('rub')
    def rub(value):
        return f'{value:,}'.replace(',', ' ') + ' ₽'

    @app.template_filter('kg')
    def kg(value):
        return f'{value / 1000:g}'.replace('.', ',') + ' кг'

    def product_rows():
        return query('SELECT p.*, c.name AS category_name FROM products p JOIN categories c ON p.category=c.id WHERE archived=0').fetchall()

    def categories():
        return query('SELECT * FROM categories ORDER BY id').fetchall()

    def number(data, key, fallback, low=0, high=1_000_000):
        value = data.get(key, type=int)
        return value if value is not None and low <= value <= high else fallback

    def local_return(value):
        return value if value in ('/kit', '/account') else '/account'

    def login_redirect():
        return redirect(url_for('auth', mode='login', next=request.path))

    def admin_only():
        if not g.user or not g.user['admin']:
            abort(403)

    @app.get('/')
    def home():
        by_id = {p['id']: p for p in product_rows()}
        return render_template('home.html', title='Снаряжение для вашего маршрута',
                               products=[by_id[i] for i in (1, 5, 9, 17) if i in by_id])

    @app.get('/catalog')
    def catalog():
        q = request.args.get('q', '').strip()[:100]
        category = number(request.args, 'category', 0, 1, 5)
        max_price = number(request.args, 'price', None)
        available = request.args.get('available') == '1'
        sort = request.args.get('sort', '')
        products = [p for p in product_rows() if q.casefold() in p['name'].casefold()
                    and (not category or p['category'] == category)
                    and (max_price is None or p['price'] <= max_price) and (not available or p['stock'])]
        if sort in ('price', 'grams'):
            products.sort(key=lambda product: product[sort])
        return render_template('catalog.html', title='Каталог снаряжения', products=products,
                               categories=categories(), q=q, category=category, max_price=max_price,
                               available=available, sort=sort)

    @app.get('/gear/<int:item_id>')
    def gear(item_id):
        product = next((p for p in product_rows() if p['id'] == item_id), None)
        if not product:
            abort(404)
        return render_template('gear.html', title=product['name'], product=product)

    def recommend():
        trip = request.form.get('trip')
        days = number(request.form, 'days', None, 1, 30)
        season = number(request.form, 'season', None, 0, 2)
        group = number(request.form, 'group', None, 1, 8)
        budget = number(request.form, 'budget', None, 1, 500_000)
        if trip not in TRIPS or None in (days, season, group, budget):
            return [], [], 'Проверьте тип поездки, длительность, сезон, число участников и бюджет.'
        products = product_rows()
        backpack_size = 48 if trip == 'trek' or days >= 4 else 28
        rules = [
            (1, lambda p: p['capacity'] >= (3 if trip == 'camp' and group >= 3 else 2),
             lambda p: math.ceil(group / p['capacity']), 'Мест в палатках хватит на группу.', 'Палатка'),
            (2, lambda p: int(p['spec'].split()[0]) >= backpack_size if p['spec'].split()[0].isdigit() else False,
             lambda p: group, f'От {backpack_size} л на человека для выбранного маршрута.', 'Рюкзак'),
            (3, lambda p: p['name'].startswith('Спальник'), lambda p: group, 'По спальнику на каждого участника.', 'Спальник'),
            (3, lambda p: p['name'].startswith('Коврик'), lambda p: group, 'По коврику на каждого участника.', 'Коврик'),
            (4, lambda p: True, lambda p: 1, 'Общее снаряжение для приготовления еды на стоянке.', 'Походная кухня'),
            (5, lambda p: True, lambda p: group, 'Источник света на каждого участника.', 'Освещение'),
        ]
        lines, missing = [], []
        for category, matches, count, reason, label in rules:
            options = [p for p in products if p['category'] == category and p['season'] >= season
                       and matches(p) and p['stock'] >= count(p)]
            if not options:
                missing.append(f'{label} — подходящих позиций в наличии нет.')
                continue
            product = min(options, key=lambda p: (p['price'] * count(p), p['grams']))
            quantity = count(product)
            cost = product['price'] * quantity
            if cost > budget:
                missing.append(f'{label} — требуется ещё {cost - budget:,} ₽.'.replace(',', ' '))
                continue
            budget -= cost
            lines.append((product, quantity, reason))
        return lines, missing, ''

    @app.route('/planner', methods=['GET', 'POST'])
    def planner():
        values = request.form if request.method == 'POST' else request.args
        lines, missing, error = recommend() if request.method == 'POST' else ([], [], '')
        if request.form.get('action') == 'apply' and lines and not error:
            existing = session.get('kit', {})
            session['kit'] = {**existing, **{str(p['id']): qty for p, qty, _ in lines}}
            session.pop('quote', None)
            flash('Рекомендации добавлены в комплект.')
            return redirect(url_for('kit'))
        return render_template('planner.html', title='Подбор комплекта', lines=lines,
                               missing=missing, error=error, values=values)

    def kit_snapshot():
        products = {str(p['id']): p for p in product_rows()}
        selected = session.get('kit', {})
        lines = [(products[key], quantity) for key, quantity in selected.items() if key in products]
        removed = len(lines) != len(selected)
        blocked = removed or any(qty > p['stock'] for p, qty in lines)
        snapshot = [[p['id'], qty, p['price'], p['stock']] for p, qty in lines]
        return lines, blocked, removed, snapshot

    @app.route('/kit', methods=['GET', 'POST'])
    def kit():
        selected = session.get('kit', {})
        warning = ''
        if request.method == 'POST':
            action = request.form.get('action')
            if action != 'submit':
                item_id = request.form.get('id', '')
                product = next((p for p in product_rows() if str(p['id']) == item_id), None)
                if action == 'remove':
                    selected.pop(item_id, None)
                elif action == 'clear_archived':
                    active = {str(p['id']) for p in product_rows()}
                    selected = {key: qty for key, qty in selected.items() if key in active}
                elif action in ('add', 'update') and product:
                    quantity = number(request.form, 'qty', 0, 1, 99)
                    if action == 'add':
                        quantity += selected.get(item_id, 0)
                    if not 0 < quantity <= min(99, product['stock']):
                        flash('Выбранного количества нет в наличии.')
                    else:
                        selected[item_id] = quantity
                session['kit'] = selected
                session.pop('quote', None)
                return redirect(url_for('kit'))
            if not g.user:
                return login_redirect()
            token = request.form.get('token', '')
            previous = query('SELECT id FROM requests WHERE token=? AND user=?', token, g.user['id']).fetchone()
            if previous:
                return redirect(url_for('order', order_id=previous['id']))
            with db():
                db().execute('BEGIN IMMEDIATE')
                lines, blocked, removed, snapshot = kit_snapshot()
                quote = session.get('quote', {})
                if lines and not blocked and quote.get('token') == token and quote.get('lines') == snapshot:
                    order_id = query('INSERT INTO requests(user,token) VALUES (?,?)', g.user['id'], token).lastrowid
                    db().executemany('INSERT INTO request_items VALUES (?,?,?,?,?,?)',
                                     [(order_id, p['id'], p['name'], qty, p['price'], p['grams']) for p, qty in lines])
                else:
                    order_id = None
            if order_id is not None:
                session.pop('kit', None)
                session.pop('quote', None)
                flash('Учебная заявка оформлена. Оплата не взимается.')
                return redirect(url_for('order', order_id=order_id))
            warning = 'Цена, наличие или состав изменились. Проверьте комплект и подтвердите заявку повторно.'
        lines, blocked, removed, snapshot = kit_snapshot()
        token = secrets.token_urlsafe(24)
        session['quote'] = dict(token=token, lines=snapshot)
        return render_template('kit.html', title='Мой комплект', lines=lines, blocked=blocked,
                               removed=removed, token=token, warning=warning,
                               total=sum(p['price'] * qty for p, qty in lines),
                               weight=sum(p['grams'] * qty for p, qty in lines))

    def email_ok(email):
        return bool(re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email)) and len(email) <= 120

    @app.route('/auth/<any(login,register):mode>', methods=['GET', 'POST'])
    def auth(mode):
        error = ''
        destination = local_return(request.args.get('next'))
        title = 'Вход' if mode == 'login' else 'Регистрация'
        if request.method == 'POST':
            email = request.form.get('email', '').strip().lower()
            password = request.form.get('password', '')
            name = request.form.get('name', '').strip()
            user = query('SELECT * FROM users WHERE email=?', email).fetchone()
            user_id = None
            if mode == 'login':
                if user and len(password) <= 128 and check_password_hash(user['password'], password):
                    user_id = user['id']
                else:
                    error = 'Проверьте адрес почты и пароль.'
            elif not email_ok(email) or not 2 <= len(name) <= 80 or not 8 <= len(password) <= 128:
                error = 'Укажите имя, действительный адрес почты и пароль длиной от 8 до 128 символов.'
            else:
                try:
                    with db():
                        user_id = query('INSERT INTO users(name,email,password) VALUES (?,?,?)',
                                        name, email, generate_password_hash(password)).lastrowid
                except sqlite3.IntegrityError:
                    error = 'На этот адрес уже зарегистрирован аккаунт.'
            if user_id:
                selected = session.get('kit', {})
                session.clear()
                session.update(user=user_id, kit=selected, csrf=secrets.token_urlsafe(24))
                session.permanent = True
                return redirect(destination)
        return render_template('auth.html', title=title, mode=mode, error=error, destination=destination)

    @app.post('/logout')
    def logout():
        selected = session.get('kit', {})
        session.clear()
        session['kit'] = selected
        return redirect(url_for('home'))

    @app.route('/account', methods=['GET', 'POST'])
    def account():
        if not g.user:
            return login_redirect()
        if request.method == 'POST':
            name = request.form.get('name', '').strip()
            if 2 <= len(name) <= 80:
                with db():
                    query('UPDATE users SET name=? WHERE id=?', name, g.user['id'])
                flash('Имя сохранено.')
            else:
                flash('Имя должно содержать от 2 до 80 символов.')
            return redirect(url_for('account'))
        return render_template('account.html', title='Личный кабинет',
                               orders=query('SELECT * FROM requests WHERE user=? ORDER BY id DESC', g.user['id']))

    @app.get('/account/requests/<int:order_id>')
    def order(order_id):
        if not g.user:
            return login_redirect()
        item = query('SELECT * FROM requests WHERE id=?', order_id).fetchone()
        if not item or (item['user'] != g.user['id'] and not g.user['admin']):
            abort(404)
        lines = query('SELECT * FROM request_items WHERE request=?', order_id).fetchall()
        return render_template('order.html', title=f'Заявка №{order_id}', item=item, lines=lines,
                               total=sum(line['price'] * line['qty'] for line in lines),
                               weight=sum(line['grams'] * line['qty'] for line in lines))

    @app.get('/admin')
    def admin():
        admin_only()
        return render_template('admin.html', title='Администрирование',
                               products=query('SELECT * FROM products ORDER BY archived,id'),
                               orders=query('SELECT r.*, u.name FROM requests r JOIN users u ON r.user=u.id ORDER BY r.id DESC'),
                               messages=query('SELECT * FROM messages ORDER BY id DESC'))

    @app.post('/admin/request/<int:order_id>')
    def status(order_id):
        admin_only()
        state = request.form.get('status')
        if state not in STATES:
            abort(400)
        with db():
            if not query('UPDATE requests SET status=? WHERE id=?', state, order_id).rowcount:
                abort(404)
        flash('Статус обновлён.')
        return redirect(url_for('admin', _anchor='orders'))

    @app.route('/admin/product/<int:item_id>', methods=['GET', 'POST'])
    def edit(item_id):
        admin_only()
        product = query('SELECT * FROM products WHERE id=?', item_id).fetchone() if item_id else None
        if item_id and not product:
            abort(404)
        error = ''
        fields = request.form if request.method == 'POST' else dict(product or {})
        if request.method == 'POST':
            category = number(fields, 'category', None, 1, 5)
            name, description, spec = [fields.get(key, '').strip() for key in ('name', 'description', 'spec')]
            metrics = [number(fields, key, None, lower, upper) for key, lower, upper in [
                ('price', 1, 1_000_000), ('grams', 1, 100_000), ('stock', 0, 999),
                ('season', 0, 2), ('capacity', 1, 12)]]
            if category and None not in metrics and 2 <= len(name) <= 100 and 1 <= len(description) <= 1500 and 1 <= len(spec) <= 180:
                photo = fields.get('photo', '')
                if not re.fullmatch(r'[1-5]-[1-4]\.webp', photo):
                    photo = f'{category}-1.webp'
                archived = int(fields.get('archived') == '1')
                args = (category, name, description, *metrics, spec, photo, archived)
                with db():
                    if item_id:
                        query('UPDATE products SET category=?,name=?,description=?,price=?,grams=?,stock=?,season=?,capacity=?,spec=?,photo=?,archived=? WHERE id=?', *args, item_id)
                    else:
                        query('INSERT INTO products(category,name,description,price,grams,stock,season,capacity,spec,photo,archived) VALUES (?,?,?,?,?,?,?,?,?,?,?)', *args)
                flash('Товар сохранён.')
                return redirect(url_for('admin'))
            error = 'Проверьте заполнение полей и диапазоны значений.'
        return render_template('edit.html', title='Редактирование товара' if item_id else 'Новый товар',
                               fields=fields, categories=categories(), error=error)

    @app.get('/advice')
    def advice():
        return render_template('advice.html', title='Советы по снаряжению')

    @app.route('/contact', methods=['GET', 'POST'])
    def contact():
        error = ''
        if request.method == 'POST':
            email = request.form.get('email', '').strip()
            body = request.form.get('body', '').strip()
            if email_ok(email) and 10 <= len(body) <= 2000:
                with db():
                    query('INSERT INTO messages(email,body) VALUES (?,?)', email, body)
                flash('Сообщение сохранено.')
                return redirect(url_for('contact'))
            error = 'Укажите адрес почты и сообщение длиной от 10 до 2000 символов.'
        return render_template('contact.html', title='Обратная связь', error=error)

    @app.get('/sitemap.xml')
    def sitemap():
        origin = os.environ.get('TROPNIK_ORIGIN', 'http://127.0.0.1:5000')
        parsed = urlsplit(origin)
        if parsed.scheme not in ('http', 'https') or not parsed.netloc:
            origin = 'http://127.0.0.1:5000'
        pages = [url_for(endpoint) for endpoint in ('home', 'catalog', 'planner', 'advice', 'contact')]
        pages.extend(url_for('gear', item_id=p['id']) for p in product_rows())
        xml = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + ''.join(
            f'<url><loc>{escape(origin.rstrip("/") + page)}</loc></url>' for page in pages
        ) + '</urlset>'
        return app.response_class(xml, mimetype='application/xml')

    @app.get('/robots.txt')
    def robots():
        return app.response_class('User-agent: *\nDisallow: /account\nDisallow: /admin\nDisallow: /auth\nDisallow: /kit\n', mimetype='text/plain')

    @app.after_request
    def private_pages(response):
        if request.path.startswith(('/account', '/admin', '/auth', '/kit')):
            response.headers['X-Robots-Tag'] = 'noindex'
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    def error_page(error):
        labels = {400: 'Проверьте данные', 403: 'Доступ закрыт', 404: 'Страница не найдена'}
        description = {400: error.description, 403: 'Этот раздел доступен администратору.',
                       404: 'Возможно, страница переехала или товар снят с витрины.'}
        return render_template('error.html', title=labels[error.code], code=error.code,
                               detail=description[error.code]), error.code

    return app


if __name__ == '__main__':
    app = create_app()
    with app.app_context():
        app.extensions['init_db']()
    app.run(host='127.0.0.1', port=int(os.environ.get('TROPNIK_PORT', '5000')))

