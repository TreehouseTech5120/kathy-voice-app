import base64
import requests
import streamlit as st
import time
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree
import os

from streamlit_autorefresh import st_autorefresh
from requests.auth import HTTPBasicAuth
from elevenlabs.client import ElevenLabs
from elevenlabs.core.api_error import ApiError

APP_DIR = Path(__file__).parent
TYPED_AUDIO_FILE = APP_DIR / "typed_message.mp3"

WEBHOOK_BASE_URL = "https://profound-vibrancy-production-48fe.up.railway.app"

SIGNALWIRE_SPACE = "myvoiceaid"
SIGNALWIRE_PROJECT_ID = "547b4293-fd73-480e-809c-85af3ac21004"
SIGNALWIRE_API_TOKEN = "PT726ab6df92adaa8abb79de7e9940748bb77adb0fdc225ecf"
SIGNALWIRE_FROM_NUMBER = "+13183468404"

SIGNALWIRE_BASE_URL = (
    f"https://{SIGNALWIRE_SPACE}.signalwire.com/api/laml/2010-04-01/"
    f"Accounts/{SIGNALWIRE_PROJECT_ID}"
)

VOICE_ID = "Z6M3ubAywLVnfDsgdx17"
ELEVENLABS_API_KEY = os.environ["ELEVENLABS_API_KEY"]
client = ElevenLabs(api_key=ELEVENLABS_API_KEY)

contacts = {
    "Barbara": "+13184263882",
    "Greg": "+12082469929",
    "Becky": "+1XXXXXXXXXX",
    "Alicia": "+1XXXXXXXXXX",
}

favorites = [
    "Hello this is Kathy",
    "Please be patient",
    "Just a Sec",
    "I'll find out and let you know",
    "I love you",
    "Yes",
    "No",
    "Sounds Good"
]

favorite_laml_urls = {
    "Sounds Good": "https://myvoiceaid.signalwire.com/laml-bins/7b6470b0-9a15-445f-a58a-5add02879cbb",
    "I'll find out and let you know": "https://myvoiceaid.signalwire.com/laml-bins/b94c7312-9aa6-4a52-a549-918fde3e99b3",
    "Just a Sec": "https://myvoiceaid.signalwire.com/laml-bins/b946d5e4-6b1e-4d6c-8890-f996dac62ec5",
    "Yes": "https://myvoiceaid.signalwire.com/laml-bins/a368e8f1-10c4-4bb0-8de1-42d8725f2439",
    "No": "https://myvoiceaid.signalwire.com/laml-bins/02e864eb-0e76-42a8-a725-14b723b5e78f",
    "I love you": "https://myvoiceaid.signalwire.com/laml-bins/19e9cf92-5e2e-437c-b803-bee209fbd002",
    "Hello this is Kathy": "https://myvoiceaid.signalwire.com/laml-bins/ea131563-0bdc-439f-8850-67c7882536cd",
    "Please be patient": "https://myvoiceaid.signalwire.com/laml-bins/88b4a2b5-d946-4ade-a8ae-31d1af70ad38",
}

categories = {
    "Basic": ["Yes", "No", "I need help", "Give me a minute"],
    "Feelings": ["I'm okay", "I'm tired", "I'm frustrated"],
    "Family": ["I love you", "Thank you", "Come here please"],
    "Needs": ["Water please", "Bathroom please", "Please adjust me"]
}


