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

SIG_X_RATIO = 0.215
SIG_Y_RATIO = 0.905
SIG_W_RATIO = 0.095   

DATE_X_RATIO = 0.500  
DATE_Y_RATIO = 0.935
FONT_SIZE_RATIO = 0.014

def render_signed_image(image_bytes: bytes) -> str:
    base_img = Image.open(BytesIO(image_bytes)).convert("RGBA")
    w, h = base_img.size

    sig_img = Image.open(SIG_PATH).convert("RGBA")
    target_w = max(40, int(w * SIG_W_RATIO))
    target_h = max(16, int(sig_img.height * (target_w / sig_img.width)))
    sig_resized = sig_img.resize((target_w, target_h), Image.Resampling.LANCZOS)

    sig_x = int(w * SIG_X_RATIO)
    sig_y = int(h * SIG_Y_RATIO)
    base_img.alpha_composite(sig_resized, (sig_x, sig_y))

    tz = pytz.timezone("Asia/Bangkok")
    now = datetime.now(tz)
    date_text = f"{now.day:02d}/{now.month:02d}/{now.year + 543}"

    draw = ImageDraw.Draw(base_img)
    font_size = max(14, int(w * FONT_SIZE_RATIO))
    try:
        font = ImageFont.truetype(FONT_PATH, font_size)
    except OSError:
        font = ImageFont.load_default()

    date_x = int(w * DATE_X_RATIO)
    date_y = int(h * DATE_Y_RATIO)
    draw.text((date_x, date_y), date_text, font=font, fill=(10, 35, 110, 255))

    filename = f"{uuid.uuid4().hex}.jpg"
    out_path = os.path.join(OUTPUT_DIR, filename)
    base_img.convert("RGB").save(out_path, "JPEG", quality=95)
    return filename


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


@app.post("/sign")
def sign_endpoint():
    if API_KEY and request.headers.get("X-API-Key") != API_KEY:
        return jsonify({"error": "unauthorized"}), 401

    image_bytes = None
    if "file" in request.files:
        image_bytes = request.files["file"].read()
    elif request.data:
        image_bytes = request.data

    if not image_bytes:
        return jsonify({"error": "missing image data"}), 400

    filename = render_signed_image(image_bytes)
    base_url = os.environ.get("PUBLIC_BASE_URL", request.host_url.rstrip("/"))
    return jsonify({
        "filename": filename,
        "image_url": f"{base_url}/files/{filename}",
    })


@app.get("/files/<filename>")
def get_file(filename):
    return send_from_directory(OUTPUT_DIR, filename, mimetype="image/jpeg")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    app.run(host="0.0.0.0", port=port)
