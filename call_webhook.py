from flask import Flask, request, send_file, Response
import json
import os
import requests
import threading
from pathlib import Path
from urllib.parse import quote, unquote

app = Flask(__name__)

APP_DIR = Path(__file__).parent
CALL_STATE_FILE = APP_DIR / "call_state.json"
TYPED_AUDIO_FILE = APP_DIR / "typed_message.mp3"

WEBHOOK_BASE_URL = "https://profound-vibrancy-production-48fe.up.railway.app"
SIGNALWIRE_NUMBER = "+13183468404"
KATHY_PHONE_NUMBER = "+13184262462"

CONFERENCE_NAME = "kathy_voice_room"

SIGNALWIRE_PROJECT_ID = "547b4293-fd73-480e-809c-85af3ac21004"
SIGNALWIRE_API_TOKEN = "PT726ab6df92adaa8abb79de7e9940748bb77adb0fdc225ecf"
SIGNALWIRE_SPACE_URL = "myvoiceaid.signalwire.com"

# Resend email settings
RESEND_API_KEY = os.environ.get("RESEND_API_KEY")
EMAIL_TO = os.environ.get("EMAIL_TO", "highvalleyai@gmail.com")
EMAIL_FROM = os.environ.get("EMAIL_FROM", "onboarding@resend.dev")


def conference_xml():
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Dial>
        <Conference
            startConferenceOnEnter="true"
            endConferenceOnExit="true"
            waitUrl=""
            beep="false">
            {CONFERENCE_NAME}
        </Conference>
    </Dial>
</Response>"""


def send_sms_email(from_number, to_number, body):
    if not RESEND_API_KEY:
        print("!!! Missing RESEND_API_KEY env var")
        return False

    payload = {
        "from": f"Kathy SMS <{EMAIL_FROM}>",
        "to": [EMAIL_TO],
        "subject": "New text received on Kathy app number",
        "text": f"""Kathy's app number received a text.

From: {from_number}
To: {to_number}

