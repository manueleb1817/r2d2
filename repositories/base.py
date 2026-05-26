class BaseRepository:
    collection_name: str = ""

    def __init__(self, db):
        self.db = db
        self.col = db[self.collection_name]
