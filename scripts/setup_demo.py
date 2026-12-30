"""Provision a separate local demo. Never migrate or seed email_intelligence."""
import json
import os
from pathlib import Path
import secrets
import sys
from datetime import datetime, timedelta, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import psycopg
from dotenv import set_key
from psycopg import sql
from psycopg.types.json import Jsonb
from database import get_db_connection
from authentication import hasher, digest

DEMO_DB = 'email_intelligence_demo'
CATEGORIES = [
    ('Hotel Reservation', 'Confirmed bookings, reservation confirmations and booking changes.', ['hotel_name','guest_name','check_in','check_out','booking_reference']),
    ('Hotel Enquiry', 'Questions about availability, rates or rooms before booking.', ['hotel_name','check_in','check_out','rooms','guests']),
    ('Events', 'Invitations, event registrations and conference arrangements.', ['event_name','event_date','venue','registration_link']),
    ('Promotions', 'Marketing offers, airline promotions and product announcements.', ['brand','offer','valid_until']),
    ('Spam', 'Unsolicited scams, suspicious offers and irrelevant bulk messages.', []),
]
SAMPLES = [
    ('reservations@marigold.example.test','Reservation confirmed - Mehta family, Goa', 'Dear team, your reservation MG-4821 at Marigold Goa is confirmed for 2 deluxe rooms, 4 guests, 12-15 December 2026. Guest: Rahul Mehta. Breakfast included. Please share arrival time.',0,{'hotel_name':'Marigold Goa','guest_name':'Rahul Mehta','check_in':'2026-12-12','check_out':'2026-12-15','booking_reference':'MG-4821'}),
    ('ananya@example.test','Kerala holiday - availability for 6 guests?', 'Hello, we are planning a Kerala holiday from 18 to 22 December 2026. Could you check availability at Lakeview Retreat for 3 rooms and 6 adults? Please include breakfast rates. Thanks, Ananya.',1,{'hotel_name':'Lakeview Retreat','check_in':'2026-12-18','check_out':'2026-12-22','rooms':3,'guests':6}),
    ('events@travelcircle.example.test','Travel Connect 2026 - registration confirmed', 'Your registration for Travel Connect 2026 is confirmed. Join us at the Bengaluru Convention Centre on 15 November 2026. Registration TC-928. This is an industry event, not a hotel reservation.',2,{'event_name':'Travel Connect 2026','event_date':'2026-11-15','venue':'Bengaluru Convention Centre'}),
    ('offers@skywing.example.test','Fly more, spend less - festive fares', 'Skywing festive fares are here! Save 20 percent on selected domestic flights booked before 30 November 2026. This is a promotional announcement, not a flight booking.',3,{'brand':'Skywing','offer':'20% off selected domestic flights','valid_until':'2026-11-30'}),
    ('prize@unknown.example.test','Urgent: claim your overseas lottery prize', 'You have won a lottery you did not enter. Transfer a processing fee immediately to claim it. Do not verify this message with anyone.',4,{}),
    ('vikram@example.test','Hold our rooms for the conference?', 'Hi, following our conversation, please hold 10 rooms for the conference. We have not finalized dates, signed the contract or paid the deposit. Is this sufficient to confirm our booking? Please advise.',1,{}),
    ('frontdesk@cedar.example.test','Booking update - Sharma, Manali', 'Booking CE-291 for Priya Sharma is confirmed at Cedar Lodge, Manali, 20-24 December 2026. One mountain-view room for 2 guests. Airport transfer is not included.',0,{'hotel_name':'Cedar Lodge','guest_name':'Priya Sharma','check_in':'2026-12-20','check_out':'2026-12-24','booking_reference':'CE-291'}),
    ('nisha@example.test','Dubai hotel rates for January', 'Please quote 2 double rooms at Desert Pearl Dubai for 5-9 January 2027, 4 adults. We need refundable rates and breakfast. No reservation has been made yet.',1,{'hotel_name':'Desert Pearl Dubai','check_in':'2027-01-05','check_out':'2027-01-09','rooms':2,'guests':4}),
    ('partners@travelcircle.example.test','Invitation: South India Tourism Forum', 'Please join our South India Tourism Forum at Chennai Trade Centre on 8 December 2026. Registration opens next week. This invitation does not include accommodation.',2,{'event_name':'South India Tourism Forum','event_date':'2026-12-08','venue':'Chennai Trade Centre'}),
    ('sales@bags.example.test','New luggage collection for travel partners', 'Introducing our new luggage collection. Partner discounts are available this month. Browse our catalogue when convenient.',3,{'brand':'Travel Bags','offer':'Partner luggage discounts'}),
    ('arjun@example.test','Family trip to Jaipur - need your advice', 'We are a family of 5 visiting Jaipur in February. Can you recommend a hotel with connecting rooms and tell us the approximate rates? Our dates are flexible.',1,{}),
    ('reservations@orchid.example.test','Confirmed: Orchid Kochi - booking OR-731', 'Your booking OR-731 at Orchid Kochi is confirmed for 3 rooms, 6 guests, 2-5 January 2027. Lead guest: Asha Nair.',0,{'hotel_name':'Orchid Kochi','guest_name':'Asha Nair','check_in':'2027-01-02','check_out':'2027-01-05','booking_reference':'OR-731'}),
]

