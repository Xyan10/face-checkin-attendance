"""打卡业务逻辑（不依赖界面，方便测试）。"""
from datetime import datetime

import numpy as np

from faces import from_blob, MATCH_THRESHOLD

# 最像的两个人距离相差小于这个值，视为无法区分，拒绝自动打卡
AMBIGUITY_MARGIN = 0.03


def _iso(dt):
    return dt.isoformat(timespec="minutes")


def list_sessions(conn, start, end):
    """[start, end) 内的课，附带应到人数、已到人数、老师是否已到、已注册人脸人数。"""
    rows = conn.execute(
        """
        SELECT s.id, s.course, s.start_time, t.name,
               1 + (SELECT COUNT(*) FROM session_students ss WHERE ss.session_id = s.id),
               (SELECT COUNT(*) FROM attendance a WHERE a.session_id = s.id),
               EXISTS(SELECT 1 FROM attendance a
                      WHERE a.session_id = s.id AND a.person_id = s.teacher_id),
               (SELECT COUNT(*) FROM people p
                 WHERE p.embedding IS NOT NULL
                   AND (p.id = s.teacher_id
                        OR p.id IN (SELECT student_id FROM session_students ss
                                    WHERE ss.session_id = s.id)))
        FROM sessions s JOIN people t ON t.id = s.teacher_id
        WHERE s.start_time >= ? AND s.start_time < ?
        ORDER BY s.start_time
        """,
        (_iso(start), _iso(end)),
    ).fetchall()
    keys = ["id", "course", "start_time", "teacher",
            "expected", "arrived", "teacher_in", "with_face"]
    out = []
    for r in rows:
        d = dict(zip(keys, r))
        d["teacher_in"] = bool(d["teacher_in"])
        out.append(d)
    return out


def sessions_of_person(conn, person_id, start, end):
    rows = conn.execute(
        """
        SELECT s.id, s.course, s.start_time
        FROM sessions s
        WHERE s.start_time >= ? AND s.start_time < ?
          AND (s.teacher_id = ?
               OR s.id IN (SELECT session_id FROM session_students WHERE student_id = ?))
        ORDER BY s.start_time
        """,
        (_iso(start), _iso(end), person_id, person_id),
    ).fetchall()
    return [dict(id=r[0], course=r[1], start_time=r[2]) for r in rows]


def expected_people(conn, session_id):
    """这节课的应到人员（老师在前），并标明是否已打卡。"""
    rows = conn.execute(
        """
        SELECT p.id, p.name, p.role, p.embedding,
               EXISTS(SELECT 1 FROM attendance a
                      WHERE a.session_id = ? AND a.person_id = p.id)
        FROM people p
        WHERE p.id = (SELECT teacher_id FROM sessions WHERE id = ?)
           OR p.id IN (SELECT student_id FROM session_students WHERE session_id = ?)
        ORDER BY p.role DESC, p.name
        """,
        (session_id, session_id, session_id),
    ).fetchall()
    return [
        dict(id=r[0], name=r[1], role=r[2], embedding=r[3], checked_in=bool(r[4]))
        for r in rows
    ]


def _insert(conn, session_id, person_id, method, distance=None, note=None):
    conn.execute(
        "INSERT INTO attendance(session_id, person_id, checked_in_at, method, distance, note) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (session_id, person_id, datetime.now().isoformat(timespec="seconds"),
         method, distance, note),
    )
    conn.commit()


