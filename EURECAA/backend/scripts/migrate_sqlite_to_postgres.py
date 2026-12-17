"""One-time import of the original EURECAA SQLite MVP into configured PostgreSQL."""
import argparse, sqlite3, json, os
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.main import Base, User, Class, Enrollment, Review, hash_password

p=argparse.ArgumentParser()
p.add_argument('--sqlite', default='../eurecaa.sqlite3')
p.add_argument('--database-url', default=os.getenv('DATABASE_URL'))
a=p.parse_args()
if not a.database_url or not a.database_url.startswith('postgresql'):
    raise SystemExit('Set DATABASE_URL to a PostgreSQL connection string or pass --database-url')
src=sqlite3.connect(a.sqlite); src.row_factory=sqlite3.Row
engine=create_engine(a.database_url, pool_pre_ping=True)
Base.metadata.create_all(engine)
with Session(engine) as dst:
    id_map={}
    for r in src.execute('SELECT * FROM users'):
        old=dst.query(User).filter_by(email=r['email'].lower()).first()
        if old: id_map[r['id']]=old.id; continue
        # Original MVP stores PBKDF2 hash and salt in separate columns.
        u=User(name=r['name'],email=r['email'].lower(),college=r['college'],year=r['year'],role=r['role'],password_hash=r['password'],password_salt=r['salt'],teach_status=r['teach_status'],faculty_email=r['faculty_email'],interests=r['interests'] or '[]',verification_status='pending')
        dst.add(u); dst.flush(); id_map[r['id']]=u.id
    for r in src.execute('SELECT * FROM classes'):
        teacher=id_map.get(r['teacher_id'])
        if teacher and not dst.query(Class).filter_by(id=r['id']).first():
            dst.add(Class(id=r['id'],teacher_id=teacher,title=r['title'],skill=r['skill'],description=r['description'],price=r['price'],seats=r['seats'],sessions=r['sessions'],when_text=r['when_text'],meet=r['meet'],calendar=r['calendar'],status='published'))
    dst.flush()
    for r in src.execute('SELECT * FROM enrollments'):
        uid=id_map.get(r['user_id'])
        if uid and dst.get(Class,r['class_id']) and not dst.query(Enrollment).filter_by(user_id=uid,class_id=r['class_id']).first():
            dst.add(Enrollment(user_id=uid,class_id=r['class_id'],payment_status=r['payment_status'],status='confirmed'))
    dst.flush()
    for r in src.execute('SELECT * FROM reviews'):
        uid=id_map.get(r['user_id'])
        if uid and dst.get(Class,r['class_id']) and not dst.query(Review).filter_by(user_id=uid,class_id=r['class_id']).first():
            dst.add(Review(user_id=uid,class_id=r['class_id'],rating=r['rating'],comment=r['comment']))
    dst.commit()
print('SQLite import completed. Verify counts and IDs before switching traffic.')