Message:
{body}
"""
    }

    try:
        response = requests.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {RESEND_API_KEY}",
                "Content-Type": "application/json"
            },
            json=payload,
            timeout=15
        )

        print("Resend response:", response.status_code, response.text)

        if response.status_code >= 400:
            print("!!! Resend email failed")
            return False

        print(">>> SMS email sent via Resend")
        return True

    except Exception as e:
        print("!!! Resend email exception:", str(e))
        return False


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
            "active_call_sid": None,
            "kathy_call_sid": None,
            "caller_number": None,
            "status": "none"
        }


def create_signalwire_call(to_number, join_url, status_callback=True):
    if not SIGNALWIRE_PROJECT_ID or not SIGNALWIRE_API_TOKEN or not SIGNALWIRE_SPACE_URL:
        print("!!! Missing SignalWire env vars")
        return None

    url = f"https://{SIGNALWIRE_SPACE_URL}/api/laml/2010-04-01/Accounts/{SIGNALWIRE_PROJECT_ID}/Calls.json"

    payload = {
        "To": to_number,
        "From": SIGNALWIRE_NUMBER,
        "Url": join_url,
        "Method": "GET"
    }

    if status_callback:
        payload["StatusCallback"] = f"{WEBHOOK_BASE_URL}/call-status"
        payload["StatusCallbackMethod"] = "POST"

    try:
        response = requests.post(
            url,
            data=payload,
            auth=(SIGNALWIRE_PROJECT_ID, SIGNALWIRE_API_TOKEN),
            timeout=15
        )

        print("SignalWire response:", response.status_code, response.text)

        if response.status_code >= 400:
            return None

        try:
            return response.json().get("sid") or response.json().get("Sid")
        except Exception:
            return None

    except Exception as e:
        print("!!! SignalWire create call exception:", str(e))
        return None


def call_kathy_into_conference():
    print(">>> CALLING KATHY INTO CONFERENCE")
    return create_signalwire_call(
        KATHY_PHONE_NUMBER,
        f"{WEBHOOK_BASE_URL}/kathy-join-conference"
    )


def call_other_party_into_conference(to_number):
    print(">>> CALLING OTHER PARTY INTO CONFERENCE:", to_number)
    return create_signalwire_call(
        to_number,
        f"{WEBHOOK_BASE_URL}/external-join-conference"
    )


@app.route("/incoming-sms", methods=["GET", "POST"])
def incoming_sms():
    print(">>> INCOMING SMS HIT")
    print("METHOD:", request.method)
    print("ARGS:", dict(request.args))
    print("FORM:", dict(request.form))

    from_number = request.values.get("From", "")
    to_number = request.values.get("To", "")
    body = request.values.get("Body", "")

    print("SMS From:", from_number)
    print("SMS To:", to_number)
    print("SMS Body:", body)

    threading.Thread(
        target=send_sms_email,
        args=(from_number, to_number, body),
        daemon=True
    ).start()

    return Response("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<Response></Response>", mimetype="text/xml")


@app.route("/start-outbound-call", methods=["POST"])
def start_outbound_call():
    """
    New outbound flow:
    1. Call Kathy first.
    2. When she answers, /outbound-kathy-answered calls the other party.
    3. Both join the same conference.
    """
    print(">>> START OUTBOUND CALL HIT")
    print("FORM:", dict(request.form))

    to_number = request.values.get("to_number") or request.values.get("To") or request.values.get("caller_number")

    if not to_number:
        return {"error": "Missing to_number"}, 400

    encoded_target = quote(to_number, safe="")
    kathy_join_url = f"{WEBHOOK_BASE_URL}/outbound-kathy-answered?target={encoded_target}"

    kathy_call_sid = create_signalwire_call(KATHY_PHONE_NUMBER, kathy_join_url)

    save_call_state({
        "in_call": True,
        "active_call_sid": None,
        "kathy_call_sid": kathy_call_sid,
        "caller_number": to_number,
        "status": "calling_kathy_first"
    })

    if not kathy_call_sid:
        return {"error": "Could not call Kathy"}, 500

    return {
        "status": "calling_kathy_first",
        "kathy_call_sid": kathy_call_sid,
        "target_number": to_number
    }, 200


@app.route("/outbound-kathy-answered", methods=["GET", "POST"])
def outbound_kathy_answered():
    print(">>> OUTBOUND KATHY ANSWERED HIT")
    print("METHOD:", request.method)
    print("ARGS:", dict(request.args))
    print("FORM:", dict(request.form))

    target_number = unquote(request.values.get("target", ""))
    kathy_call_sid = request.values.get("CallSid") or request.values.get("Sid")

    target_call_sid = None
    if target_number:
        target_call_sid = call_other_party_into_conference(target_number)

    current_state = load_call_state()
    save_call_state({
        **current_state,
        "in_call": True,
        "active_call_sid": target_call_sid,
        "kathy_call_sid": kathy_call_sid or current_state.get("kathy_call_sid"),
        "caller_number": target_number or current_state.get("caller_number"),
        "status": "conference"
    })

    return Response(conference_xml(), mimetype="text/xml")


@app.route("/external-join-conference", methods=["GET", "POST"])
def external_join_conference():
    print(">>> EXTERNAL JOIN CONFERENCE HIT")
    print("METHOD:", request.method)
    print("ARGS:", dict(request.args))
    print("FORM:", dict(request.form))

    return Response(conference_xml(), mimetype="text/xml")


@app.route("/start-kathy-leg", methods=["GET", "POST"])
def start_kathy_leg():
    print(">>> START KATHY LEG HIT")
    print("METHOD:", request.method)
    print("ARGS:", dict(request.args))
    print("FORM:", dict(request.form))

    kathy_call_sid = call_kathy_into_conference()
    current_state = load_call_state()

    save_call_state({
        **current_state,
        "in_call": True,
        "kathy_call_sid": kathy_call_sid,
        "status": "conference"
    })

    if not kathy_call_sid:
        return "Could not start Kathy leg", 500

    return "OK", 200


@app.route("/incoming-call", methods=["GET", "POST"])
def incoming_call():
    print(">>> INCOMING CALL HIT")
    print("METHOD:", request.method)
    print("ARGS:", dict(request.args))
    print("FORM:", dict(request.form))

    call_sid = (
        request.values.get("CallSid")
        or request.values.get("call_sid")
        or request.values.get("callsid")
        or request.values.get("Sid")
        or request.values.get("sid")
    )

    caller_number = (
        request.values.get("From")
        or request.values.get("from")
        or request.values.get("Caller")
        or request.values.get("caller")
    )

    kathy_call_sid = call_kathy_into_conference()

    save_call_state({
        "in_call": True,
        "active_call_sid": call_sid,
        "kathy_call_sid": kathy_call_sid,
        "caller_number": caller_number,
        "status": "conference"
    })

    return Response(conference_xml(), mimetype="text/xml")


@app.route("/kathy-join-conference", methods=["GET", "POST"])
def kathy_join_conference():
    print(">>> KATHY JOIN CONFERENCE HIT")
    print("METHOD:", request.method)
    print("ARGS:", dict(request.args))
    print("FORM:", dict(request.form))

    return Response(conference_xml(), mimetype="text/xml")


@app.route("/upload-typed-audio", methods=["POST"])
def upload_typed_audio():
    print(">>> UPLOAD TYPED AUDIO HIT")

    audio_bytes = request.get_data()

    if not audio_bytes:
        return "No audio received", 400

    with open(TYPED_AUDIO_FILE, "wb") as f:
        f.write(audio_bytes)

    return "OK", 200


@app.route("/typed-message-cxml", methods=["GET", "POST"])
def typed_message_cxml():
    print(">>> TYPED MESSAGE CXML HIT")

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Play>{WEBHOOK_BASE_URL}/typed-message-audio</Play>
    <Redirect method="GET">{WEBHOOK_BASE_URL}/external-join-conference</Redirect>
</Response>"""

    return Response(xml, mimetype="text/xml")


@app.route("/typed-message-audio", methods=["GET"])
def typed_message_audio():
    print(">>> TYPED MESSAGE AUDIO HIT")

    if not TYPED_AUDIO_FILE.exists():
        return "Typed audio file not found", 404

    return send_file(
        TYPED_AUDIO_FILE,
        mimetype="audio/mpeg"
    )


@app.route("/call-status", methods=["GET", "POST"])
def call_status():
    print(">>> CALL STATUS HIT")
    print("METHOD:", request.method)
    print("ARGS:", dict(request.args))
    print("FORM:", dict(request.form))

    call_status_value = (
        request.values.get("CallStatus")
        or request.values.get("call_status")
        or request.values.get("callstatus")
        or request.values.get("DialCallStatus")
    )

    if call_status_value in ["completed", "failed", "busy", "no-answer", "canceled"]:
        current_state = load_call_state()
        save_call_state({
            **current_state,
            "in_call": False,
            "active_call_sid": None,
            "kathy_call_sid": None,
            "status": call_status_value
        })

    return "OK", 200


@app.route("/set-call-state", methods=["POST"])
def set_call_state():
    print(">>> SET CALL STATE HIT")
    print("FORM:", dict(request.form))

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

    return "OK", 200


@app.route("/call-state", methods=["GET"])
def get_call_state():
    return load_call_state(), 200


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000))
    )
