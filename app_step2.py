import sqlite3
import streamlit as st
from faces import encode_image, to_blob, best_match, MATCH_THRESHOLD

st.title("Step 2: 人脸注册与识别测试")
conn = sqlite3.connect("attendance.db")

tab_enrol, tab_rec = st.tabs(["注册", "识别"])

with tab_enrol:
    people = conn.execute(
        "SELECT id, name, role FROM people ORDER BY role, name"
    ).fetchall()
    options = {f"{name} ({role})": pid for pid, name, role in people}
    choice = st.selectbox("把这张脸注册为：", list(options))
    photo = st.camera_input("拍一张照片", key="enrol")
    if photo and st.button("保存人脸特征"):
        enc, msg = encode_image(photo)
        if enc is None:
            st.error(msg)
        else:
            conn.execute(
                "UPDATE people SET embedding = ? WHERE id = ?",
                (to_blob(enc), options[choice]),
            )
            conn.commit()
            st.success(f"已注册：{choice}（只保存了特征向量，没有保存照片）")

with tab_rec:
    rows = conn.execute(
        "SELECT id, name, embedding FROM people WHERE embedding IS NOT NULL"
    ).fetchall()
    st.write(f"已注册 {len(rows)} 人，匹配阈值 {MATCH_THRESHOLD}")
    photo2 = st.camera_input("拍一张照片来识别", key="rec")
    if photo2:
        enc, msg = encode_image(photo2)
        if enc is None:
            st.error(msg)
        elif not rows:
            st.warning("还没有人注册")
        else:
            ranked = best_match(enc, rows)
            pid, name, dist = ranked[0]
            if dist < MATCH_THRESHOLD:
                st.success(f"识别为：{name}，距离 {dist:.3f}")
            else:
                st.error(f"未识别（最像 {name}，但距离 {dist:.3f}，超过阈值）")
            st.table(
                [{"姓名": n, "距离": round(d, 3)} for _, n, d in ranked[:5]]
            )
