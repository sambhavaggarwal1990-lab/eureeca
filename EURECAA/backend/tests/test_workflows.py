import os
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault('APP_ENV', 'development')
os.environ.setdefault('PAYMENT_PROVIDER', 'mock')
os.environ.setdefault('ALLOW_DEMO_CHECKOUT', 'true')
from app.main import app, Base, get_db, User, hash_password

engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

@pytest.fixture()
def client():
    Base.metadata.create_all(bind=engine)
    def override_db():
        db = TestingSession()
        try: yield db
        finally: db.close()
    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def signup(client, email='learner@iitm.ac.in', role='student'):
    response = client.post('/api/signup', json={
        'name': 'Test Learner', 'email': email, 'password': 'StrongPass123!',
        'college': 'IITM College', 'course': 'CSE', 'year': '2', 'phone': '9876543210', 'role': role,
        'faculty_email': 'approver@iitm.ac.in' if role in ('teacher','both') else None,
        'interests': ['Python']
    })
    assert response.status_code == 201, response.text
    return response.json()


def test_signup_otp_and_logout_revokes_token(client):
    created = signup(client)
    assert created['user']['verification_status'] == 'pending'
    otp = created['development_otp']
    verified = client.post('/api/v1/auth/verify-otp', json={'email':'learner@iitm.ac.in','code':otp})
    assert verified.status_code == 200, verified.text
    token = created['token']
    assert client.get('/api/dashboard', headers={'Authorization':f'Bearer {token}'}).status_code == 200
    assert client.post('/api/logout', headers={'Authorization':f'Bearer {token}'}).status_code == 200
    assert client.get('/api/dashboard', headers={'Authorization':f'Bearer {token}'}).status_code == 401


def test_teacher_approval_class_booking_and_mock_payment(client):
    teacher = signup(client, 'teacher@iitm.ac.in', 'teacher')
    t_headers = {'Authorization':f"Bearer {teacher['token']}"}
    # Teacher application can be submitted from an existing student/teacher account.
    app_response = client.post('/api/v1/teachers/apply', headers=t_headers, json={
        'institution':'IITM College', 'designation':'Student Mentor',
        'qualifications':'B.Tech CSE', 'skills':['Python'], 'languages':['English']
    })
    assert app_response.status_code == 201, app_response.text

    db = TestingSession()
    try:
        admin_hash, admin_salt = hash_password('AdminPass123!')
        admin = User(name='Admin User', email='admin@eurecaa.com', college='EURECAA', role='admin',
                     password_hash=admin_hash, password_salt=admin_salt, verification_status='approved')
        db.add(admin); db.commit()
    finally: db.close()
    admin_login = client.post('/api/login', json={'email':'admin@eurecaa.com','password':'AdminPass123!'})
    assert admin_login.status_code == 200, admin_login.text
    admin_headers={'Authorization':f"Bearer {admin_login.json()['token']}"}
    pending=client.get('/api/admin/pending',headers=admin_headers).json()['pending']
    assert pending
    approved=client.post('/api/admin/approve',headers=admin_headers,json={'user_id':teacher['user']['id'],'decision':'approved'})
    assert approved.status_code == 200, approved.text

    created_class=client.post('/api/classes',headers=t_headers,json={
        'title':'Python for Data Analysis','skill':'Python','description':'Learn practical Python analysis skills.',
        'price':500,'seats':5,'sessions':1,'when_text':'Saturday 5 PM','meet':'https://meet.example.test/demo','language':'English'
    })
    assert created_class.status_code == 201, created_class.text
    public_classes=client.get('/api/classes').json()['classes']
    assert 'meet' not in public_classes[0]  # meeting links must not leak in public discovery
    teacher_dash=client.get('/api/dashboard',headers=t_headers).json()
    assert teacher_dash['teaching'][0]['meet'].startswith('https://')
    student=signup(client,'student2@iitm.ac.in')
    s_headers={'Authorization':f"Bearer {student['token']}"}
    enrollment=client.post('/api/enroll',headers=s_headers,json={'class_id':created_class.json()['id']})
    assert enrollment.status_code == 201, enrollment.text
    bookings=client.get('/api/v1/bookings',headers=s_headers)
    assert bookings.status_code == 200 and len(bookings.json()['items']) == 1
    student_dash=client.get('/api/dashboard',headers=s_headers).json()
    assert student_dash['joined'][0]['meet'].startswith('https://')
    payment_order=client.post('/api/v1/payments/orders',headers=s_headers,json={'enrollment_id':1})
    assert payment_order.status_code == 201, payment_order.text
    payment_id=payment_order.json()['payment_id']
    completed=client.post('/api/v1/payments/mock/complete',headers=s_headers,json={'payment_id':payment_id,'outcome':'success'})
    assert completed.status_code == 200 and completed.json()['status']=='success'
    assert 'no real money' in completed.json()['message'].lower()


