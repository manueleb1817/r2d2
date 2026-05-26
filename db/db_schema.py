import logging
from pymongo import MongoClient, ASCENDING, DESCENDING
from pymongo.errors import CollectionInvalid
from config import MONGO_URI, DB_NAME

logger = logging.getLogger(__name__)


def get_client() -> MongoClient:
    return MongoClient(MONGO_URI)


def get_db():
    client = get_client()
    return client[DB_NAME]


def setup_collections():
    client = get_client()
    db = client[DB_NAME]

    collections = {
        "games": [
            [("date", ASCENDING), ("game_id", ASCENDING)],
        ],
        "props": [
            [("player", ASCENDING), ("date", ASCENDING)],
            [("date", DESCENDING)],
        ],
        "game_logs": [
            [("player", ASCENDING), ("date", ASCENDING)],
            [("player", ASCENDING), ("opponent", ASCENDING)],
        ],
        "injuries": [
            [("player", ASCENDING)],
            [("team", ASCENDING)],
        ],
        "projections": [
            [("player", ASCENDING), ("date", ASCENDING)],
        ],
        "results": [
            [("player", ASCENDING), ("date", ASCENDING)],
        ],
        "player_actuals": [
            [("player_id", ASCENDING), ("game_date", ASCENDING)],
            [("game_date", DESCENDING)],
        ],
        "projection_errors": [
            [("player_id", ASCENDING), ("game_date", ASCENDING)],
            [("player_name", ASCENDING), ("stat", ASCENDING)],
        ],
    }

    for name, indexes in collections.items():
        try:
            db.create_collection(name)
            logger.info("Created collection: %s", name)
        except CollectionInvalid:
            logger.debug("Collection already exists: %s", name)

        for index_spec in indexes:
            db[name].create_index(index_spec)

    logger.info("DB setup complete — database: %s", DB_NAME)
    client.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    setup_collections()
