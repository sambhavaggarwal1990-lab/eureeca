import argparse
from sqlalchemy import select
from app.main import SessionLocal, User, hash_password
p=argparse.ArgumentParser(description='Promote an existing EURECAA account to administrator')
p.add_argument('email')
a=p.parse_args()
with SessionLocal() as db:
    user=db.scalar(select(User).where(User.email==a.email.lower().strip()))
    if not user: raise SystemExit('No account found for that email. Register first.')
    user.role='admin'; user.verification_status='approved'; user.verification_method='admin'; user.is_active=True; db.commit()
print(f'Admin enabled for {a.email}. Sign out and sign in again.')
