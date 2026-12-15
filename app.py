from flask import Flask, jsonify, request
from flask_cors import CORS
import os
import threading
import time
import requests
import uuid
import base64

app = Flask(__name__)

raw_origins = os.environ.get("CORS_ORIGINS", "*").strip()
cors_origins = "*" if raw_origins == "*" else [o.strip() for o in raw_origins.split(",") if o.strip()]
CORS(app, resources={r"/api/*": {"origins": cors_origins}})

SESSION_TTL_SECONDS = 600  # 10 minutes
REQUEST_TIMEOUT_SECONDS = 15

gstSessions = {}
sessions_lock = threading.Lock()


def _cleanup_expired_sessions():
    now = time.time()
    with sessions_lock:
        expired = [
            sid for sid, data in gstSessions.items()
            if now - data.get("created_at", 0) > SESSION_TTL_SECONDS
        ]
        for sid in expired:
            gstSessions.pop(sid, None)


@app.route("/", methods=["GET"])
def index():
    return jsonify({
        "status": "ok",
        "service": "GST Verification API",
        "endpoints": {
            "health": "GET /health",
            "getCaptcha": "GET /api/v1/getCaptcha",
            "getGSTDetails": "POST /api/v1/getGSTDetails",
        },
    }), 200


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"}), 200


@app.route("/api/v1/getCaptcha", methods=["GET"])
def getCaptcha():
    try:
        _cleanup_expired_sessions()
        captcha = "https://services.gst.gov.in/services/captcha"
        session = requests.Session()
        id = str(uuid.uuid4())

        session.get(
            "https://services.gst.gov.in/services/searchtp",
            timeout=REQUEST_TIMEOUT_SECONDS,
        )

        captchaResponse = session.get(captcha, timeout=REQUEST_TIMEOUT_SECONDS)
        captchaBase64 = base64.b64encode(captchaResponse.content).decode("utf-8")

        with sessions_lock:
            gstSessions[id] = {
                "session": session,
                "created_at": time.time(),
            }

        json_response = {
            "sessionId": id,
            "image": "data:image/png;base64," + captchaBase64,
        }

        return jsonify(json_response)

    except Exception as e:
        print(e)
        return jsonify({"error": "Error in fetching captcha"}), 500


@app.route("/api/v1/getGSTDetails", methods=["POST"])
def getGSTDetails():
    try:
        _cleanup_expired_sessions()
        payload = request.get_json(silent=True) or {}
        sessionId = payload.get("sessionId")
        GSTIN = payload.get("GSTIN")
        captcha = payload.get("captcha")

        if not sessionId or not GSTIN or not captcha:
            return jsonify({"error": "sessionId, GSTIN, and captcha are required"}), 400

        with sessions_lock:
            user = gstSessions.pop(sessionId, None)
        if not user or user.get("session") is None:
            return jsonify({"error": "Invalid or expired session id"}), 400

        session = user["session"]

        gstData = {
            "gstin": GSTIN,
            "captcha": captcha,
        }

        response = session.post(
            "https://services.gst.gov.in/services/api/search/taxpayerDetails",
            json=gstData,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )

        return jsonify(response.json())

    except Exception as e:
        print(e)
        return jsonify({"error": "Error in fetching GST Details"}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5001))
    app.run(host="0.0.0.0", port=port)
