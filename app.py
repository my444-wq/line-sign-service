import base64
import os
import tempfile
import uuid
from datetime import datetime
from io import BytesIO

import pytz
from flask import Flask, Response, jsonify, request, send_from_directory
from PIL import Image, ImageDraw, ImageFont, ImageOps

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.path.join(BASE_DIR, "signed_output")
os.makedirs(OUTPUT_DIR, exist_ok=True)

SIG_PATH = os.path.join(BASE_DIR, "Asset 1.png")
FONT_PATH = os.path.join(BASE_DIR, "fonts", "Kanit-Medium.ttf")

MEMORY_CACHE = {}
MAX_CACHE_ITEMS = 150

# ตำแหน่งลายเซ็น (โซน Issue By / ผู้เสนอ)
SIG_X_RATIO = 0.195
SIG_Y_RATIO = 0.868
SIG_W_RATIO = 0.095

# ตำแหน่งวันที่ (กึ่งกลางระหว่างลายเซ็น 2 ฝั่ง ด้านล่าง)
DATE_X_RATIO = 0.495
DATE_Y_RATIO = 0.935
FONT_SIZE_RATIO = 0.013


def get_api_key() -> str:
    return (os.environ.get("SIGN_API_KEY") or "").strip()


def get_public_base_url() -> str:
    env_url = (os.environ.get("PUBLIC_BASE_URL") or "").strip()
    if env_url:
        cleaned = env_url.rstrip("/")
        if cleaned.endswith("/sign"):
            cleaned = cleaned[:-5]
        return cleaned
    return request.host_url.rstrip("/")


def load_font(size: int):
    try:
        return ImageFont.truetype(FONT_PATH, size=size)
    except Exception:
        return ImageFont.load_default()


def cache_image_bytes(filename: str, data: bytes) -> None:
    if not data:
        return
    if len(MEMORY_CACHE) >= MAX_CACHE_ITEMS:
        oldest_key = next(iter(MEMORY_CACHE))
        MEMORY_CACHE.pop(oldest_key, None)
    MEMORY_CACHE[filename] = data


def write_bytes_atomic(out_path: str, data: bytes) -> None:
    fd, tmp_path = tempfile.mkstemp(dir=OUTPUT_DIR, prefix=".tmp_")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, out_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def extract_image_bytes() -> bytes:
    if "image" in request.files:
        data = request.files["image"].read()
        if data:
            return data

    if request.is_json:
        payload = request.get_json(silent=True) or {}
        b64 = payload.get("image_base64") or ""
        if b64:
            if "," in b64:
                b64 = b64.split(",", 1)[1]
            return base64.b64decode(b64)

    if request.form.get("image_base64"):
        b64 = request.form.get("image_base64", "")
        if "," in b64:
            b64 = b64.split(",", 1)[1]
        return base64.b64decode(b64)

    content_type = (request.content_type or "").lower()
    if request.data and "multipart/form-data" not in content_type:
        return request.data

    return b""


def extract_date_text() -> str:
    date_text = ""
    if request.form:
        date_text = (request.form.get("date_text") or "").strip()
    if not date_text and request.is_json:
        payload = request.get_json(silent=True) or {}
        date_text = str(payload.get("date_text") or "").strip()

    if date_text:
        return date_text

    tz = pytz.timezone("Asia/Bangkok")
    now = datetime.now(tz)
    return f"{now.day:02d}/{now.month:02d}/{now.year + 543}"


def render_signed_image(image_bytes: bytes, date_text: str):
    opened = Image.open(BytesIO(image_bytes))
    opened = ImageOps.exif_transpose(opened)
    base_img = opened.convert("RGBA")
    w, h = base_img.size

    if os.path.exists(SIG_PATH):
        sig_img = Image.open(SIG_PATH).convert("RGBA")
        target_w = max(60, int(w * SIG_W_RATIO))
        target_h = max(1, int(sig_img.height * (target_w / sig_img.width)))
        sig_resized = sig_img.resize((target_w, target_h), Image.Resampling.LANCZOS)

        sig_x = int(w * SIG_X_RATIO)
        sig_y = int(h * SIG_Y_RATIO)
        base_img.alpha_composite(sig_resized, (sig_x, sig_y))

    draw = ImageDraw.Draw(base_img)
    font_size = max(14, int(w * FONT_SIZE_RATIO))
    font = load_font(font_size)

    date_x = int(w * DATE_X_RATIO)
    date_y = int(h * DATE_Y_RATIO)

    stroke_w = max(1, int(font_size * 0.08))
    draw.text(
        (date_x, date_y),
        date_text,
        font=font,
        fill=(25, 35, 75, 255),
        anchor="mm",
        stroke_width=stroke_w,
        stroke_fill=(255, 255, 255, 230),
    )

    buf = BytesIO()
    rgb_img = base_img.convert("RGB")
    rgb_img.save(buf, format="JPEG", quality=92, subsampling=0, optimize=True)
    out_bytes = buf.getvalue()

    if not out_bytes:
        raise RuntimeError("Rendered JPEG is empty")

    filename = f"{uuid.uuid4().hex}.jpg"
    out_path = os.path.join(OUTPUT_DIR, filename)
    write_bytes_atomic(out_path, out_bytes)
    cache_image_bytes(filename, out_bytes)

    return filename, len(out_bytes)


@app.get("/")
def root():
    return jsonify({"status": "ok", "service": "line-sign-service"})


@app.get("/health")
def health():
    return jsonify({
        "status": "ok",
        "sig_exists": os.path.exists(SIG_PATH),
        "font_exists": os.path.exists(FONT_PATH),
    })


@app.post("/sign")
def sign():
    expected_key = get_api_key()
    if expected_key:
        provided = (request.headers.get("X-API-Key") or "").strip()
        if provided != expected_key:
            return jsonify({"error": "unauthorized"}), 401

    date_text = extract_date_text()

    try:
        image_bytes = extract_image_bytes()
    except Exception as exc:
        return jsonify({"error": "invalid_image_payload", "detail": str(exc)}), 400

    if not image_bytes:
        return jsonify({"error": "missing image"}), 400

    try:
        filename, size_bytes = render_signed_image(image_bytes, date_text=date_text)
    except Exception as exc:
        app.logger.exception("render_signed_image failed: %s", exc)
        return jsonify({"error": "render_failed", "detail": str(exc)}), 500

    base_url = get_public_base_url()
    file_url = f"{base_url}/files/{filename}"

    return jsonify({
        "status": "ok",
        "filename": filename,
        "size_bytes": size_bytes,
        "url": file_url,
        "signed_url": file_url,
    })


@app.get("/files/<filename>")
def get_file(filename):
    safe_name = os.path.basename(filename)
    out_path = os.path.join(OUTPUT_DIR, safe_name)

    if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
        resp = send_from_directory(OUTPUT_DIR, safe_name, mimetype="image/jpeg")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    cached = MEMORY_CACHE.get(safe_name)
    if cached:
        resp = Response(cached, status=200, mimetype="image/jpeg")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    return jsonify({"error": "file not found"}), 404


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
