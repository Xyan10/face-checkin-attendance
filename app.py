import sqlite3
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

import checkin as ck
from faces import encode_image, to_blob

ROLE_CN = {"teacher": "老师", "student": "学生"}

st.set_page_config(page_title="刷脸打卡与课时系统", layout="wide")
st.title("刷脸打卡与课时系统")
st.caption("演示项目：所有人员和课程都是模拟数据；数据库只保存人脸特征向量，不保存照片。")

conn = sqlite3.connect("attendance.db")

# ---------- 侧边栏：选周 + 测试工具 ----------
picked = st.sidebar.date_input("查看哪一周", value=date.today())
week_start = datetime.combine(picked - timedelta(days=picked.weekday()), datetime.min.time())
week_end = week_start + timedelta(days=7)
st.sidebar.caption(f"{week_start:%Y-%m-%d} 至 {(week_end - timedelta(days=1)):%Y-%m-%d}")

with st.sidebar.expander("测试工具"):
    if st.checkbox("我确认要清空所有打卡记录") and st.button("清空打卡记录"):
        conn.execute("DELETE FROM attendance")
        conn.commit()
        st.rerun()

sessions = ck.list_sessions(conn, week_start, week_end)


def session_label(s):
    opened = "（已开课）" if s["teacher_in"] else ""
    return (f"#{s['id']} {s['start_time'].replace('T', ' ')} · {s['course']} · "
            f"{s['teacher']} · 已到 {s['arrived']}/{s['expected']}{opened}")


def show_result(r):
    status = r["status"]
    if status == "ok":
        st.success(r["message"])
        if r.get("role") == "student":
            b = ck.student_summary(conn, r["person_id"])[0]
            st.info(f"{b['name']}：已上 {b['used']} 节，剩余 {b['remaining']} 节，"
                    f"约 {b['remaining_value']:.2f} 元")
    elif status == "already":
        st.warning(r["message"])
    else:
        st.error(r["message"])


tab_checkin, tab_manual, tab_balance, tab_report, tab_enrol = st.tabs(
    ["打卡", "手动补录", "学生课时", "周报", "人脸注册"]
)

# ---------- 打卡 ----------
with tab_checkin:
    only_face = st.checkbox("只显示含已注册人脸的课（测试时建议勾选）", value=True)
    shown = [s for s in sessions if s["with_face"] > 0] if only_face else sessions
    if not shown:
        st.info("这一周没有符合条件的课。先去“人脸注册”页，把你的脸注册给一个本周有课的人。")
    else:
        labels = {session_label(s): s["id"] for s in shown}
        sid = labels[st.selectbox("选择课程", list(labels))]
        photo = st.camera_input("拍照打卡", key=f"cam_{sid}")
        if photo and st.button("确认打卡", type="primary"):
            enc, msg = encode_image(photo)
            if enc is None:
                st.error(msg)
            else:
                show_result(ck.check_in_face(conn, sid, enc))

        st.subheader("本节课名单")
        roster = ck.expected_people(conn, sid)
        st.dataframe(
            pd.DataFrame([{
                "姓名": p["name"], "身份": ROLE_CN[p["role"]],
                "已注册人脸": "是" if p["embedding"] is not None else "否",
                "已打卡": "是" if p["checked_in"] else "否",
            } for p in roster]),
            hide_index=True, use_container_width=True,
        )

# ---------- 手动补录 ----------
with tab_manual:
    st.write("识别失败或设备故障时使用。必须写明原因，记录会被单独标记，周报里会统计。")
    if not sessions:
        st.info("这一周没有课。")
    else:
        labels_all = {session_label(s): s["id"] for s in sessions}
        msid = labels_all[st.selectbox("选择课程", list(labels_all), key="manual_session")]
        pending = [p for p in ck.expected_people(conn, msid) if not p["checked_in"]]
        if not pending:
            st.info("这节课所有人都已打卡。")
        else:
            opts = {f"{p['name']}（{ROLE_CN[p['role']]}）": p["id"] for p in pending}
            who = opts[st.selectbox("补录对象", list(opts))]
            note = st.text_input("原因（必填）", placeholder="例如：摄像头故障 / 口罩无法识别")
            if st.button("提交补录"):
                show_result(ck.manual_check_in(conn, msid, who, note))

# ---------- 学生课时 ----------
with tab_balance:
    rows = ck.student_summary(conn)
    df = pd.DataFrame(rows).rename(columns={
        "name": "学生", "bought": "购买课时", "used": "已上", "remaining": "剩余课时",
        "unit_price": "单价", "remaining_value": "剩余金额",
    }).drop(columns=["id"])
    low = int((df["剩余课时"] <= 3).sum())
    st.metric("剩余 3 节及以下的学生", low)
    st.dataframe(df, hide_index=True, use_container_width=True)

# ---------- 周报 ----------
with tab_report:
    att = pd.DataFrame(ck.attendance_between(conn, week_start, week_end))
    held = sum(1 for s in sessions if s["teacher_in"])
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("本周课数", len(sessions))
    c2.metric("已开课（老师已到）", held)
    if att.empty:
        c3.metric("学生上课总次数", 0)
        c4.metric("手动补录次数", 0)
        st.info("本周还没有打卡记录。")
    else:
        students = att[att["role"] == "student"]
        teachers = att[att["role"] == "teacher"]
        c3.metric("学生上课总次数", int(students["n"].sum()))
        c4.metric("手动补录次数", int(att["manual_n"].sum()))

        st.subheader("学生本周上课次数分布")
        if students.empty:
            st.write("暂无")
        else:
            dist = students["n"].value_counts().sort_index()
            dist.index = [f"{i} 节" for i in dist.index]
            st.bar_chart(dist)
        st.subheader("学生明细")
        st.dataframe(students.rename(columns={"name": "学生", "n": "本周上课", "manual_n": "其中手动补录"})
                     .drop(columns=["role"]), hide_index=True, use_container_width=True)
        st.subheader("老师授课次数")
        st.dataframe(teachers.rename(columns={"name": "老师", "n": "本周授课", "manual_n": "其中手动补录"})
                     .drop(columns=["role"]), hide_index=True, use_container_width=True)

# ---------- 人脸注册 ----------
with tab_enrol:
    st.write("只用你自己的脸，或明确同意的人的脸。数据库只存特征向量，不存照片。")
    people = conn.execute(
        "SELECT id, name, role, embedding IS NOT NULL FROM people ORDER BY role, name"
    ).fetchall()
    opts = {f"{n}（{ROLE_CN[r]}）{' ✔已注册' if e else ''}": pid for pid, n, r, e in people}
    pid = opts[st.selectbox("把这张脸注册为：", list(opts))]
    mine = ck.sessions_of_person(conn, pid, week_start, week_end)
    st.caption("这个人本周的课：" + (
        "；".join(f"#{m['id']} {m['start_time'].replace('T', ' ')} {m['course']}" for m in mine)
        if mine else "无"))
    st.caption("同一张脸最好只注册给一个身份；如果同一节课里有两个人脸太像，系统会拒绝自动打卡。")
    photo = st.camera_input("拍一张照片", key="enrol_cam")
    if photo and st.button("保存人脸特征"):
        enc, msg = encode_image(photo)
        if enc is None:
            st.error(msg)
        else:
            conn.execute("UPDATE people SET embedding = ? WHERE id = ?", (to_blob(enc), pid))
            conn.commit()
            st.success("已保存特征向量（没有保存照片）")
