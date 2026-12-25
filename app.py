import os
import uuid
from datetime import datetime
from io import BytesIO

import pytz
from flask import Flask, jsonify, request, send_from_directory
from PIL import Image, ImageDraw, ImageFont

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.path.join(BASE_DIR, "signed_output")
os.makedirs(OUTPUT_DIR, exist_ok=True)

SIG_PATH = os.path.join(BASE_DIR, "Asset 1.png")
FONT_PATH = os.path.join(BASE_DIR, "fonts", "Kanit-Medium.ttf")
API_KEY = os.environ.get("SIGN_API_KEY", "")

# ตำแหน่งลายเซ็น (โซน Issue By / ผู้เสนอ)
SIG_X_RATIO = 0.195
SIG_Y_RATIO = 0.868
SIG_W_RATIO = 0.095  # ลดขนาดลงเล็กน้อยให้เส้นดูคมและไม่บวม

# ตำแหน่งวันที่ (กึ่งกลางระหว่างลายเซ็น 2 ฝั่ง ด้านล่าง)
DATE_X_RATIO = 0.495
DATE_Y_RATIO = 0.935
FONT_SIZE_RATIO = 0.013


def get_public_base_url() -> str:
    env_url = (os.environ.get("PUBLIC_BASE_URL") or "").strip()
    if env_url:
        cleaned = env_url.rstrip("/")
        if cleaned.endswith("/sign"):
            cleaned = cleaned[:-5]
        return cleaned
    return request.host_url.rstrip("/")


def load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(FONT_PATH, size=size)
    except Exception:
        return ImageFont.load_default()


def render_signed_image(image_bytes: bytes, date_text: str | None = None) -> str:
    base_img = Image.open(BytesIO(image_bytes)).convert("RGBA")
    w, h = base_img.size

    # 1. วางลายเซ็นแบบย่อครั้งเดียวด้วย LANCZOS เพื่อลดรอยแตก
    if os.path.exists(SIG_PATH):
        sig_img = Image.open(SIG_PATH).convert("RGBA")
        target_w = max(40, int(w * SIG_W_RATIO))
        target_h = max(1, int(sig_img.height * (target_w / sig_img.width)))
        sig_resized = sig_img.resize((target_w, target_h), Image.Resampling.LANCZOS)

        sig_x = int(w * SIG_X_RATIO)
        sig_y = int(h * SIG_Y_RATIO)
        base_img.alpha_composite(sig_resized, (sig_x, sig_y))

    # 2. วางวันที่กึ่งกลางระหว่าง 2 ฝั่ง พร้อมขอบจางๆ กันกลืนกับพื้นหลัง
    if not date_text:
        tz = pytz.timezone("Asia/Bangkok")
        now = datetime.now(tz)
        date_text = f"{now.day:02d}/{now.month:02d}/{now.year + 543}"

    draw = ImageDraw.Draw(base_img)
    font_size = max(14, int(w * FONT_SIZE_RATIO))
    font = load_font(font_size)

    date_x = int(w * DATE_X_RATIO)
    date_y = int(h * DATE_Y_RATIO)

    # วาดเงา/ขอบบางๆ สีขาวรอบตัวอักษรช่วยให้คมขึ้นบนจุดที่สีเข้ม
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

    filename = f"{uuid.uuid4().hex}.jpg"
    out_path = os.path.join(OUTPUT_DIR, filename)

    # บันทึก JPEG คุณภาพสูง (4:4:4) ลดอาการขอบฟุ้ง
    rgb_img = base_img.convert("RGB")
    rgb_img.save(out_path, format="JPEG", quality=95, subsampling=0, optimize=True)
    return filename


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


@app.post("/sign")
def sign():
    if API_KEY:
        provided = request.headers.get("X-API-Key", "")
        if provided != API_KEY:
            return jsonify({"error": "unauthorized"}), 401

    date_text = request.form.get("date_text") or (request.json.get("date_text") if request.is_json else None)

    image_bytes = None
    if "image" in request.files:
        image_bytes = request.files["image"].read()
    elif request.is_json and request.json.get("image_base64"):
        import base64
        image_bytes = base64.b64decode(request.json["image_base64"])
    elif request.data:
        image_bytes = request.data

    if not image_bytes:
        return jsonify({"error": "missing image"}), 400

    filename = render_signed_image(image_bytes, date_text=date_text)
    base_url = get_public_base_url()
    file_url = f"{base_url}/files/{filename}"

    return jsonify({
        "status": "ok",
        "filename": filename,
        "url": file_url,
        "signed_url": file_url,
    })


@app.get("/files/<filename>")
def get_file(filename):
    return send_from_directory(OUTPUT_DIR, filename)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
