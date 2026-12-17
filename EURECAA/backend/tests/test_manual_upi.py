"""Manual UPI QR payment flow: student pays via QR, submits UTR, admin verifies."""
import os
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault('APP_ENV', 'development')
os.environ.setdefault('PAYMENT_PROVIDER', 'mock')
os.environ.setdefault('ALLOW_DEMO_CHECKOUT', 'true')
import app.main as main
from app.main import app, Base, get_db, User, hash_password

engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv('PAYMENT_PROVIDER', 'manual_upi')
    monkeypatch.setattr(main, 'ALLOW_DEMO_CHECKOUT', False)
    Base.metadata.create_all(bind=engine)
    def override_db():
        db = TestingSession()
        try: yield db
        finally: db.close()
    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def signup(client, email, role='student'):
    r = client.post('/api/signup', json={
        'name': 'Test User', 'email': email, 'password': 'StrongPass123!',
        'college': 'IITM College', 'course': 'CSE', 'year': '2', 'phone': '9876543210', 'role': role,
        'faculty_email': 'approver@iitm.ac.in' if role in ('teacher', 'both') else None,
        'interests': ['Python']})
    assert r.status_code == 201, r.text
    return r.json()


def auth(data): return {'Authorization': f"Bearer {data['token']}"}


def setup_world(client):
    teacher = signup(client, 'teacher@iitm.ac.in', 'teacher')
    client.post('/api/v1/teachers/apply', headers=auth(teacher), json={
        'institution': 'IITM College', 'designation': 'Mentor', 'qualifications': 'B.Tech',
        'skills': ['Python'], 'languages': ['English']})
    db = TestingSession()
    h, s = hash_password('AdminPass123!')
    db.add(User(name='Admin', email='admin@eurecaa.com', college='EURECAA', role='admin',
                password_hash=h, password_salt=s, verification_status='approved')); db.commit(); db.close()
    admin = client.post('/api/login', json={'email': 'admin@eurecaa.com', 'password': 'AdminPass123!'}).json()
    assert client.post('/api/admin/approve', headers=auth(admin),
                       json={'user_id': teacher['user']['id'], 'decision': 'approved'}).status_code == 200
    cls = client.post('/api/classes', headers=auth(teacher), json={
        'title': 'Python for Data Analysis', 'skill': 'Python', 'description': 'Learn practical Python analysis skills.',
        'price': 500, 'seats': 5, 'sessions': 1, 'when_text': 'Saturday 5 PM',
        'meet': 'https://meet.example.test/demo', 'language': 'English'}).json()
    return teacher, admin, cls['id']


def book(client, student, class_id):
    e = client.post('/api/enroll', headers=auth(student), json={'class_id': class_id}).json()
    o = client.post('/api/v1/payments/orders', headers=auth(student), json={'enrollment_id': e['enrollment_id']})
    assert o.status_code == 201, o.text
    return e['enrollment_id'], o.json()


def test_manual_upi_confirm_flow(client):
    teacher, admin, class_id = setup_world(client)
    student = signup(client, 'student@iitm.ac.in')
    enrollment_id, order = book(client, student, class_id)
    assert order['provider'] == 'manual_upi' and order['amount'] == 50000

    dash = client.get('/api/dashboard', headers=auth(student)).json()['joined'][0]
    assert dash['enrollment_status'] == 'pending' and dash['enrollment_id'] == enrollment_id
    assert 'meet' not in dash  # no meeting link before payment is verified

    pid = order['payment_id']
    assert client.post('/api/v1/payments/manual/submit', headers=auth(student), json={'payment_id': pid, 'utr': '12AB'}).status_code == 422
    ok = client.post('/api/v1/payments/manual/submit', headers=auth(student), json={'payment_id': pid, 'utr': '123456789012'})
    assert ok.status_code == 200 and ok.json()['status'] == 'submitted'
    assert 'meet' not in client.get('/api/dashboard', headers=auth(student)).json()['joined'][0]

    # students cannot verify their own payment or see the admin queue
    assert client.get('/api/v1/admin/payments/manual-pending', headers=auth(student)).status_code == 403
    assert client.post(f'/api/v1/admin/payments/{pid}/manual-decision?decision=confirm', headers=auth(student)).status_code == 403

    queue = client.get('/api/v1/admin/payments/manual-pending', headers=auth(admin)).json()['items']
    assert len(queue) == 1 and queue[0]['utr'] == '123456789012' and queue[0]['amount'] == '500.00'
    done = client.post(f'/api/v1/admin/payments/{pid}/manual-decision?decision=confirm', headers=auth(admin))
    assert done.status_code == 200 and done.json()['status'] == 'success'
    # confirming twice must not double-count the ledger
    assert client.post(f'/api/v1/admin/payments/{pid}/manual-decision?decision=confirm', headers=auth(admin)).status_code == 409

    after = client.get('/api/dashboard', headers=auth(student)).json()['joined'][0]
    assert after['enrollment_status'] == 'confirmed' and after['meet'].startswith('https://')
    payouts = client.get('/api/v1/admin/payouts', headers=auth(admin)).json()['items']
    assert len(payouts) == 1
    assert client.get('/api/v1/admin/payments/manual-pending', headers=auth(admin)).json()['items'] == []


def test_manual_upi_reject_and_duplicate_utr(client):
    _, admin, class_id = setup_world(client)
    s1 = signup(client, 'one@iitm.ac.in'); s2 = signup(client, 'two@iitm.ac.in')
    _, o1 = book(client, s1, class_id); _, o2 = book(client, s2, class_id)
    assert client.post('/api/v1/payments/manual/submit', headers=auth(s1), json={'payment_id': o1['payment_id'], 'utr': '111111111111'}).status_code == 200
    # the same UTR cannot be reused by another booking
    dup = client.post('/api/v1/payments/manual/submit', headers=auth(s2), json={'payment_id': o2['payment_id'], 'utr': '111111111111'})
    assert dup.status_code == 409
    # a student cannot submit against someone else's payment
    assert client.post('/api/v1/payments/manual/submit', headers=auth(s2), json={'payment_id': o1['payment_id'], 'utr': '222222222222'}).status_code == 404

    assert client.post(f"/api/v1/admin/payments/{o1['payment_id']}/manual-decision?decision=reject", headers=auth(admin)).status_code == 200
    d = client.get('/api/dashboard', headers=auth(s1)).json()['joined'][0]
    assert d['enrollment_status'] == 'pending' and d['payment_status'] == 'rejected'
    # after a rejection the student can resubmit a corrected UTR
    again = client.post('/api/v1/payments/manual/submit', headers=auth(s1), json={'payment_id': o1['payment_id'], 'utr': '333333333333'})
    assert again.status_code == 200 and again.json()['status'] == 'submitted'