def init_state():
    defaults = {
        "in_call": False,
        "active_call_sid": "",
        "current_contact": "",
        "last_spoken": "",
        "mode": "in_person",
        "text_box_counter": 0,
        "call_start_in_progress": False,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def check_for_active_webhook_call():
    try:
        response = requests.get(f"{WEBHOOK_BASE_URL}/call-state", timeout=5)
        if response.status_code != 200:
            return

        data = response.json()
        if data.get("in_call") and data.get("active_call_sid"):
            st.session_state.in_call = True
            st.session_state.active_call_sid = data.get("active_call_sid", "")
            st.session_state.current_contact = data.get("caller_number", "Unknown Caller")
            st.session_state.mode = "call"
        elif not data.get("in_call"):
            st.session_state.in_call = False
            st.session_state.active_call_sid = ""
            st.session_state.current_contact = ""
            st.session_state.mode = "in_person"
    except Exception:
        return


def generate_audio(text):
    audio = client.text_to_speech.convert(
        voice_id=VOICE_ID,
        model_id="eleven_multilingual_v2",
        text=text,
        output_format="mp3_44100_128",
        voice_settings={
            "stability": 0.7,
            "similarity_boost": 0.75,
            "style": 0.0,
            "use_speaker_boost": True,
            "speed": 1.15,
        }
    )
    return b"".join(audio)


@st.cache_data
def generate_audio_cached(text):
    return generate_audio(text)


def play_audio(audio_bytes):
    audio_base64 = base64.b64encode(audio_bytes).decode()
    player_id = int(time.time() * 1000)
    st.markdown(
        f"""
        <audio id="audio_{player_id}" autoplay>
            <source src="data:audio/mp3;base64,{audio_base64}#t={player_id}" type="audio/mp3">
        </audio>
        """,
        unsafe_allow_html=True
    )


def speak_text(text):
    st.session_state.last_spoken = text
    audio_bytes = generate_audio_cached(text)
    play_audio(audio_bytes)


def start_signalwire_call(to_number):
    url = f"{SIGNALWIRE_BASE_URL}/Calls.json"

    payload = {
        "From": SIGNALWIRE_FROM_NUMBER,
        "To": to_number,
        "Url": f"{WEBHOOK_BASE_URL}/kathy-join-conference",
        "Method": "GET",
        "StatusCallback": f"{WEBHOOK_BASE_URL}/call-status",
        "StatusCallbackMethod": "POST",
    }

    response = requests.post(
        url,
        data=payload,
        auth=HTTPBasicAuth(SIGNALWIRE_PROJECT_ID, SIGNALWIRE_API_TOKEN),
        timeout=15,
    )

    if response.status_code not in [200, 201]:
        st.error(f"SignalWire call error: {response.status_code} {response.text}")
        return None

    data = response.json()
    return data.get("sid") or data.get("Sid") or data.get("call_sid") or data.get("id")


def set_remote_call_state(call_sid, phone_number_to_call):
    requests.post(
        f"{WEBHOOK_BASE_URL}/set-call-state",
        data={
            "call_sid": call_sid,
            "caller_number": phone_number_to_call,
        },
        timeout=10,
    )


def start_kathy_listening_leg():
    # Outbound calls require a second phone leg to Kathy's real cell so she can hear.
    # This is deliberately called AFTER the recipient SID has been saved as active_call_sid.
    response = requests.get(f"{WEBHOOK_BASE_URL}/start-kathy-leg", timeout=15)
    if response.status_code != 200:
        st.warning(f"Kathy listening leg did not start: {response.status_code} {response.text}")


def play_audio_in_conference(get_audio_url):
    active_call_sid = st.session_state.active_call_sid
    if not active_call_sid:
        st.warning("No active call yet.")
        return

    auth = HTTPBasicAuth(SIGNALWIRE_PROJECT_ID, SIGNALWIRE_API_TOKEN)
    room_name = "kathy_voice_room"

    try:
        response = requests.get(
            f"{SIGNALWIRE_BASE_URL}/Conferences.json",
            params={"FriendlyName": room_name, "Status": "in-progress"},
            auth=auth,
            timeout=8,
        )
        response.raise_for_status()
        rooms = [
            room for room in response.json()["conferences"]
            if room["friendly_name"] == room_name and room["status"] == "in-progress"
        ]
        if len(rooms) != 1:
            st.warning("Wait until both phones are connected, then try the preset again.")
            return

        conference_url = f"{SIGNALWIRE_BASE_URL}/Conferences/{rooms[0]['sid']}"
        response = requests.get(f"{conference_url}/Participants.json", auth=auth, timeout=8)
        response.raise_for_status()
        participants = {person["call_sid"] for person in response.json()["participants"]}
        if len(participants) != 2 or active_call_sid not in participants:
            st.warning("Wait until both phones are connected, then try the preset again.")
            return

        audio_url = get_audio_url()
        audio_address = urlsplit(audio_url)
        if audio_address.scheme != "https" or not audio_address.hostname:
            st.error("No usable audio URL was returned.")
            return

        response = requests.post(
            f"{conference_url}.json",
            data={"AnnounceUrl": audio_url, "AnnounceMethod": "GET"},
            auth=auth,
            timeout=8,
        )
        response.raise_for_status()
    except ApiError:
        st.error("ElevenLabs could not generate this message.")
    except requests.HTTPError as error:
        st.error(f"Audio playback request failed (HTTP {error.response.status_code}).")
    except requests.RequestException:
        st.error("Could not confirm audio playback. Listen before trying again.")
    except (ElementTree.ParseError, KeyError, TypeError, ValueError):
        st.error("Could not read the audio or conference details.")
    else:
        st.success("SignalWire accepted the playback request.")


def play_preset_in_conference(preset_url):
    def get_audio_url():
        # Read the audio URL from the preset and leave its call redirect unused.
        response = requests.get(preset_url, timeout=8)
        response.raise_for_status()
        play_elements = ElementTree.fromstring(response.content).findall("Play")
        return (play_elements[0].text or "").strip() if len(play_elements) == 1 else ""

    play_audio_in_conference(get_audio_url)


def play_typed_text_on_active_call(text):
    upload_key = os.environ.get("TYPED_AUDIO_UPLOAD_KEY")
    if not upload_key:
        st.error("Typed call playback is missing its Railway upload key.")
        return

    def get_audio_url():
        # Generate live replies without keeping their text in Streamlit's shared cache.
        audio_bytes = generate_audio(text)
        response = requests.post(
            f"{WEBHOOK_BASE_URL}/conference-audio",
            data=audio_bytes,
            headers={"Content-Type": "audio/mpeg", "X-Audio-Upload-Key": upload_key},
            timeout=15,
            allow_redirects=False,
        )
        response.raise_for_status()
        return f"{WEBHOOK_BASE_URL}/conference-audio/{response.json()['clip_id']}.mp3"

    play_audio_in_conference(get_audio_url)


def clear_call_state():
    if st.session_state.active_call_sid:
        url = f"{SIGNALWIRE_BASE_URL}/Calls/{st.session_state.active_call_sid}.json"
        requests.post(
            url,
            data={"Status": "completed"},
            auth=HTTPBasicAuth(SIGNALWIRE_PROJECT_ID, SIGNALWIRE_API_TOKEN),
            timeout=10,
        )

    requests.post(f"{WEBHOOK_BASE_URL}/call-status", data={"CallStatus": "completed"}, timeout=10)

    st.session_state.in_call = False
    st.session_state.active_call_sid = ""
    st.session_state.current_contact = ""
    st.session_state.mode = "in_person"
    st.session_state.call_start_in_progress = False


# ----------------------------
# UI
# ----------------------------

init_state()

st.html("""
<style>
    #MainMenu, footer, header[data-testid="stHeader"] {
        visibility: hidden;
    }

    [data-testid="stMainBlockContainer"] {
        padding-top: 1.25rem;
        padding-bottom: 2rem;
    }

    h1.kathy-title {
        font-size: 1.4rem;
        line-height: 1.25;
        margin: 0;
        padding: 0;
    }

    [data-testid="stButton"] button {
        min-height: 3rem;
    }

    .st-key-message_composer textarea {
        font-size: 1.375rem;
        line-height: 1.4;
    }

    .st-key-message_composer button {
        min-height: 3.25rem;
        font-size: 1.125rem;
    }

    @media (max-width: 640px) {
        [data-testid="stMainBlockContainer"] {
            padding: 0.75rem 1rem 2rem;
        }

        .st-key-message_composer [data-testid="stHorizontalBlock"] {
            flex-wrap: nowrap;
        }

        .st-key-message_composer [data-testid="stColumn"] {
            min-width: 0;
            width: auto !important;
        }

        .st-key-message_composer [data-testid="stColumn"]:first-child {
            flex: 3 1 0 !important;
        }

        .st-key-message_composer [data-testid="stColumn"]:last-child {
            flex: 1 1 0 !important;
        }
    }
</style>
""")

check_for_active_webhook_call()

if st.session_state.in_call:
    st.caption(f"Call Mode Active · {st.session_state.current_contact or 'Unknown Caller'}")
else:
    st.html('<h1 class="kathy-title">Kathy Voice App</h1>')
    st.caption("In-Person Mode")

with st.container(key="message_composer"):
    with st.form("typed_message", clear_on_submit=False, enter_to_submit=False, border=False):
        text_key = f"typed_message_box_{st.session_state.text_box_counter}"
        typed_message = st.text_area(
            "Message to speak",
            height=112,
            key=text_key,
            label_visibility="collapsed",
            placeholder="Type your message here",
        )
        speak_col, clear_col = st.columns([3, 1], gap="small")
        with speak_col:
            speak_pressed = st.form_submit_button("Speak", type="primary", use_container_width=True)
        with clear_col:
            clear_pressed = st.form_submit_button("Clear", use_container_width=True)

    if clear_pressed:
        st.session_state.text_box_counter += 1
        st.rerun()

    if speak_pressed:
        final_text = typed_message.strip()
        if not final_text:
            st.warning("Type a message first.")
        elif st.session_state.in_call:
            play_typed_text_on_active_call(final_text)
        else:
            speak_text(final_text)

if st.session_state.in_call:
    if st.button("End Call", use_container_width=True):
        clear_call_state()
        st.success("Call session ended.")
        st.rerun()
else:
    with st.expander("Start a Call"):
        selected_contact = st.selectbox("Select Contact", [""] + list(contacts.keys()))
        manual_number = st.text_input("Or Enter Phone Number", placeholder="+12085551234")

        if st.button("📞 Start Call", use_container_width=True, disabled=st.session_state.call_start_in_progress):
            if selected_contact:
                phone_number_to_call = contacts[selected_contact]
            elif manual_number:
                phone_number_to_call = manual_number
            else:
                st.warning("Select a contact or enter a phone number.")
                st.stop()

            st.session_state.call_start_in_progress = True

            call_sid = start_signalwire_call(phone_number_to_call)

            if call_sid:
                set_remote_call_state(call_sid, phone_number_to_call)
                st.session_state.active_call_sid = call_sid
                st.session_state.current_contact = phone_number_to_call
                st.session_state.in_call = True
                st.session_state.mode = "call"

                # Start Kathy's listening leg only after the main call SID is known and saved.
                start_kathy_listening_leg()

                st.success("Outbound call connected.")
                st.session_state.call_start_in_progress = False
                st.rerun()
            else:
                st.session_state.call_start_in_progress = False
                st.error("Call failed to start.")

st.subheader("Favorites")
fav_cols = st.columns(3)
for i, phrase in enumerate(favorites):
    with fav_cols[i % 3]:
        if st.button(phrase, use_container_width=True, key=f"call_fav_{phrase}"):
            if st.session_state.in_call and phrase in favorite_laml_urls:
                play_preset_in_conference(favorite_laml_urls[phrase])
            else:
                speak_text(phrase)

st.markdown("---")
st.subheader("Quick Phrases")
category = st.selectbox("Category", list(categories.keys()))
phrases = categories[category]

phrase_cols = st.columns(3)
for i, phrase in enumerate(phrases):
    with phrase_cols[i % 3]:
        if st.button(phrase, use_container_width=True, key=f"cat_{category}_{phrase}"):
            if st.session_state.in_call:
                play_typed_text_on_active_call(phrase)
            else:
                speak_text(phrase)

if not st.session_state.in_call:
    st_autorefresh(interval=10000, key="call_check")
