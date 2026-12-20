
import os
import re
import ipaddress
import uuid
import hashlib

from urllib.parse import urlparse, parse_qs

from flask import Flask, render_template, request, jsonify
from werkzeug.utils import secure_filename

import cv2
import numpy as np

try:
    from pyzbar.pyzbar import decode as zbar_decode
except Exception:
    zbar_decode = None


# ==========================================
# CONFIGURATION
# ==========================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")

ALLOWED_EXTENSIONS = {
    "png", "jpg", "jpeg", "webp", "bmp"
}

MAX_UPLOAD_BYTES = 5 * 1024 * 1024

app = Flask(__name__)

app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


# ==========================================
# SECURITY KEYWORDS
# ==========================================

URL_SHORTENERS = {
    "bit.ly", "tinyurl.com", "t.co",
    "goo.gl", "is.gd", "cutt.ly",
    "rb.gy", "shorturl.at"
}

SUSPICIOUS_TERMS = {
    "login", "verify", "verification",
    "update", "secure", "password",
    "banking", "wallet", "kyc",
    "claim", "prize"
}


# ==========================================
# FILE VALIDATION
# ==========================================

def allowed_file(filename):

    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower()
        in ALLOWED_EXTENSIONS
    )


# ==========================================
# IMAGE PREPROCESSING
# ==========================================

def _prepare_image_variants(image):

    """Generate enhanced images for QR detection."""

    variants = []

    gray = (
        cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if len(image.shape) == 3
        else image.copy()
    )

    variants.append(gray)

    h, w = gray.shape[:2]

    # Upscale small images
    if max(h, w) < 2000:

        scale = min(4.0, 2000 / max(h, w))

        if scale > 1:

            enlarged = cv2.resize(
                gray,
                None,
                fx=scale,
                fy=scale,
                interpolation=cv2.INTER_CUBIC
            )

            variants.append(enlarged)

    # Improve contrast
    clahe = cv2.createCLAHE(
        clipLimit=3.0,
        tileGridSize=(8, 8)
    )

    enhanced = clahe.apply(gray)

    variants.append(enhanced)

    # Adaptive threshold
    adaptive = cv2.adaptiveThreshold(
        enhanced,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        31,
        5
    )

    variants.append(adaptive)

    # OTSU threshold
    _, otsu = cv2.threshold(
        enhanced,
        0,
        255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU
    )

    variants.append(otsu)

    # Inverted image
    variants.append(
        cv2.bitwise_not(gray)
    )

    # Sharpen image
    blur = cv2.GaussianBlur(
        gray,
        (0, 0),
        1.2
    )

    sharpened = cv2.addWeighted(
        gray,
        1.7,
        blur,
        -0.7,
        0
    )

    variants.append(sharpened)

    # Remove duplicates
    unique = []
    seen = set()

    for item in variants:

        key = (
            item.shape,
            hashlib.md5(item.tobytes()).hexdigest()
        )

        if key not in seen:

            seen.add(key)
            unique.append(item)

    return unique


# ==========================================
# OPENCV QR DECODER
# ==========================================

def _decode_opencv_variants(image_variants):

    """Decode single and multiple QR codes using OpenCV."""

    detector = cv2.QRCodeDetector()

    found = []

    for image in image_variants:

        # Detect multiple QR codes
        try:

            result = detector.detectAndDecodeMulti(image)

            if result[0]:

                values = result[1]

                for value in values:

                    if value:
                        found.append(value)

        except Exception:
            pass

        # Detect individual QR code
        try:

            value, points, straight = (
                detector.detectAndDecode(image)
            )

            if value:
                found.append(value)

        except Exception:
            pass

    return found


# ==========================================
# MAIN QR DETECTION ENGINE
# ==========================================

