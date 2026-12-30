import os

import psycopg
from dotenv import load_dotenv

load_dotenv()

connection = psycopg.connect(
    host=os.getenv("DB_HOST"),
    port=os.getenv("DB_PORT"),
    dbname=os.getenv("DB_NAME"),
    user=os.getenv("DB_USER"),
    password=os.getenv("DB_PASSWORD"),
)

print("Connected to PostgreSQL successfully!")

cursor = connection.cursor()

cursor.execute("SELECT * FROM companies;")

rows = cursor.fetchall()

print(rows)

cursor.close()
connection.close()