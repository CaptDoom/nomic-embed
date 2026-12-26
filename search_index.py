"""SQLite full-text index, built once then maintained by database triggers."""


def ensure_search_index(connection):
    exists = connection.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE name='letter_fts'").first()
    if exists:
        return
    connection.exec_driver_sql("CREATE VIRTUAL TABLE letter_fts USING fts5(subject, letter_no, body)")
    connection.exec_driver_sql("INSERT INTO letter_fts(rowid,subject,letter_no,body) SELECT e.email_id,e.subject,e.letter_no,COALESCE(b.body,'') FROM emails e LEFT JOIN email_body b ON b.email_id=e.email_id")
    statements = [
        """CREATE TRIGGER letter_search_insert AFTER INSERT ON emails BEGIN
        INSERT INTO letter_fts(rowid,subject,letter_no,body) VALUES(new.email_id,new.subject,new.letter_no,''); END""",
        """CREATE TRIGGER letter_search_update AFTER UPDATE OF subject,letter_no ON emails BEGIN
        UPDATE letter_fts SET subject=new.subject,letter_no=new.letter_no WHERE rowid=new.email_id; END""",
        """CREATE TRIGGER letter_search_delete AFTER DELETE ON emails BEGIN
        DELETE FROM letter_fts WHERE rowid=old.email_id; END""",
        """CREATE TRIGGER letter_body_insert AFTER INSERT ON email_body BEGIN
        UPDATE letter_fts SET body=new.body WHERE rowid=new.email_id; END""",
        """CREATE TRIGGER letter_body_update AFTER UPDATE OF body ON email_body BEGIN
        UPDATE letter_fts SET body=new.body WHERE rowid=new.email_id; END""",
        """CREATE TRIGGER letter_body_delete AFTER DELETE ON email_body BEGIN
        UPDATE letter_fts SET body='' WHERE rowid=old.email_id; END""",
    ]
    for statement in statements:
        connection.exec_driver_sql(statement)
