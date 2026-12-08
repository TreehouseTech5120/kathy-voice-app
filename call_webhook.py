from flask import Flask, request, send_file, Response
import hmac
from io import BytesIO
import json
import os
import requests
import secrets
from threading import Lock, Timer
from time import monotonic
from pathlib import Path

app = Flask(__name__)

APP_DIR = Path(__file__).parent
CALL_STATE_FILE = APP_DIR / "call_state.json"
TYPED_AUDIO_FILE = APP_DIR / "typed_message.mp3"

WEBHOOK_BASE_URL = "https://profound-vibrancy-production-48fe.up.railway.app"
SIGNALWIRE_NUMBER = "+13183468404"
KATHY_PHONE_NUMBER = "+13184658893"

CONFERENCE_NAME = "kathy_voice_room"

SIGNALWIRE_PROJECT_ID = "547b4293-fd73-480e-809c-85af3ac21004"
SIGNALWIRE_API_TOKEN = "PT726ab6df92adaa8abb79de7e9940748bb77adb0fdc225ecf"
SIGNALWIRE_SPACE_URL = "myvoiceaid.signalwire.com"

COMPLETED_STATUSES = {"completed", "failed", "busy", "no-answer", "canceled"}


def log(message):
    print(f">>> {message}", flush=True)


def conference_xml():
    # Keep this boring/default on purpose. No waitUrl edits, no muting, no experiments.
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Dial>
        <Conference
            startConferenceOnEnter="true"
            endConferenceOnExit="true">
            {CONFERENCE_NAME}
        </Conference>
    </Dial>
</Response>'''


def save_call_state(data):
    with open(CALL_STATE_FILE, "w") as f:
        json.dump(data, f)


def load_call_state():
    try:
        with open(CALL_STATE_FILE, "r") as f:
            return json.load(f)
    except Exception:
        return {
            "in_call": False,
            "active_call_sid": None,      # the person Kathy is trying to talk to
            "kathy_call_sid": None,       # Kathy's listening phone leg
            "caller_number": None,
            "status": "none"
        }


def call_kathy_into_conference():
    log("CALLING KATHY INTO CONFERENCE")

    url = f"https://{SIGNALWIRE_SPACE_URL}/api/laml/2010-04-01/Accounts/{SIGNALWIRE_PROJECT_ID}/Calls.json"

    payload = {
        "To": KATHY_PHONE_NUMBER,
        "From": SIGNALWIRE_NUMBER,
        "Url": f"{WEBHOOK_BASE_URL}/kathy-join-conference",
        "Method": "GET",
        "StatusCallback": f"{WEBHOOK_BASE_URL}/call-status",
        "StatusCallbackMethod": "POST"
    }

    try:
        response = requests.post(
            url,
            data=payload,
            auth=(SIGNALWIRE_PROJECT_ID, SIGNALWIRE_API_TOKEN),
            timeout=15
        )

        print("SignalWire Kathy response:", response.status_code, response.text, flush=True)

        if response.status_code >= 400:
            return None

        data = response.json()
        return data.get("sid") or data.get("Sid")

    except Exception as e:
        print("!!! SignalWire Kathy exception:", str(e), flush=True)
        return None


@app.route("/incoming-call", methods=["GET", "POST"])
def incoming_call():
    log("INCOMING CALL HIT")
    print("METHOD:", request.method, flush=True)
    print("ARGS:", dict(request.args), flush=True)
    print("FORM:", dict(request.form), flush=True)

    call_sid = request.values.get("CallSid") or request.values.get("Sid") or request.values.get("sid")
    caller_number = request.values.get("From") or request.values.get("Caller") or "Unknown Caller"

    kathy_call_sid = call_kathy_into_conference()

    save_call_state({
        "in_call": True,
        "active_call_sid": call_sid,
        "kathy_call_sid": kathy_call_sid,
        "caller_number": caller_number,
        "status": "conference"
    })

    print("STATE SAVED inbound:", load_call_state(), flush=True)
    return Response(conference_xml(), mimetype="text/xml")


@app.route("/start-kathy-leg", methods=["GET", "POST"])
def start_kathy_leg():
    log("START KATHY LEG HIT")
    print("METHOD:", request.method, flush=True)
    print("ARGS:", dict(request.args), flush=True)
    print("FORM:", dict(request.form), flush=True)

    current_state = load_call_state()
    kathy_call_sid = call_kathy_into_conference()

    save_call_state({
        **current_state,
        "in_call": True,
        "kathy_call_sid": kathy_call_sid,
        "status": "conference"
    })

    print("STATE SAVED start-kathy-leg:", load_call_state(), flush=True)

    if not kathy_call_sid:
        return "Could not start Kathy leg", 500

    return "OK", 200


@app.route("/kathy-join-conference", methods=["GET", "POST"])
def kathy_join_conference():
    log("KATHY JOIN CONFERENCE HIT")
    print("METHOD:", request.method, flush=True)
    print("ARGS:", dict(request.args), flush=True)
    print("FORM:", dict(request.form), flush=True)

    return Response(conference_xml(), mimetype="text/xml")


# This webhook runs in one process. Keep short-lived conference clips in memory.
CONFERENCE_AUDIO_TTL = 300
MAX_AUDIO_BYTES = 1024 * 1024
MAX_ACTIVE_CLIPS = 32
conference_clips = {}
conference_clips_lock = Lock()


def discard_conference_clip(clip_id):
    with conference_clips_lock:
        conference_clips.pop(clip_id, None)


@app.route("/conference-audio", methods=["POST"])
def upload_conference_audio():
    upload_key = os.environ.get("TYPED_AUDIO_UPLOAD_KEY")
    provided_key = request.headers.get("X-Audio-Upload-Key", "")
    if not upload_key:
        return "Audio uploads are not configured", 503
    if not hmac.compare_digest(upload_key.encode(), provided_key.encode()):
        return "Unauthorized", 401
    if request.mimetype != "audio/mpeg":
        return "Expected MP3 audio", 415

    audio = request.stream.read(MAX_AUDIO_BYTES + 1)
    if len(audio) > MAX_AUDIO_BYTES:
        return "Audio clip too large", 413
    if not audio:
        return "No audio received", 400

    clip_id = secrets.token_urlsafe(24)
    with conference_clips_lock:
        if len(conference_clips) >= MAX_ACTIVE_CLIPS:
            return "Too many active clips", 429
        conference_clips[clip_id] = (monotonic() + CONFERENCE_AUDIO_TTL, audio)

    expiry = Timer(CONFERENCE_AUDIO_TTL, discard_conference_clip, args=(clip_id,))
    expiry.daemon = True
    expiry.start()
    return {"clip_id": clip_id}, 201


@app.route("/conference-audio/<clip_id>.mp3", methods=["GET"])
@app.route("/conference-audio/<clip_id>", methods=["GET"])
def get_conference_audio(clip_id):
    with conference_clips_lock:
        clip = conference_clips.get(clip_id)
    if clip is None or monotonic() >= clip[0]:
        return "Audio clip not found", 404
    log(f"Conference audio {request.method} ({len(clip[1])} bytes)")
    response = send_file(
        BytesIO(clip[1]),
        mimetype="audio/mpeg",
        download_name="typed-reply.mp3",
        conditional=True,
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/upload-typed-audio", methods=["POST"])
def upload_typed_audio():
    log("UPLOAD TYPED AUDIO HIT")

    audio_bytes = request.get_data()

    if not audio_bytes:
        return "No audio received", 400

    with open(TYPED_AUDIO_FILE, "wb") as f:
        f.write(audio_bytes)

    return "OK", 200


@app.route("/typed-message-cxml", methods=["GET", "POST"])
def typed_message_cxml():
    log("TYPED MESSAGE CXML HIT")

    xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Play>{WEBHOOK_BASE_URL}/typed-message-audio</Play>
    <Redirect method="GET">{WEBHOOK_BASE_URL}/kathy-join-conference</Redirect>
</Response>'''

    return Response(xml, mimetype="text/xml")