def detect_qr_codes(image_path):

    """Detect QR codes using multiple methods and image variants."""

    image = cv2.imread(image_path)

    if image is None:

        raise ValueError(
            "The uploaded file is not a readable image."
        )

    decoded = []

    image_variants = _prepare_image_variants(image)

    # Create rotated image variants
    all_variants = []

    for variant in image_variants:

        all_variants.append(variant)

        all_variants.append(
            cv2.rotate(
                variant,
                cv2.ROTATE_90_CLOCKWISE
            )
        )

        all_variants.append(
            cv2.rotate(
                variant,
                cv2.ROTATE_180
            )
        )

        all_variants.append(
            cv2.rotate(
                variant,
                cv2.ROTATE_90_COUNTERCLOCKWISE
            )
        )

    # --------------------------------------
    # METHOD 1: PYZBAR / ZBAR
    # --------------------------------------

    if zbar_decode is not None:

        for variant in all_variants:

            try:

                objects = zbar_decode(variant)

                for obj in objects:

                    symbol_type = str(
                        getattr(obj, "type", "")
                    ).upper()

                    if symbol_type not in {
                        "QRCODE",
                        "QR CODE"
                    }:
                        continue

                    if obj.data:

                        decoded.append(
                            obj.data.decode(
                                "utf-8",
                                errors="replace"
                            )
                        )

            except Exception:
                continue

    # --------------------------------------
    # METHOD 2: OPENCV
    # --------------------------------------

    try:

        opencv_results = _decode_opencv_variants(
            all_variants
        )

        decoded.extend(opencv_results)

    except Exception:
        pass

    # --------------------------------------
    # REMOVE DUPLICATES
    # --------------------------------------

    unique_results = []

    seen = set()

    for item in decoded:

        item = item.strip()

        if item and item not in seen:

            seen.add(item)

            unique_results.append(item)

    return unique_results


# ==========================================
# URL DETECTION
# ==========================================

def is_url_like(value):

    value = value.strip()

    if value.lower().startswith(
        ("http://", "https://")
    ):

        return True

    if (
        " " in value
        or value.lower().startswith("upi://")
    ):

        return False

    candidate = (
        value.split("/")[0].split("?")[0]
    )

    return bool(
        re.match(
            r"^(localhost|(?:[a-z0-9-]+\.)+[a-z]{2,})(?::\d+)?$",
            candidate,
            re.I
        )
    )


# ==========================================
# CONTENT CLASSIFICATION
# ==========================================

def classify_content(content):

    value = (content or "").strip()

    lower = value.lower()

    if lower.startswith(("upi://", "upi:")):

        return "payment"

    if lower.startswith("wifi:"):

        return "wifi"

    if (
        lower.startswith("begin:vcard")
        or lower.startswith("begin:vcards")
    ):

        return "contact"

    if lower.startswith("mailto:"):

        return "email"

    if is_url_like(value):

        return "url"

    return "text"


# ==========================================
# URL EXTRACTION
# ==========================================

def extract_url(decoded_text):

    value = decoded_text.strip()

    if not value.lower().startswith(
        ("http://", "https://")
    ):

        value = "https://" + value

    parsed = urlparse(value)

    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
    ):

        return {
            "success": False,
            "url": value,
            "domain": None,
            "path": None,
            "error": "Invalid URL structure."
        }

    try:

        _ = parsed.port

    except ValueError:

        return {
            "success": False,
            "url": value,
            "domain": parsed.hostname,
            "path": parsed.path,
            "error": "Invalid port in URL."
        }

    return {
        "success": True,
        "url": value,
        "domain": parsed.hostname,
        "path": parsed.path or "/",
        "scheme": parsed.scheme,
        "uses_https": parsed.scheme == "https",
        "has_query": bool(parsed.query)
    }


# ==========================================
# URL RISK ANALYSIS
# ==========================================

def analyze_url_risk(url_analysis):

    score = 0

    indicators = []

    if not url_analysis or not url_analysis.get("success"):

        return 35, [
            "URL structure could not be validated."
        ]

    parsed = urlparse(url_analysis["url"])

    host = parsed.hostname or ""

    # HTTP security
    if parsed.scheme == "http":

        score += 20

        indicators.append(
            "The link uses HTTP instead of encrypted HTTPS."
        )

    # IP address detection
    try:

        ipaddress.ip_address(host)

        score += 25

        indicators.append(
            "The destination uses a raw IP address instead of a domain name."
        )

    except ValueError:
        pass

    # Embedded credentials
    if parsed.username or parsed.password:

        score += 30

        indicators.append(
            "The URL contains embedded username or password information."
        )

    # Punycode detection
    if "xn--" in host.lower():

        score += 15

        indicators.append(
            "The domain contains an internationalized/punycode label."
        )

    # Shortened URLs
    if host.lower() in URL_SHORTENERS:

        score += 15

        indicators.append(
            "The URL uses a known link-shortening domain."
        )

    # Suspicious keywords
    if any(
        term in (
            host + parsed.path + parsed.query
        ).lower()
        for term in SUSPICIOUS_TERMS
    ):

        score += 10

        indicators.append(
            "The URL contains suspicious account-verification or reward-related terms."
        )

    if not indicators:

        indicators.append(
            "No basic URL red flags were detected by the local checks."
        )

    return min(score, 100), indicators


