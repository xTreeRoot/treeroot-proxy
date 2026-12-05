"""Current-schema, disposable test data. This module is never deployed."""
from contextlib import contextmanager
import hashlib
from pathlib import Path
import sqlite3
import time


def password_hash(password):
    salt = bytes.fromhex('01' * 16)
    value = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 600000)
    return salt.hex() + ':' + value.hex()


def initialize(folder, password='fixture-password'):
    path = Path(folder) / 'panel.sqlite3'
    if path.exists():
        raise ValueError('Test database already exists')
    with database(path) as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.executescript((Path(__file__).parent / 'fixtures/current-schema.sql').read_text())
        db.execute('INSERT INTO admin VALUES(1,?,?)', ('admin', password_hash(password)))
        db.execute('INSERT INTO users(id,name,client_uuid,email,token,created) VALUES(1,?,?,?,?,?)',
                   ('Fixture', 'fixture-uuid', 'owner@treeroot.local', 'fixture-token', int(time.time())))
        db.executemany('INSERT INTO egress_blacklist(host,created,updated) VALUES(?,?,?)',
                       [(host, int(time.time()), int(time.time())) for host in (
                           'accounts.google.com', 'www.google.com', 'content-autofill.googleapis.com')])
    return path


@contextmanager
def database(path):
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()
