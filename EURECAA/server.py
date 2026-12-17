import os, sqlite3, secrets, hashlib, hmac, json, re, datetime
from contextlib import contextmanager
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from pathlib import Path
ROOT=Path(__file__).resolve().parent
DB=Path(os.environ.get('EURECAA_DB',str(ROOT/'eurecaa.sqlite3')))
SESSIONS={}
@contextmanager
def db():
 c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON')
 try: yield c; c.commit()
 finally:c.close()
def init():
 with db() as c:
  c.executescript('''CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,name TEXT NOT NULL,email TEXT UNIQUE NOT NULL,college TEXT NOT NULL,year TEXT,role TEXT NOT NULL,password TEXT NOT NULL,salt TEXT NOT NULL,teach_status TEXT NOT NULL DEFAULT 'none',faculty_email TEXT,interests TEXT DEFAULT '[]',created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS classes(id INTEGER PRIMARY KEY,teacher_id INTEGER NOT NULL REFERENCES users(id),title TEXT NOT NULL,skill TEXT NOT NULL,description TEXT NOT NULL,price INTEGER NOT NULL,seats INTEGER NOT NULL,sessions INTEGER NOT NULL,when_text TEXT NOT NULL,meet TEXT NOT NULL,calendar TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS enrollments(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),class_id INTEGER NOT NULL REFERENCES classes(id),payment_status TEXT NOT NULL DEFAULT 'demo',created_at TEXT DEFAULT CURRENT_TIMESTAMP,UNIQUE(user_id,class_id));
CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),class_id INTEGER NOT NULL REFERENCES classes(id),rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),comment TEXT NOT NULL,created_at TEXT DEFAULT CURRENT_TIMESTAMP,UNIQUE(user_id,class_id));''')
def hashpw(p,s):return hashlib.pbkdf2_hmac('sha256',p.encode(),bytes.fromhex(s),260000).hex()
def userdict(u):
 d=dict(u); [d.pop(k,None) for k in ('password','salt')]; d['interests']=json.loads(d['interests']);return d