def test_commission_threshold_and_tax_configuration(client):
    from app.main import commission_breakdown
    from decimal import Decimal
    assert commission_breakdown(Decimal('1000')) == (Decimal('23.00'), Decimal('230.00'), Decimal('30.00'), Decimal('740.00'))
    assert commission_breakdown(Decimal('1001')) == (Decimal('27.00'), Decimal('270.27'), Decimal('30.03'), Decimal('700.70'))


def test_manual_verification_upload_is_private_and_admin_only(client, tmp_path, monkeypatch):
    import app.complete as complete
    monkeypatch.setattr(complete, 'UPLOAD_DIR', tmp_path)
    created = signup(client, 'learner.personal@gmail.com')
    assert created['verification_method'] == 'manual_document'
    token = created['token']
    headers = {'Authorization': f'Bearer {token}'}
    upload = client.post('/api/v1/verification/documents?document_type=fee_slip', headers=headers,
                         files={'file': ('fee-slip.pdf', b'%PDF-1.4 test document', 'application/pdf')})
    assert upload.status_code == 201, upload.text
    doc_id = upload.json()['id']
    # An ordinary user cannot access the private admin download route.
    assert client.get(f'/api/v1/admin/verification/documents/{doc_id}/download', headers=headers).status_code == 403
    from app.complete import admin_user
    from app.main import User
    app.dependency_overrides[admin_user] = lambda: User(id=999, role='admin')
    view = client.get(f'/api/v1/admin/verification/documents/{doc_id}/download')
    assert view.content == b'%PDF-1.4 test document' and view.headers['content-type'] == 'application/pdf'
    items = client.get('/api/v1/admin/verification/documents?status=all').json()['items']
    assert items[0]['id'] == doc_id and items[0]['available']
    del app.dependency_overrides[admin_user]
    assert list(tmp_path.rglob('*'))


def test_contact_submission_is_persisted(client):
    response = client.post('/api/v1/contact', json={
        'name':'Test Person','email':'person@gmail.com','subject':'Question','message':'I would like to know more.'
    })
    assert response.status_code == 201, response.text
    assert response.json()['id'] > 0


def test_razorpay_webhook_rejects_invalid_signature(client, monkeypatch):
    monkeypatch.setenv('RAZORPAY_WEBHOOK_SECRET', 'test-secret')
    response = client.post('/api/v1/payments/razorpay/webhook',
                           content=b'{"event":"payment.captured"}',
                           headers={'Content-Type':'application/json','X-Razorpay-Signature':'invalid','X-Razorpay-Event-Id':'evt-1'})
    assert response.status_code == 400


def test_production_pending_user_can_upload_but_not_use_platform(client, tmp_path, monkeypatch):
    import app.complete as complete
    monkeypatch.setenv('APP_ENV', 'production')
    monkeypatch.setattr(complete, 'UPLOAD_DIR', tmp_path)
    created = signup(client, 'pending.user@gmail.com')
    headers = {'Authorization': f"Bearer {created['token']}"}
    assert client.get('/api/dashboard', headers=headers).status_code == 403
    upload = client.post('/api/v1/verification/documents?document_type=id_card', headers=headers,
                         files={'file': ('id.png', b'\x89PNG\r\n\x1a\n' + b'0'*16, 'image/png')})
    assert upload.status_code == 201, upload.text