# ==========================================
# UPI PAYMENT DATA EXTRACTION
# ==========================================

def parse_payment_data(decoded_text):

    parsed = urlparse(decoded_text)

    params = parse_qs(parsed.query)

    amount = params.get("am", [None])[0]

    try:

        amount_value = (
            float(amount)
            if amount not in (None, "")
            else None
        )

        amount_valid = (
            amount_value is None
            or amount_value >= 0
        )

    except (TypeError, ValueError):

        amount_value = None

        amount_valid = False

    return {

        "payee_address": params.get(
            "pa", [None]
        )[0],

        "payee_name": params.get(
            "pn", [None]
        )[0],

        "amount": amount,

        "currency": params.get(
            "cu", ["INR"]
        )[0],

        "amount_valid": amount_valid,

        "amount_value": amount_value
    }


# ==========================================
# UPI RISK ANALYSIS
# ==========================================

def analyze_payment_risk(payment):

    score = 10

    indicators = [

        "UPI payment payload identified. Verify recipient details before approving."

    ]

    payee = payment.get("payee_address") or ""

    amount = payment.get("amount_value")

    if not payee:

        score += 25

        indicators.append(
            "The UPI payee address is missing."
        )

    if not payment.get("amount_valid"):

        score += 25

        indicators.append(
            "The payment amount is invalid."
        )

    elif amount is not None and amount > 100000:

        score += 20

        indicators.append(
            "The requested amount is unusually high."
        )

    if any(
        word in payee.lower()
        for word in ("scam", "temp", "fraud")
    ):

        score += 35

        indicators.append(
            "The payee address contains a suspicious keyword."
        )

    return min(score, 100), indicators


# ==========================================
# WIFI QR EXTRACTION
# ==========================================

def parse_wifi_data(content):

    result = {

        "network_name": None,
        "password": None,
        "security": None,
        "hidden": None

    }

    if not content.upper().startswith("WIFI:"):

        return result

    data = content[5:]

    matches = re.findall(
        r'([A-Z]):((?:\\.|[^;])*)',
        data,
        re.I
    )

    fields = {}

    for key, value in matches:

        value = (
            value.replace(r"\;", ";")
            .replace(r"\,", ",")
            .replace(r"\:", ":")
            .replace(r"\\", "\\")
        )

        fields[key.upper()] = value

    result["network_name"] = fields.get("S")

    result["password"] = fields.get("P")

    result["security"] = fields.get("T")

    result["hidden"] = fields.get("H")

    return result


# ==========================================
# CONTACT QR EXTRACTION
# ==========================================

def parse_contact_data(content):

    data = {}

    for line in content.splitlines():

        if ":" not in line:
            continue

        key, value = line.split(":", 1)

        key = key.split(";")[0].upper()

        if key in {
            "FN", "N", "TEL", "EMAIL",
            "ORG", "TITLE", "URL"
        }:

            data[key] = value

    return data


# ==========================================
# EMAIL QR EXTRACTION
# ==========================================

def parse_email_data(content):

    parsed = urlparse(content)

    params = parse_qs(parsed.query)

    return {

        "email": parsed.path,

        "subject": params.get(
            "subject", [None]
        )[0],

        "body": params.get(
            "body", [None]
        )[0]

    }


# ==========================================
# RISK LEVEL
# ==========================================

def risk_level(score):

    if score <= 25:
        return "LOW"

    if score <= 50:
        return "MEDIUM"

    if score <= 75:
        return "HIGH"

    return "CRITICAL"


# ==========================================
# PAYLOAD ANALYSIS
# ==========================================

