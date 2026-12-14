def search(db, name):
    db.execute("select * from users where name = '" + name + "'")
