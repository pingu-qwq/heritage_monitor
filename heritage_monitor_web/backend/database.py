import aiosqlite
from config import DATABASE_PATH

SEED_BUILDINGS = [
    ("鼓楼", "明代木结构三层鼓楼，城中心标志性建筑", "城中心"),
    ("文庙", "清代文庙建筑群，保存有精美石雕", "东城区"),
    ("城门楼", "明代砖砌防御城门楼，城墙体系一部分", "北门"),
    ("祠堂", "传统庭院式宗祠，梁柱彩绘丰富", "老城南"),
    ("石塔", "七层六角唐代风格石塔", "西山"),
    ("牌坊", "清代花岗岩纪念牌坊，雕工精细", "中心广场"),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS buildings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    description TEXT,
    location TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS inspection_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    building_id INTEGER NOT NULL,
    start_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    start_epoch REAL,
    end_time TIMESTAMP,
    duration INTEGER,
    health_level TEXT,
    health_summary TEXT,
    notes TEXT,
    FOREIGN KEY (building_id) REFERENCES buildings(id)
);

CREATE TABLE IF NOT EXISTS sensor_readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    timestamp REAL NOT NULL,
    type TEXT NOT NULL CHECK(type IN ('env', 'thermal', 'health', 'vision')),
    data_json TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES inspection_sessions(id)
);

CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER,
    compare_session_id INTEGER,
    building_id INTEGER,
    content TEXT NOT NULL,
    generated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    report_type TEXT NOT NULL CHECK(report_type IN ('current', 'historical', 'comparison')),
    FOREIGN KEY (session_id) REFERENCES inspection_sessions(id),
    FOREIGN KEY (compare_session_id) REFERENCES inspection_sessions(id),
    FOREIGN KEY (building_id) REFERENCES buildings(id)
);

CREATE INDEX IF NOT EXISTS idx_sessions_building ON inspection_sessions(building_id);
CREATE INDEX IF NOT EXISTS idx_sessions_start ON inspection_sessions(start_time);
CREATE INDEX IF NOT EXISTS idx_sessions_health ON inspection_sessions(health_level);
CREATE INDEX IF NOT EXISTS idx_readings_session ON sensor_readings(session_id);
CREATE INDEX IF NOT EXISTS idx_readings_session_type ON sensor_readings(session_id, type);
CREATE INDEX IF NOT EXISTS idx_readings_ts ON sensor_readings(timestamp);
CREATE INDEX IF NOT EXISTS idx_reports_session ON reports(session_id);
CREATE INDEX IF NOT EXISTS idx_reports_type ON reports(report_type);
"""

_db = None


async def get_db():
    global _db
    if _db is None:
        _db = await aiosqlite.connect(DATABASE_PATH)
        _db.row_factory = aiosqlite.Row
        await _db.execute("PRAGMA journal_mode=WAL")
        await _db.execute("PRAGMA foreign_keys=ON")
    return _db


async def close_db():
    global _db
    if _db:
        await _db.close()
        _db = None


async def init_db():
    db = await get_db()
    await db.executescript(SCHEMA)
    # Migration: add start_epoch column if missing
    try:
        await db.execute("ALTER TABLE inspection_sessions ADD COLUMN start_epoch REAL")
    except Exception:
        pass
    cursor = await db.execute("SELECT COUNT(*) FROM buildings")
    count = (await cursor.fetchone())[0]
    if count == 0:
        await db.executemany(
            "INSERT INTO buildings (name, description, location) VALUES (?, ?, ?)",
            SEED_BUILDINGS,
        )
        await db.commit()