def main():
    local = ROOT / '.local'
    local.mkdir(exist_ok=True)
    with get_db_connection() as source:
        params = source.info.get_parameters()
    params['password'] = os.getenv('DB_PASSWORD')
    params['dbname'] = 'postgres'
    with psycopg.connect(**params, autocommit=True) as admin:
        if admin.execute('SELECT 1 FROM pg_database WHERE datname=%s',(DEMO_DB,)).fetchone():
            print('Demo database already exists. No schema, accounts or sample data changed.')
            return
        admin.execute(sql.SQL('CREATE DATABASE {} TEMPLATE template0').format(sql.Identifier(DEMO_DB)))
    params['dbname'] = DEMO_DB
    accounts = []
    token, webhook = secrets.token_urlsafe(40), secrets.token_urlsafe(40)
    with psycopg.connect(**params, autocommit=True) as connection:
        for filename in ('001_initial_schema.sql','002_authentication.sql','003_dashboard.sql','004_category_archive.sql','005_outgoing_messages.sql'):
            migration = (ROOT/'database'/filename).read_text(encoding='utf-8')
            connection.execute(migration[migration.index('BEGIN;'):])
        with connection.transaction():
            for index, name in enumerate(('Olive Trails','Coastal Escapes'),1):
                company = connection.execute('INSERT INTO companies(name) VALUES (%s) RETURNING id',(name,)).fetchone()[0]
                uid = connection.execute("INSERT INTO users(company_id,name,email,role) VALUES (%s,%s,%s,'owner') RETURNING id",(company,'Demo Administrator',f'owner{index}@example.test')).fetchone()[0]
                password = secrets.token_urlsafe(18)
                login = f'demo{index}'
                connection.execute('INSERT INTO user_credentials(user_id,login_name,password_hash) VALUES (%s,%s,%s)',(uid,login,hasher.hash(password)))
                accounts.append(dict(company=name,login=login,password=password))
                account = connection.execute("INSERT INTO email_accounts(company_id,email_address,provider) VALUES (%s,%s,'gmail') RETURNING id",(company,f'demo{index}@example.test')).fetchone()[0]
                cats=[]
                for title,description,fields in CATEGORIES:
                    cat = connection.execute('INSERT INTO categories(company_id,name) VALUES (%s,%s) RETURNING id',(company,title)).fetchone()[0]
                    cats.append(cat)
                    connection.execute('INSERT INTO category_rules VALUES (%s,%s,%s,%s)',(cat,company,description,Jsonb(fields)))
                for number,sample in enumerate(SAMPLES if index==1 else SAMPLES[:2]):
                    sender,subject,body,cat,data=sample
                    thread=connection.execute('INSERT INTO threads(company_id,gmail_thread_id) VALUES (%s,%s) RETURNING id',(company,f'demo-thread-{index}-{number}')).fetchone()[0]
                    eid=connection.execute('INSERT INTO emails(company_id,email_account_id,thread_id,gmail_message_id,sender,subject,body,received_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id',(company,account,thread,f'demo-message-{index}-{number}',sender,subject,body,datetime.now(timezone.utc)-timedelta(hours=number*3))).fetchone()[0]
                    if number!=10:
                        connection.execute('INSERT INTO ai_interpretations(company_id,email_id,category_id,extracted_data,classification_status) VALUES (%s,%s,%s,%s,%s)',(company,eid,cats[cat],Jsonb(data),'needs_review' if number==5 else 'classified'))
            connection.execute("INSERT INTO automation_credentials(token_hash,company_id,scopes,expires_at) VALUES (%s,1,ARRAY['emails:ingest','interpretations:write'],CURRENT_TIMESTAMP+INTERVAL '30 days')",(digest(token),))
    (local/'demo-access.json').write_text(json.dumps(accounts,indent=2),encoding='utf-8')
    (local/'demo.env').write_text(f'DB_NAME={DEMO_DB}\nAUTH_MODE=authenticated\nAPP_ENV=development\nAPP_ORIGIN=http://127.0.0.1:8010\nDEMO_MODE=true\nREPLY_MODE=n8n\nN8N_CLASSIFY_URL=http://127.0.0.1:5678/webhook/postlane-classify\nN8N_REPLY_URL=http://127.0.0.1:5678/webhook/postlane-reply\nN8N_WEBHOOK_SECRET={webhook}\nDEMO_AUTOMATION_TOKEN={token}\n',encoding='utf-8')
    set_key(str(local/'demo.env'), 'N8N_SEND_URL', 'http://127.0.0.1:5678/webhook/postlane-send')
    print('Separate demo database created with two companies and synthetic emails. Login details: .local/demo-access.json (private). Original database unchanged.')

if __name__=='__main__':
    main()