@app.route("/typed-message-audio", methods=["GET"])
def typed_message_audio():
    log("TYPED MESSAGE AUDIO HIT")

    if not TYPED_AUDIO_FILE.exists():
        return "Typed audio file not found", 404

    return send_file(TYPED_AUDIO_FILE, mimetype="audio/mpeg")


@app.route("/call-status", methods=["GET", "POST"])
def call_status():
    log("CALL STATUS HIT")
    print("METHOD:", request.method, flush=True)
    print("ARGS:", dict(request.args), flush=True)
    print("FORM:", dict(request.form), flush=True)

    call_sid = request.values.get("CallSid") or request.values.get("Sid") or request.values.get("sid")
    call_status_value = (
        request.values.get("CallStatus")
        or request.values.get("call_status")
        or request.values.get("callstatus")
        or request.values.get("DialCallStatus")
    )

    current_state = load_call_state()

    # If the Streamlit app manually posts CallStatus=completed with no CallSid, end everything.
    if call_status_value in COMPLETED_STATUSES and not call_sid:
        save_call_state({
            **current_state,
            "in_call": False,
            "active_call_sid": None,
            "kathy_call_sid": None,
            "status": call_status_value
        })
        print("STATE SAVED manual/end:", load_call_state(), flush=True)
        return "OK", 200

    # Only end the whole session when the external/primary leg ends.
    # Do NOT let Kathy's voicemail/busy/completed callback erase the active call state.
    if call_status_value in COMPLETED_STATUSES:
        if call_sid and call_sid == current_state.get("active_call_sid"):
            save_call_state({
                **current_state,
                "in_call": False,
                "active_call_sid": None,
                "kathy_call_sid": None,
                "status": call_status_value
            })
            print("STATE SAVED active leg completed:", load_call_state(), flush=True)
        elif call_sid and call_sid == current_state.get("kathy_call_sid"):
            save_call_state({
                **current_state,
                "kathy_call_sid": None,
                "status": f"kathy_leg_{call_status_value}"
            })
            print("STATE SAVED Kathy leg ended only:", load_call_state(), flush=True)
        else:
            print("Status callback for unrelated/old CallSid ignored:", call_sid, call_status_value, flush=True)

    return "OK", 200


@app.route("/set-call-state", methods=["POST"])
def set_call_state():
    log("SET CALL STATE HIT")
    print("FORM:", dict(request.form), flush=True)

    call_sid = request.values.get("call_sid")
    caller_number = request.values.get("caller_number")

    current_state = load_call_state()
    save_call_state({
        **current_state,
        "in_call": True,
        "active_call_sid": call_sid,
        "caller_number": caller_number,
        "status": "manual"
    })

    print("STATE SAVED set-call-state:", load_call_state(), flush=True)
    return "OK", 200


@app.route("/call-state", methods=["GET"])
def get_call_state():
    return load_call_state(), 200


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000))
    )
