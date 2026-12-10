"""业务逻辑测试：用内存数据库和随机向量，不需要摄像头。运行：pytest -q"""
import sqlite3

import numpy as np
import pytest

import checkin as ck
from db import SCHEMA
from faces import to_blob

rng = np.random.default_rng(0)
FACE_A = rng.normal(0, 0.1, 128)
FACE_B = rng.normal(0, 0.1, 128)
STRANGER = rng.normal(0, 0.1, 128)


def noisy(v, scale=0.005):
    return v + rng.normal(0, scale, v.shape)


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.executescript(SCHEMA)
    c.execute("INSERT INTO people(id, name, role, embedding) VALUES (1, 'T1', 'teacher', ?)", (to_blob(FACE_A),))
    c.execute("INSERT INTO people(id, name, role, embedding) VALUES (2, 'S1', 'student', ?)", (to_blob(FACE_B),))
    c.execute("INSERT INTO people(id, name, role) VALUES (3, 'S2', 'student')")  # 未注册人脸
    c.execute("INSERT INTO people(id, name, role) VALUES (4, 'S3', 'student')")  # 不在课上
    for sid in (2, 3, 4):
        c.execute("INSERT INTO packages(student_id, course, total_lessons, price) VALUES (?, 'Piano', 20, 2000)", (sid,))
    c.execute("INSERT INTO sessions(id, course, teacher_id, start_time) VALUES (1, 'Piano', 1, '2026-12-09T15:00')")
    c.execute("INSERT INTO session_students VALUES (1, 2)")
    c.execute("INSERT INTO session_students VALUES (1, 3)")
    c.commit()
    return c


def test_face_checkin_and_balance(conn):
    r = ck.check_in_face(conn, 1, noisy(FACE_B))
    assert r["status"] == "ok" and r["name"] == "S1"
    b = ck.student_summary(conn, 2)[0]
    assert (b["used"], b["remaining"], b["remaining_value"]) == (1, 19, 1900.0)


def test_duplicate_checkin_is_not_recorded_twice(conn):
    ck.check_in_face(conn, 1, noisy(FACE_B))
    r = ck.check_in_face(conn, 1, noisy(FACE_B))
    assert r["status"] == "already"
    assert conn.execute("SELECT COUNT(*) FROM attendance").fetchone()[0] == 1


def test_stranger_is_rejected(conn):
    r = ck.check_in_face(conn, 1, STRANGER)
    assert r["status"] == "no_match"
    assert conn.execute("SELECT COUNT(*) FROM attendance").fetchone()[0] == 0


def test_two_similar_faces_are_ambiguous(conn):
    conn.execute("UPDATE people SET embedding = ? WHERE id = 1", (to_blob(FACE_B),))  # 老师和学生同脸
    r = ck.check_in_face(conn, 1, noisy(FACE_B))
    assert r["status"] == "ambiguous"
    assert conn.execute("SELECT COUNT(*) FROM attendance").fetchone()[0] == 0


def test_manual_requires_note_and_is_flagged(conn):
    assert ck.manual_check_in(conn, 1, 3, "")["status"] == "need_note"
    r = ck.manual_check_in(conn, 1, 3, "camera broken")
    assert r["status"] == "ok"
    row = conn.execute("SELECT method, note FROM attendance WHERE person_id = 3").fetchone()
    assert row == ("manual", "camera broken")


def test_manual_rejects_person_not_in_session(conn):
    assert ck.manual_check_in(conn, 1, 4, "walk-in")["status"] == "not_expected"


def test_teacher_count_and_session_status(conn):
    ck.check_in_face(conn, 1, noisy(FACE_A))
    sessions = ck.list_sessions(conn, *_week())
    assert sessions[0]["teacher_in"] is True and sessions[0]["arrived"] == 1
    att = ck.attendance_between(conn, *_week())
    assert att[0]["role"] == "teacher" and att[0]["n"] == 1


def _week():
    from datetime import datetime
    return datetime(2026, 12, 7), datetime(2026, 12, 14)