def check_in_face(conn, session_id, enc, threshold=MATCH_THRESHOLD):
    """只在这节课的应到人员里匹配。返回带 status 的字典：
    ok / already / no_match / ambiguous / no_candidates"""
    people = [p for p in expected_people(conn, session_id) if p["embedding"] is not None]
    if not people:
        return {"status": "no_candidates",
                "message": "这节课还没有任何已注册人脸的应到人员"}

    known = np.array([from_blob(p["embedding"]) for p in people])
    dists = np.linalg.norm(known - enc, axis=1)
    order = np.argsort(dists)
    best = people[order[0]]
    d = float(dists[order[0]])

    if d >= threshold:
        return {"status": "no_match", "name": best["name"], "distance": d,
                "message": f"未识别：最像 {best['name']}，距离 {d:.3f}，超过阈值 {threshold}"}

    if len(order) > 1:
        other = people[order[1]]
        d2 = float(dists[order[1]])
        if d2 - d < AMBIGUITY_MARGIN:
            return {"status": "ambiguous", "distance": d,
                    "message": (f"无法区分 {best['name']}（{d:.3f}）和 {other['name']}（{d2:.3f}），"
                                "请重拍，或使用手动补录")}

    if best["checked_in"]:
        return {"status": "already", "person_id": best["id"], "name": best["name"],
                "role": best["role"], "distance": d,
                "message": f"{best['name']} 这节课已经打过卡了，没有重复记录"}

    _insert(conn, session_id, best["id"], "face", distance=d)
    return {"status": "ok", "person_id": best["id"], "name": best["name"],
            "role": best["role"], "distance": d,
            "message": f"{best['name']} 打卡成功（距离 {d:.3f}）"}


def manual_check_in(conn, session_id, person_id, note):
    """手动补录：必须写原因，并标记为 manual。"""
    note = (note or "").strip()
    if len(note) < 2:
        return {"status": "need_note", "message": "手动补录必须写明原因"}
    people = {p["id"]: p for p in expected_people(conn, session_id)}
    if person_id not in people:
        return {"status": "not_expected", "message": "这个人不在这节课的应到名单里"}
    p = people[person_id]
    if p["checked_in"]:
        return {"status": "already", "message": f"{p['name']} 这节课已经有记录了"}
    _insert(conn, session_id, person_id, "manual", note=note)
    return {"status": "ok", "person_id": person_id, "name": p["name"], "role": p["role"],
            "message": f"已手动补录 {p['name']}（原因：{note}）"}


def student_summary(conn, student_id=None):
    """每个学生：总课时、已上、剩余课时、单价、剩余金额。"""
    extra = "AND p.id = ?" if student_id is not None else ""
    params = (student_id,) if student_id is not None else ()
    rows = conn.execute(
        f"""
        SELECT p.id, p.name, COALESCE(pk.lessons, 0), COALESCE(pk.price, 0.0),
               (SELECT COUNT(*) FROM attendance a WHERE a.person_id = p.id)
        FROM people p
        LEFT JOIN (SELECT student_id, SUM(total_lessons) AS lessons, SUM(price) AS price
                   FROM packages GROUP BY student_id) pk ON pk.student_id = p.id
        WHERE p.role = 'student' {extra}
        ORDER BY p.name
        """,
        params,
    ).fetchall()
    out = []
    for sid, name, bought, price, used in rows:
        unit = price / bought if bought else 0.0
        remaining = bought - used
        out.append(dict(
            id=sid, name=name, bought=bought, used=used, remaining=remaining,
            unit_price=round(unit, 2),
            remaining_value=round(max(remaining, 0) * unit, 2),
        ))
    return out


def attendance_between(conn, start, end):
    """[start, end) 内每个人的上课/授课次数，以及其中手动补录的次数。"""
    rows = conn.execute(
        """
        SELECT p.name, p.role, COUNT(*), SUM(a.method = 'manual')
        FROM attendance a
        JOIN sessions s ON s.id = a.session_id
        JOIN people p ON p.id = a.person_id
        WHERE s.start_time >= ? AND s.start_time < ?
        GROUP BY p.id
        ORDER BY p.role DESC, COUNT(*) DESC, p.name
        """,
        (_iso(start), _iso(end)),
    ).fetchall()
    return [dict(name=r[0], role=r[1], n=r[2], manual_n=r[3] or 0) for r in rows]
