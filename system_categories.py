"""Provider-controlled categories; Spam is never an AI guess."""


def spam_category(connection, company):
    connection.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (f'spam:{company}',))
    row = connection.execute("SELECT id FROM categories WHERE company_id=%s AND system_role='spam'", (company,)).fetchone()
    if row:
        connection.execute('UPDATE category_rules SET archived_at=NULL WHERE company_id=%s AND category_id=%s',(company,row['id']))
        return row['id']
    row = connection.execute("SELECT id FROM categories WHERE company_id=%s AND lower(name)='spam' ORDER BY id LIMIT 1", (company,)).fetchone()
    if row:
        connection.execute("UPDATE categories SET system_role='spam' WHERE id=%s", (row['id'],))
    else:
        row = connection.execute("INSERT INTO categories(company_id,name,system_role) VALUES (%s,'Spam','spam') RETURNING id", (company,)).fetchone()
    connection.execute('UPDATE category_rules SET archived_at=NULL WHERE company_id=%s AND category_id=%s', (company,row['id']))
    return row['id']