class Handler(SimpleHTTPRequestHandler):
 def __init__(self,*args,**kwargs):super().__init__(*args,directory=str(ROOT),**kwargs)
 def send(self,code,data):
  b=json.dumps(data).encode();self.send_response(code);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(b)
 def body(self):
  n=int(self.headers.get('Content-Length','0'))
  if n>100000:raise ValueError('Request too large')
  return json.loads(self.rfile.read(n) or b'{}')
 def auth(self,c):
  token=self.headers.get('Authorization','').removeprefix('Bearer ');uid=SESSIONS.get(token)
  return c.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone() if uid else None
 def require(self,c):
  u=self.auth(c)
  if not u:raise PermissionError('Please sign in')
  return u
 def do_GET(self):
  p=urlparse(self.path)
  if not p.path.startswith('/api/'):
   if p.path=='/':self.path='/index.html'
   return super().do_GET()
  try:
   with db() as c:
    if p.path=='/api/me':
     u=self.auth(c);return self.send(200,{'user':userdict(u) if u else None})
    if p.path=='/api/classes':
     q=parse_qs(p.query);where=[];args=[]
     if q.get('q'):where.append('(lower(cl.title) LIKE ? OR lower(cl.skill) LIKE ?)');v='%'+q['q'][0].lower()+'%';args.extend([v,v])
     if q.get('skill') and q['skill'][0]!='all':where.append('cl.skill=?');args.append(q['skill'][0])
     sql='''SELECT cl.*,u.name teacher,u.college,(SELECT COUNT(*) FROM enrollments e WHERE e.class_id=cl.id) enrolled,(SELECT ROUND(AVG(r.rating),1) FROM reviews r WHERE r.class_id=cl.id) rating FROM classes cl JOIN users u ON u.id=cl.teacher_id'''
     if where:sql+=' WHERE '+' AND '.join(where)
     sql+=' ORDER BY cl.id DESC'
     return self.send(200,{'classes':[dict(r) for r in c.execute(sql,args)]})
    if p.path=='/api/dashboard':
     u=self.require(c)
     joined=[dict(r) for r in c.execute('''SELECT cl.*,u.name teacher,e.payment_status FROM enrollments e JOIN classes cl ON cl.id=e.class_id JOIN users u ON u.id=cl.teacher_id WHERE e.user_id=? ORDER BY e.id DESC''',(u['id'],))]
     mine=[dict(r) for r in c.execute('''SELECT cl.*,(SELECT COUNT(*) FROM enrollments e WHERE e.class_id=cl.id) enrolled FROM classes cl WHERE teacher_id=? ORDER BY id DESC''',(u['id'],))]
     return self.send(200,{'joined':joined,'teaching':mine})
    if p.path=='/api/admin/pending':
     u=self.require(c)
     if u['role']!='admin':raise PermissionError('Admin only')
     return self.send(200,{'pending':[userdict(x) for x in c.execute("SELECT * FROM users WHERE teach_status='pending'")]})
    return self.send(404,{'error':'Not found'})
  except PermissionError as e:self.send(403,{'error':str(e)})
  except Exception as e:self.send(400,{'error':str(e)})
 def do_POST(self):
  try:
   x=self.body();p=urlparse(self.path).path
   with db() as c:
    if p=='/api/signup':
     name=str(x.get('name','')).strip();email=str(x.get('email','')).strip().lower();pw=str(x.get('password',''));college=str(x.get('college','')).strip();role=x.get('role','student');faculty=str(x.get('faculty_email','')).strip().lower()
     if len(name)<2 or len(college)<2 or not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',email):raise ValueError('Enter valid name, college and email')
     if not re.search(r'(\.edu(?:\.[a-z]{2})?|\.ac\.[a-z]{2})$',email.split('@')[-1]):raise ValueError('A college email (.edu or .ac.in) is required')
     if len(pw)<8:raise ValueError('Password must be at least 8 characters')
     if role not in ('student','teacher','both'):raise ValueError('Invalid role')
     if role!='student' and (not faculty or faculty==email):raise ValueError('A separate faculty email is required for teacher approval')
     salt=secrets.token_hex(16);status='pending' if role!='student' else 'none'
     cur=c.execute('INSERT INTO users(name,email,college,year,role,password,salt,teach_status,faculty_email,interests) VALUES(?,?,?,?,?,?,?,?,?,?)',(name,email,college,str(x.get('year','')),role,hashpw(pw,salt),salt,status,faculty,json.dumps(x.get('interests',[]))))
     token=secrets.token_urlsafe(32);SESSIONS[token]=cur.lastrowid
     return self.send(201,{'token':token,'user':userdict(c.execute('SELECT * FROM users WHERE id=?',(cur.lastrowid,)).fetchone())})
    if p=='/api/login':
     u=c.execute('SELECT * FROM users WHERE email=?',(str(x.get('email','')).lower().strip(),)).fetchone()
     if not u or not hmac.compare_digest(hashpw(str(x.get('password','')),u['salt']),u['password']):raise PermissionError('Invalid credentials')
     token=secrets.token_urlsafe(32);SESSIONS[token]=u['id'];return self.send(200,{'token':token,'user':userdict(u)})
    u=self.require(c)
    if p=='/api/logout':
     SESSIONS.pop(self.headers.get('Authorization','').removeprefix('Bearer '),None);return self.send(200,{'ok':True})
    if p=='/api/classes':
     if u['teach_status']!='approved':raise PermissionError('Faculty approval required to publish classes')
     title=str(x.get('title','')).strip();desc=str(x.get('description','')).strip();price=int(x.get('price',0));seats=int(x.get('seats',0));sessions=int(x.get('sessions',0));meet=str(x.get('meet',''))
     if len(title)<6 or len(desc)<20 or not 29<=price<=199 or not 1<=seats<=50 or not 1<=sessions<=12:raise ValueError('Check title, description, price (₹29–₹199), seats and sessions')
     if not re.fullmatch(r'https://meet\.google\.com/[A-Za-z0-9-]+',meet):raise ValueError('Valid Google Meet link required')
     cur=c.execute('INSERT INTO classes(teacher_id,title,skill,description,price,seats,sessions,when_text,meet,calendar) VALUES(?,?,?,?,?,?,?,?,?,?)',(u['id'],title,str(x.get('skill','General'))[:80],desc,price,seats,sessions,str(x.get('when_text',''))[:150],meet,str(x.get('calendar',''))[:300]))
     return self.send(201,{'id':cur.lastrowid})
    if p=='/api/enroll':
     cid=int(x.get('class_id',0));cl=c.execute('SELECT * FROM classes WHERE id=?',(cid,)).fetchone()
     if not cl:raise ValueError('Class not found')
     if cl['teacher_id']==u['id']:raise ValueError('Cannot enroll in your own class')
     if c.execute('SELECT id FROM enrollments WHERE user_id=? AND class_id=?',(u['id'],cid)).fetchone():raise ValueError('Already enrolled')
     if c.execute('SELECT COUNT(*) FROM enrollments WHERE class_id=?',(cid,)).fetchone()[0]>=cl['seats']:raise ValueError('Class is full')
     c.execute('INSERT INTO enrollments(user_id,class_id) VALUES(?,?)',(u['id'],cid))
     return self.send(201,{'ok':True,'payment_status':'demo','message':'Demo enrollment saved. No payment was collected.'})
    if p=='/api/reviews':
     cid=int(x.get('class_id',0));rating=int(x.get('rating',0));comment=str(x.get('comment','')).strip()
     if not 1<=rating<=5 or len(comment)<5:raise ValueError('Rating 1–5 and a comment required')
     if not c.execute('SELECT id FROM enrollments WHERE user_id=? AND class_id=?',(u['id'],cid)).fetchone():raise PermissionError('Only enrolled students can review')
     c.execute('INSERT INTO reviews(user_id,class_id,rating,comment) VALUES(?,?,?,?)',(u['id'],cid,rating,comment));return self.send(201,{'ok':True})
    if p=='/api/admin/approve':
     if u['role']!='admin':raise PermissionError('Admin only')
     target=int(x.get('user_id',0));decision=x.get('decision')
     if decision not in ('approved','rejected'):raise ValueError('Invalid decision')
     c.execute("UPDATE users SET teach_status=? WHERE id=? AND teach_status='pending'",(decision,target));return self.send(200,{'ok':True})
    return self.send(404,{'error':'Not found'})
  except sqlite3.IntegrityError:self.send(409,{'error':'Account already exists or duplicate record'})
  except PermissionError as e:self.send(403,{'error':str(e)})
  except Exception as e:self.send(400,{'error':str(e)})
if __name__=='__main__':
 init();port=int(os.environ.get('PORT','8000'));print(f'EURECAA at http://localhost:{port}');ThreadingHTTPServer(('127.0.0.1',port),Handler).serve_forever()
