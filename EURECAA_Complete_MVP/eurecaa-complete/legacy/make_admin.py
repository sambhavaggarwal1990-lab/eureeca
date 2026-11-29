import sys
from server import init,db
if len(sys.argv)!=2:raise SystemExit('Usage: python make_admin.py you@college.ac.in')
init()
with db() as c:
 cur=c.execute('UPDATE users SET role=? WHERE email=?',('admin',sys.argv[1].lower()))
 if not cur.rowcount:raise SystemExit('No account with that email')
print('Admin role assigned. Restart the server and sign in.')
