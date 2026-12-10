import numpy as np

MATCH_THRESHOLD = 0.5  # 距离低于这个值才算匹配，越小越严格


def encode_image(file):
    """从图片里提取人脸特征向量。必须恰好一张脸。返回 (向量或None, 提示信息)。"""
    import face_recognition
    from PIL import Image, ImageOps

    img = Image.open(file)
    img = ImageOps.exif_transpose(img).convert("RGB")
    arr = np.array(img)
    locations = face_recognition.face_locations(arr)
    if len(locations) == 0:
        return None, "没有检测到人脸"
    if len(locations) > 1:
        return None, "检测到多张人脸，请只保留一个人"
    enc = face_recognition.face_encodings(arr, known_face_locations=locations)[0]
    return enc, "ok"


def to_blob(enc):
    return enc.astype(np.float64).tobytes()


def from_blob(blob):
    return np.frombuffer(blob, dtype=np.float64)


def best_match(enc, candidates):
    """candidates: [(person_id, name, blob), ...]
    返回按距离从小到大排序的 [(person_id, name, distance), ...]"""
    if not candidates:
        return []
    known = np.array([from_blob(b) for _, _, b in candidates])
    dists = np.linalg.norm(known - enc, axis=1)  # 与 face_recognition.face_distance 相同
    ranked = sorted(
        ((pid, name, float(d)) for (pid, name, _), d in zip(candidates, dists)),
        key=lambda x: x[2],
    )
    return ranked
