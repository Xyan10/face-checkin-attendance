import sqlite3
import random
from datetime import datetime, timedelta

SCHEMA = """
CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('student', 'teacher')),
    embedding BLOB                      -- 人脸特征向量，注册时写入
);
CREATE TABLE IF NOT EXISTS packages (   -- 学生购买的课时包
    id INTEGER PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES people(id),
    course TEXT NOT NULL,
    total_lessons INTEGER NOT NULL,
    price REAL NOT NULL                 -- 整个课时包的价格
);
CREATE TABLE IF NOT EXISTS sessions (   -- 课表
    id INTEGER PRIMARY KEY,
    course TEXT NOT NULL,
    teacher_id INTEGER NOT NULL REFERENCES people(id),
    start_time TEXT NOT NULL,
    duration_min INTEGER NOT NULL DEFAULT 60
);
CREATE TABLE IF NOT EXISTS session_students (  -- 每节课的应到学生
    session_id INTEGER REFERENCES sessions(id),
    student_id INTEGER REFERENCES people(id),
    PRIMARY KEY (session_id, student_id)
);
CREATE TABLE IF NOT EXISTS attendance (  -- 打卡记录
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    person_id INTEGER NOT NULL REFERENCES people(id),
    checked_in_at TEXT NOT NULL,
    method TEXT NOT NULL CHECK (method IN ('face', 'manual')),
    distance REAL,                       -- 人脸匹配距离，越小越像
    note TEXT,                           -- 手动补录必须写原因
    UNIQUE (session_id, person_id)       -- 同一节课同一个人只能打卡一次
);
"""


def seed(conn):
    """用模拟数据填充：10名老师、40名学生、本周8节课。全部是虚构的。"""
    random.seed(0)
    cur = conn.cursor()

    teachers = [
        cur.execute(
            "INSERT INTO people(name, role) VALUES (?, 'teacher')",
            (f"Teacher {i:02d}",),
        ).lastrowid
        for i in range(1, 11)
    ]

    courses = ["Piano", "Drawing", "Coding"]
    student_course = {}
    for i in range(1, 41):
        sid = cur.execute(
            "INSERT INTO people(name, role) VALUES (?, 'student')",
            (f"Student {i:02d}",),
        ).lastrowid
        course = random.choice(courses)
        student_course[sid] = course
        cur.execute(
            "INSERT INTO packages(student_id, course, total_lessons, price) "
            "VALUES (?, ?, ?, ?)",
            (sid, course, 20, 2000.0),   # 20节课 2000元，即单价100
        )

    # 本周8节课，每节1~3名应到学生
    monday = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    monday -= timedelta(days=monday.weekday())
    for k in range(8):
        course = courses[k % 3]
        start = monday + timedelta(days=k % 5, hours=15 + k // 5)
        sess = cur.execute(
            "INSERT INTO sessions(course, teacher_id, start_time) VALUES (?, ?, ?)",
            (course, random.choice(teachers), start.isoformat(timespec="minutes")),
        ).lastrowid
        pool = [s for s, c in student_course.items() if c == course]
        for sid in random.sample(pool, min(len(pool), random.randint(1, 3))):
            cur.execute("INSERT INTO session_students VALUES (?, ?)", (sess, sid))
    conn.commit()


if __name__ == "__main__":
    conn = sqlite3.connect("attendance.db")
    conn.executescript(SCHEMA)
    if conn.execute("SELECT COUNT(*) FROM people").fetchone()[0] == 0:
        seed(conn)
    for table in ["people", "packages", "sessions", "session_students", "attendance"]:
        n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(table, n)
