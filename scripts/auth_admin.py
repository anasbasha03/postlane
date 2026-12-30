"""Local operator provisioning. Never expose this CLI through a web endpoint."""

import argparse
from getpass import getpass
from pathlib import Path
import secrets
import os
import sys
import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from authentication import digest, hasher
from database import get_db_connection


class LocalLoginSetupError(ValueError):
    """Safe, user-facing account setup error; never includes secret input."""


def configure_local_owner_login(login_name, password, confirmation):
    """Trusted desktop/operator operation, never a public web endpoint."""
    company=os.getenv('LOCAL_COMPANY_ID','')
    if not company.isdigit() or int(company)<1:
        raise LocalLoginSetupError('Open this form using your Postlane installation shortcut.')
    name=login_name.strip().lower()
    if not name or len(name)>254 or any(character.isspace() or ord(character)<32 for character in name):
        raise LocalLoginSetupError('Choose a login name of 1–254 characters without spaces.')
    if not password:
        raise LocalLoginSetupError('Enter a password.')
    if len(password)>1024:
        raise LocalLoginSetupError('The password is too long (maximum 1,024 characters).')
    if password!=confirmation:
        raise LocalLoginSetupError('The passwords do not match.')
    try:
        with get_db_connection() as connection:
            owners=connection.execute("SELECT id FROM users WHERE company_id=%s AND role='owner' FOR UPDATE",(int(company),)).fetchall()
            if len(owners)!=1:
                raise LocalLoginSetupError('This workspace must have exactly one owner for local login setup.')
            uid=owners[0]['id']
            connection.execute('''INSERT INTO user_credentials(user_id,login_name,password_hash) VALUES (%s,%s,%s)
                ON CONFLICT(user_id) DO UPDATE SET login_name=excluded.login_name,
                password_hash=excluded.password_hash,changed_at=CURRENT_TIMESTAMP''',(uid,name,hasher.hash(password)))
            connection.execute('UPDATE auth_sessions SET revoked_at=CURRENT_TIMESTAMP WHERE user_id=%s',(uid,))
    except psycopg.errors.UniqueViolation:
        raise LocalLoginSetupError('That login name is already in use. Choose another name.') from None
    except psycopg.Error:
        raise LocalLoginSetupError('Could not save the login. Check that local PostgreSQL is running and try again.') from None
    return {'user_id':uid,'company_id':int(company),'login_name':name}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data',help='Customer private data directory (loads Windows-protected configuration).')
    commands = parser.add_subparsers(dest="command", required=True)
    user = commands.add_parser("enroll")
    user.add_argument("--user-id", type=int, required=True)
    user.add_argument("--login-name", required=True)
    workflow = commands.add_parser("automation")
    workflow.add_argument("--company-id", type=int, required=True)
    workflow.add_argument("--scope", choices=["emails:ingest", "interpretations:write"], action="append", required=True)
    revoke = commands.add_parser("revoke-automation")
    create = commands.add_parser('create-user')
    create.add_argument('--login-name',required=True)
    create.add_argument('--name',required=True)
    create.add_argument('--role',choices=['admin','staff'],default='staff')
    reset = commands.add_parser('reset-password')
    reset.add_argument('--login-name',required=True)
    args = parser.parse_args()
    if args.data:
        from local_config import load_config
        load_config(args.data)
    if args.command in ('create-user','reset-password'):
        company=os.getenv('LOCAL_COMPANY_ID','')
        if not company.isdigit() or int(company)<1:
            parser.error('Load a customer installation with --data before managing users.')
        name=args.login_name.strip().lower()
        if not name or len(name)>254: parser.error('Invalid login name.')
        password=getpass('New password (minimum 15 characters): ')
        if not 15<=len(password)<=1024 or password!=getpass('Confirm password: '):
            parser.error('Password length or confirmation is invalid.')
        with get_db_connection() as connection:
            if args.command=='create-user':
                if not args.name.strip() or len(args.name)>200: parser.error('Invalid display name.')
                uid=connection.execute("INSERT INTO users(company_id,name,email,role) VALUES (%s,%s,%s,%s) RETURNING id",
                    (int(company),args.name.strip(),secrets.token_hex(16)+'@local.invalid',args.role)).fetchone()['id']
                connection.execute('INSERT INTO user_credentials(user_id,login_name,password_hash) VALUES (%s,%s,%s)',(uid,name,hasher.hash(password)))
            else:
                row=connection.execute('''UPDATE user_credentials c SET password_hash=%s,changed_at=CURRENT_TIMESTAMP
                    FROM users u WHERE c.user_id=u.id AND u.company_id=%s AND c.login_name=%s RETURNING c.user_id''',
                    (hasher.hash(password),int(company),name)).fetchone()
                if not row: parser.error('User not found in this installation.')
                connection.execute('UPDATE auth_sessions SET revoked_at=CURRENT_TIMESTAMP WHERE user_id=%s',(row['user_id'],))
        print('Local user updated. Password was not printed; reset sessions were revoked.')
        return
    if args.command == "enroll":
        password = getpass("New password (minimum 15 characters): ")
        if len(password) < 15 or len(password) > 1024 or password != getpass("Confirm password: "):
            parser.error("Password length or confirmation is invalid.")
        name = args.login_name.strip().lower()
        if not name or len(name) > 254:
            parser.error("Login name must be 1 to 254 characters.")
        with get_db_connection() as connection:
            connection.execute("INSERT INTO user_credentials(user_id,login_name,password_hash) VALUES (%s,%s,%s)",
                               (args.user_id, name, hasher.hash(password)))
        print("User enrolled. No default credentials were created.")
    elif args.command == "automation":
        token = secrets.token_urlsafe(32)
        with get_db_connection() as connection:
            connection.execute("""INSERT INTO automation_credentials(token_hash,company_id,scopes,expires_at)
                VALUES (%s,%s,%s,CURRENT_TIMESTAMP + INTERVAL '30 days')""", (digest(token), args.company_id, args.scope))
        print("Store this token in n8n's credential store; it is shown only once:")
        print(token)
    else:
        token = getpass("Automation token to revoke: ")
        with get_db_connection() as connection:
            connection.execute("UPDATE automation_credentials SET revoked_at=CURRENT_TIMESTAMP WHERE token_hash=%s", (digest(token),))
        print("Revocation completed.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("Provisioning failed. Check the migration, identifiers and configuration locally.", file=sys.stderr)
        raise SystemExit(1)
