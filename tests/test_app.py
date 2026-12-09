from pathlib import Path
from contextlib import closing
import sqlite3
import tempfile
import unittest

from app import create_app


class TropnikTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = dict(TESTING=True, DATABASE=Path(self.temp.name) / 'test.sqlite', SECRET_KEY='test-session')
        self.app = create_app(self.config)
        with self.app.app_context():
            self.app.extensions['init_db']()
        self.client = self.app.test_client()

    def post(self, url, **data):
        with self.client.session_transaction() as session:
            data['csrf'] = session.get('csrf')
        return self.client.post(url, data=data)

    def signin(self, admin=False):
        self.client.get('/auth/login')
        return self.post('/auth/login', email='admin@tropnik.local' if admin else 'demo@tropnik.local',
                         password='TropnikAdmin2026' if admin else 'TropnikDemo2026')

    def test_request_persists_and_is_private(self):
        self.signin()
        self.assertEqual(self.post('/kit', action='add', id='1', qty='2').status_code, 302)
        self.client.get('/kit')
        with self.client.session_transaction() as session:
            token = session['quote']['token']
        result = self.post('/kit', action='submit', token=token)
        path = result.location
        self.assertEqual(path, '/account/requests/1')
        self.assertEqual(self.post('/kit', action='submit', token=token).location, path)
        self.assertIn('Лес 2', self.client.get(path).get_data(as_text=True))
        self.assertEqual(self.client.get('/admin').status_code, 403)
        self.post('/logout')
        self.client.get('/auth/register')
        self.post('/auth/register', name='Другой турист', email='other@example.test', password='Password1')
        self.assertEqual(self.client.get(path).status_code, 404)
        self.client = create_app(self.config).test_client()
        self.signin(admin=True)
        self.assertEqual(self.post('/admin/request/1', status='Подтверждена').status_code, 302)
        self.post('/logout')
        self.signin()
        self.assertIn('Подтверждена', self.client.get(path).get_data(as_text=True))

    def test_price_change_requires_confirmation(self):
        self.signin()
        self.post('/kit', action='add', id='1', qty='1')
        self.client.get('/kit')
        with self.client.session_transaction() as session:
            token = session['quote']['token']
        with closing(sqlite3.connect(self.config['DATABASE'])) as connection, connection:
            connection.execute('UPDATE products SET price=9000 WHERE id=1')
        response = self.post('/kit', action='submit', token=token)
        self.assertEqual(response.status_code, 200)
        self.assertIn('подтвердите заявку повторно', response.get_data(as_text=True))
        with self.client.session_transaction() as session:
            token = session['quote']['token']
        self.assertEqual(self.post('/kit', action='submit', token=token).location, '/account/requests/1')

    def test_stock_change_blocks_submission(self):
        self.signin()
        self.post('/kit', action='add', id='1', qty='2')
        self.client.get('/kit')
        with self.client.session_transaction() as session:
            token = session['quote']['token']
        with closing(sqlite3.connect(self.config['DATABASE'])) as connection, connection:
            connection.execute('UPDATE products SET stock=0 WHERE id=1')
        response = self.post('/kit', action='submit', token=token)
        self.assertIn('Доступно 0 шт.', response.get_data(as_text=True))
        with closing(sqlite3.connect(self.config['DATABASE'])) as connection:
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM requests').fetchone()[0], 0)

    def test_public_pages_and_validation(self):
        for path in ('/', '/catalog', '/gear/1', '/planner', '/kit', '/advice', '/contact', '/sitemap.xml', '/robots.txt'):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        self.assertEqual(self.client.get('/admin').status_code, 403)
        self.assertEqual(self.client.post('/contact', data={}).status_code, 400)
        self.assertIn('Ничего не найдено', self.client.get('/catalog?q=tttt').get_data(as_text=True))
        result = self.post('/planner', trip='weekend', days=2, season=0, group=2, budget=1)
        self.assertIn('Комплект неполный', result.get_data(as_text=True))
        self.assertEqual(self.post('/contact', email='test@example.test', body='Демонстрационное сообщение.').status_code, 302)


if __name__ == '__main__':
    unittest.main()