def analyze_payload(content):

    content_type = classify_content(content)

    url_analysis = None

    payment = None

    wifi = None

    contact = None

    email = None

    indicators = []

    # URL
    if content_type == "url":

        url_analysis = extract_url(content)

        score, indicators = analyze_url_risk(
            url_analysis
        )

    # UPI
    elif content_type == "payment":

        payment = parse_payment_data(content)

        score, indicators = analyze_payment_risk(
            payment
        )

    # Wi-Fi
    elif content_type == "wifi":

        wifi = parse_wifi_data(content)

        score = 0

        indicators = [
            "Wi-Fi configuration QR code detected. Review the network and avoid sharing credentials."
        ]

    # Contact
    elif content_type == "contact":

        contact = parse_contact_data(content)

        score = 0

        indicators = [
            "Contact information QR code detected. Verify the details before saving."
        ]

    # Email
    elif content_type == "email":

        email = parse_email_data(content)

        score = 0

        indicators = [
            "Email QR code detected. Verify the recipient before sending an email."
        ]

    # Normal text
    else:

        score = 0

        indicators = [
            "Text payload detected. Review the content before following instructions or sharing information."
        ]

    return {

        "qr_detected": True,

        "decoded_content": content,

        "content_type": content_type,

        "threat_score": score,

        "risk_level": risk_level(score),

        "indicators": indicators,

        "url_analysis": url_analysis,

        "payment": payment,

        "wifi": wifi,

        "contact": contact,

        "email": email,

        "disclaimer": (
            "Heuristic result only; this tool does not "
            "verify the destination online or guarantee safety."
        )

    }


# ==========================================
# ERROR HANDLER
# ==========================================

@app.errorhandler(413)
def file_too_large(error):

    return jsonify({

        "success": False,

        "error": (
            "File is too large. Maximum upload size is 5 MB."
        )

    }), 413


# ==========================================
# HOME PAGE
# ==========================================

@app.route("/")
def index():

    return render_template("index.html")


# ==========================================
# HEALTH CHECK
# ==========================================

@app.route("/api/health", methods=["GET"])
def health():

    return jsonify({

        "success": True,

        "service": "QR Intelligence System",

        "version": "3.0"

    })


# ==========================================
# QR ANALYSIS API
# ==========================================

@app.route("/api/analyze-qr", methods=["POST"])
def analyze_qr():

    temp_path = None

    try:

        # TEXT ANALYSIS
        if request.is_json:

            data = request.get_json(
                silent=True
            ) or {}

            raw_text = (
                data.get("raw_text") or ""
            ).strip()

            if not raw_text:

                return jsonify({

                    "success": False,

                    "error": (
                        "Please enter text, a URL, or a UPI payment string."
                    )

                }), 400

            decoded_contents = [raw_text]

        # IMAGE ANALYSIS
        elif "image_file" in request.files:

            uploaded = request.files["image_file"]

            if not uploaded or not uploaded.filename:

                return jsonify({

                    "success": False,

                    "error": "Please select an image file."

                }), 400

            if not allowed_file(uploaded.filename):

                return jsonify({

                    "success": False,

                    "error": (
                        "Unsupported file type. Use PNG, JPG, JPEG, WEBP, or BMP."
                    )

                }), 400

            safe_name = secure_filename(
                uploaded.filename
            )

            extension = (
                safe_name.rsplit(".", 1)[1].lower()
            )

            temp_path = os.path.join(
                UPLOAD_FOLDER,
                f"{uuid.uuid4().hex}.{extension}"
            )

            uploaded.save(temp_path)

            decoded_contents = detect_qr_codes(
                temp_path
            )

            if not decoded_contents:

                return jsonify({

                    "success": False,

                    "error": (
                        "No readable QR code was detected. "
                        "Try a clearer image or a different angle."
                    )

                }), 200

        else:

            return jsonify({

                "success": False,

                "error": (
                    "Unsupported request. Send JSON text or an image file."
                )

            }), 400

        # ANALYZE ALL DETECTED QR CODES

        results = [

            analyze_payload(content)

            for content in decoded_contents

        ]

        highest = max(

            (
                item["threat_score"]
                for item in results
            ),

            default=0

        )

        return jsonify({

            "success": True,

            "total_qrs_detected": len(results),

            "overall_threat_score": highest,

            "overall_risk_level": risk_level(highest),

            "qr_results": results

        }), 200

    except ValueError as exc:

        return jsonify({

            "success": False,

            "error": str(exc)

        }), 400

    except Exception:

        app.logger.exception(
            "QR analysis failed"
        )

        return jsonify({

            "success": False,

            "error": (
                "Analysis failed. Check the image and try again."
            )

        }), 500

    finally:

        if temp_path and os.path.exists(temp_path):

            try:

                os.remove(temp_path)

            except OSError:

                app.logger.warning(
                    "Could not remove temporary upload: %s",
                    temp_path
                )


# ==========================================
# RUN FLASK APPLICATION
# ==========================================

if __name__ == "__main__":

    print("=" * 50)

    print("QR INTELLIGENCE SYSTEM")

    print("Version: 3.0")

    print("Multiple QR Detection Enabled")

    print("Open: http://127.0.0.1:5000")

    print("=" * 50)

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=False
    )
