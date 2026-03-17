# app.py
import re
import json
import datetime
import requests
import pytz
import streamlit as st
from itertools import product

# ─────────────────────────────────────────────
# Custom Exceptions (no stdnum needed)
# ─────────────────────────────────────────────

class ValidationError(Exception):
    pass

class InvalidLength(ValidationError):
    pass

class InvalidFormat(ValidationError):
    pass

class InvalidChecksum(ValidationError):
    pass

# ─────────────────────────────────────────────
# ISO 6346 Validation Logic
# ─────────────────────────────────────────────

_iso6346_re = re.compile(r'^\w{3}(U|J|Z|R)\d{7}$')

def compact(number: str) -> str:
    return re.sub(r'[^A-Z0-9]', '', number.upper()).strip()

def calc_check_digit(number: str) -> str:
    number = compact(number)
    alphabet = '0123456789A BCDEFGHIJK LMNOPQRSTU VWXYZ'
    return str(sum(
        alphabet.index(n) * pow(2, i)
        for i, n in enumerate(number)) % 11 % 10)

def validate(number: str) -> str:
    number = compact(number)
    if len(number) != 11:
        raise InvalidLength()
    if not _iso6346_re.match(number):
        raise InvalidFormat()
    if calc_check_digit(number[:-1]) != number[-1]:
        raise InvalidChecksum()
    return number

def is_valid(number: str) -> bool:
    try:
        return bool(validate(number))
    except ValidationError:
        return False

def format_number(number: str) -> str:
    number = compact(number)
    return ' '.join((number[:4], number[4:-1], number[-1:]))

# ─────────────────────────────────────────────
# Prefix Correction Logic
# ─────────────────────────────────────────────

digit_to_letter_map = {
    '0': ['O', 'D'],
    '1': ['I', 'L', 'T'],
    '2': ['Z'],
    '3': ['E'],
    '4': ['A'],
    '5': ['S'],
    '6': ['G', 'C'],
    '7': ['T'],
    '8': ['B', 'X'],
    '9': ['G']
}

def generate_possible_prefixes(prefix: str) -> list:
    options = []
    for ch in prefix:
        if ch.isdigit():
            options.append(digit_to_letter_map.get(ch, [ch]))
        else:
            options.append([ch])
    return [''.join(p) for p in product(*options)]

def find_corrected_container_code(container_input: str) -> dict:
    try:
        raw = compact(container_input)
        if len(raw) != 11:
            raise ValueError("Input must be 11 characters (4 prefix + 6 digits + 1 check digit).")
        if raw[3] != 'U':
            raw = raw[:3] + 'U' + raw[4:]
        input_prefix   = raw[:4]
        serial_number  = raw[4:10]
        given_check_digit = raw[10]
        possible_prefixes = generate_possible_prefixes(input_prefix)
        for candidate_prefix in possible_prefixes:
            if not candidate_prefix.isalpha():
                continue
            candidate_number = candidate_prefix + serial_number + given_check_digit
            if is_valid(candidate_number):
                return {
                    "original_input": container_input,
                    "corrected_prefix": candidate_prefix,
                    "corrected_code": candidate_number,
                    "formatted": format_number(candidate_number),
                    "check_digit_matches": True
                }
        return {
            "original_input": container_input,
            "corrected_prefix": None,
            "corrected_code": None,
            "check_digit_matches": False,
            "error": "No corrected prefix found that produces a valid check digit."
        }
    except ValueError as e:
        return {
            "original_input": container_input,
            "corrected_prefix": None,
            "corrected_code": None,
            "check_digit_matches": False,
            "error": str(e)
        }

# ─────────────────────────────────────────────
# Load Valid Prefixes
# ─────────────────────────────────────────────

@st.cache_data
def load_valid_prefixes(file_path="prefix.json") -> set:
    try:
        with open(file_path, 'r') as f:
            prefixes = json.load(f)
        return {str(p).upper() for p in prefixes if isinstance(p, str) and len(p) == 4}
    except Exception:
        return set()

VALID_PREFIXES = load_valid_prefixes()

# ─────────────────────────────────────────────
# Filter / Validate
# ─────────────────────────────────────────────

def filter_text(text: str) -> tuple:
    """Returns (corrected_code_or_empty, status_message, is_corrected)."""
    if not text:
        return "", "⚠️ Empty input.", False

    result = find_corrected_container_code(text)

    if result["check_digit_matches"] and result["corrected_code"]:
        corrected_prefix = result["corrected_prefix"]
        if not corrected_prefix.isalpha():
            return "", f"Corrected prefix `{corrected_prefix}` is not alphabetic.", False
        if VALID_PREFIXES and corrected_prefix not in VALID_PREFIXES:
            return "", (
                f"**Input:** `{text}`\n\n"
                f"**Suggested code:** `{result['formatted']}`\n\n"
                f"Prefix `{corrected_prefix}` is **not in the approved prefix list**."
            ), False
        was_corrected = compact(text) != result["corrected_code"]
        msg = (
            f"Input auto-corrected: `{text}` → `{result['formatted']}`"
            if was_corrected
            else f"Valid container number: `{result['formatted']}`"
        )
        return result["corrected_code"], msg, was_corrected
    else:
        raw = compact(text)
        candidates = []
        if len(raw) == 11:
            base = raw[:3] + 'U' + raw[4:]
            for cp in generate_possible_prefixes(base[:4]):
                if not cp.isalpha():
                    continue
                candidates.append(format_number(cp + base[4:]))
        suggestion = ""
        if candidates:
            suggestion = "\n\n**Possible codes** (check digit may still not match):\n" + \
                         " · ".join(f"`{c}`" for c in candidates[:6])
        return "", (
            f"**Input `{text}` is invalid.**\n\n"
            f"Error: {result.get('error', 'Unknown error')}"
            + suggestion
        ), False

# ─────────────────────────────────────────────
# API Send
# ─────────────────────────────────────────────

def send_tracker_data(container_number: str, mode: str) -> tuple:
    """Returns (success: bool, message: str)"""
    url = "https://kds.bondstein.net/api/v1/insert-data"
    auth_token = "a2RzQXV0aA=="
    now = datetime.datetime.now(pytz.timezone('Asia/Dhaka'))
    utc_now = now.astimezone(pytz.utc)
    params = {
        "A": "2" if mode == "entry" else "3",
        "B": "", "C": "", "D": "", "E": "", "F": "",
        "G": "", "H": "",
        "I": container_number,
        "J": "",
        "K": utc_now.strftime("%Y-%m-%d"),
        "L": utc_now.strftime("%H:%M:%S"),
        "Z": auth_token
    }
    try:
        response = requests.get(url, params=params, timeout=8)
        if response.status_code == 200:
            return True, f"API response: `{response.json()}`"
        else:
            return False, f"HTTP {response.status_code}: {response.text}"
    except Exception as e:
        return False, f"Network error: {e}"

# ─────────────────────────────────────────────
# Session State Init
# ─────────────────────────────────────────────

def init_state():
    defaults = {
        "log": [],
        "entry_last": "—",
        "exit_last": "—",
        "entry_input": "",
        "exit_input": "",
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v

def add_log(mode: str, message: str, level: str = "info"):
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    icon = {"success": "✅", "error": "❌", "warning": "⚠️", "info": "ℹ️"}.get(level, "•")
    st.session_state["log"].insert(0, f"`{ts}` {icon} **[{mode.upper()}]** {message}")

# ─────────────────────────────────────────────
# Process Handler
# ─────────────────────────────────────────────

def handle_validate(mode: str, raw_input: str, result_placeholder, last_placeholder):
    raw_input = raw_input.strip()
    if not raw_input:
        result_placeholder.warning("⚠️ Please enter a container number.")
        return

    corrected, message, was_corrected = filter_text(raw_input)

    if corrected:
        formatted = format_number(corrected)
        with result_placeholder.container():
            if was_corrected:
                st.info(f"🔄 {message}")
            else:
                st.success(f"✅ {message}")
            st.markdown("⏳ Sending to server…")

        ok, api_msg = send_tracker_data(corrected, mode)

        with result_placeholder.container():
            if was_corrected:
                st.info(f"🔄 {message}")
            else:
                st.success(f"✅ {message}")
            if ok:
                st.success(f"📡 Sent successfully! {api_msg}")
                st.session_state[f"{mode}_last"] = formatted
                add_log(mode, f"`{formatted}` — SENT OK", "success")
            else:
                st.warning(f"📡 Valid but send failed: {api_msg}")
                st.session_state[f"{mode}_last"] = f"{formatted} (send failed)"
                add_log(mode, f"`{formatted}` — valid but API failed: {api_msg}", "warning")

        last_placeholder.markdown(
            f"<div class='last-sent'>{st.session_state[f'{mode}_last']}</div>",
            unsafe_allow_html=True
        )
    else:
        result_placeholder.error(f"❌ {message}")
        add_log(mode, f"INVALID input: `{raw_input}`", "error")

# ─────────────────────────────────────────────
# Page Config & CSS
# ─────────────────────────────────────────────

st.set_page_config(
    page_title="Container Validation Panel",
    page_icon="🚢",
    layout="wide",
    initial_sidebar_state="collapsed"
)

st.markdown("""
<style>
    /* Main background */
    .stApp { background-color: #1E1E2E; color: #E0E0F0; }

    /* Hide default Streamlit padding top */
    .block-container { padding-top: 1rem !important; }

    /* Panel cards */
    .panel-card {
        background: #2A2A3E;
        border-radius: 12px;
        padding: 24px 20px 20px 20px;
        margin-bottom: 12px;
        border: 1.5px solid #44445A;
    }
    .panel-entry { border-top: 4px solid #3A9BDC; }
    .panel-exit  { border-top: 4px solid #DC5A3A; }

    /* Panel title */
    .panel-title-entry { color: #3A9BDC; font-size: 1.2rem; font-weight: 700; margin-bottom: 4px; }
    .panel-title-exit  { color: #DC5A3A; font-size: 1.2rem; font-weight: 700; margin-bottom: 4px; }

    /* Divider line */
    .divider-entry { border: none; border-top: 2px solid #3A9BDC; margin: 4px 0 16px 0; }
    .divider-exit  { border: none; border-top: 2px solid #DC5A3A; margin: 4px 0 16px 0; }

    /* Input field styling */
    .stTextInput > div > div > input {
        background-color: #313150 !important;
        color: #FFFFFF !important;
        border: 1px solid #44445A !important;
        border-radius: 8px !important;
        font-family: 'Consolas', monospace !important;
        font-size: 1.05rem !important;
        font-weight: 700 !important;
        padding: 10px 14px !important;
    }
    .stTextInput > div > div > input:focus {
        border-color: #3A9BDC !important;
        box-shadow: 0 0 0 2px rgba(58,155,220,0.25) !important;
    }

    /* Buttons */
    .stButton > button {
        border-radius: 8px !important;
        font-weight: 600 !important;
        padding: 8px 18px !important;
        border: none !important;
        transition: opacity 0.15s;
    }
    .stButton > button:hover { opacity: 0.85; }

    /* Entry button */
    div[data-testid="column"]:first-child .stButton > button {
        background-color: #3A9BDC !important;
        color: white !important;
    }
    /* Exit button */
    div[data-testid="column"]:nth-child(2) .stButton > button {
        background-color: #DC5A3A !important;
        color: white !important;
    }

    /* Last sent display */
    .last-sent {
        font-family: 'Consolas', monospace;
        font-size: 1.1rem;
        font-weight: 700;
        color: #4CAF50;
        background: #1a1a2e;
        padding: 8px 14px;
        border-radius: 8px;
        border: 1px solid #2a2a4e;
        margin-top: 6px;
        letter-spacing: 1px;
    }

    /* Log area */
    .log-container {
        background: #111120;
        border-radius: 10px;
        padding: 14px 18px;
        border: 1px solid #2a2a4e;
        max-height: 280px;
        overflow-y: auto;
        font-size: 0.85rem;
        line-height: 1.7;
    }

    /* Footer */
    .footer-bar {
        text-align: center;
        color: #888AAA;
        font-size: 0.78rem;
        padding: 10px 0 4px 0;
        border-top: 1px solid #2a2a4e;
        margin-top: 8px;
    }

    /* Hide Streamlit branding */
    #MainMenu { visibility: hidden; }
    footer    { visibility: hidden; }
    header    { visibility: hidden; }

    /* Success/error/info/warning box tweaks */
    .stAlert { border-radius: 8px !important; }
</style>
""", unsafe_allow_html=True)

# ─────────────────────────────────────────────
# App Layout
# ─────────────────────────────────────────────

init_state()

# ── Header ──────────────────────────────────
st.markdown("""
<div style='text-align:center; padding: 18px 0 10px 0;'>
    <span style='font-size:2rem; font-weight:800; color:#FFFFFF;'>🚢 Container Number Validation Panel</span><br>
    <span style='font-size:0.9rem; color:#888AAA;'>ISO 6346 · Prefix Verification · Live API Dispatch</span>
</div>
""", unsafe_allow_html=True)

st.markdown("<hr style='border-color:#2a2a4e; margin: 0 0 18px 0;'>", unsafe_allow_html=True)

# ── Side-by-Side Panels ──────────────────────
col1, col2 = st.columns(2, gap="medium")

# ── ENTRY Panel ─────────────────────────────
with col1:
    st.markdown("""
    <div class='panel-card panel-entry'>
        <div class='panel-title-entry'>➡ &nbsp; ENTRY</div>
        <hr class='divider-entry'>
    </div>
    """, unsafe_allow_html=True)

    entry_input = st.text_input(
        "Container No. (Entry)",
        placeholder="e.g. MSCU1234567",
        key="entry_field",
        label_visibility="visible"
    )

    entry_btn = st.button("✔ Validate & Send  (Entry)", key="entry_btn", use_container_width=True)

    entry_result = st.empty()
    st.markdown("<div style='color:#888AAA; font-size:0.8rem; margin-top:14px;'>Last Valid Sent</div>",
                unsafe_allow_html=True)
    entry_last = st.empty()
    entry_last.markdown(
        f"<div class='last-sent'>{st.session_state['entry_last']}</div>",
        unsafe_allow_html=True
    )

    if entry_btn:
        handle_validate("entry", entry_input, entry_result, entry_last)

# ── EXIT Panel ──────────────────────────────
with col2:
    st.markdown("""
    <div class='panel-card panel-exit'>
        <div class='panel-title-exit'>⬅ &nbsp; EXIT</div>
        <hr class='divider-exit'>
    </div>
    """, unsafe_allow_html=True)

    exit_input = st.text_input(
        "Container No. (Exit)",
        placeholder="e.g. MSCU1234567",
        key="exit_field",
        label_visibility="visible"
    )

    exit_btn = st.button("✔ Validate & Send  (Exit)", key="exit_btn", use_container_width=True)

    exit_result = st.empty()
    st.markdown("<div style='color:#888AAA; font-size:0.8rem; margin-top:14px;'>Last Valid Sent</div>",
                unsafe_allow_html=True)
    exit_last = st.empty()
    exit_last.markdown(
        f"<div class='last-sent'>{st.session_state['exit_last']}</div>",
        unsafe_allow_html=True
    )

    if exit_btn:
        handle_validate("exit", exit_input, exit_result, exit_last)

# ── Activity Log ────────────────────────────
st.markdown("<br>", unsafe_allow_html=True)
log_header_col, clear_col = st.columns([5, 1])
with log_header_col:
    st.markdown("**📋 Activity Log**")
with clear_col:
    if st.button("🗑 Clear", key="clear_log"):
        st.session_state["log"] = []
        st.rerun()

if st.session_state["log"]:
    log_html = "<br>".join(st.session_state["log"])
    st.markdown(f"<div class='log-container'>{log_html}</div>", unsafe_allow_html=True)
else:
    st.markdown(
        "<div class='log-container' style='color:#555577;'>No activity yet…</div>",
        unsafe_allow_html=True
    )

# ── Footer ──────────────────────────────────
st.markdown(
    f"<div class='footer-bar'>Prefixes loaded: {len(VALID_PREFIXES)} &nbsp;·&nbsp; "
    f"Bondstein KDS API &nbsp;·&nbsp; ISO 6346 Validated</div>",
    unsafe_allow_html=True
)





















# import tkinter as tk
# from tkinter import ttk, font
# import os
# import re
# import json
# import datetime
# import requests
# import pytz
# from itertools import product
# from stdnum.exceptions import InvalidLength, InvalidFormat, InvalidChecksum, ValidationError

# # ─────────────────────────────────────────────
# # ISO 6346 Validation Logic (from your script)
# # ─────────────────────────────────────────────

# _iso6346_re = re.compile(r'^\w{3}(U|J|Z|R)\d{7}$')

# def compact(number: str) -> str:
#     return re.sub(r'[^A-Z0-9]', '', number.upper()).strip()

# def calc_check_digit(number: str) -> str:
#     number = compact(number)
#     alphabet = '0123456789A BCDEFGHIJK LMNOPQRSTU VWXYZ'
#     return str(sum(
#         alphabet.index(n) * pow(2, i)
#         for i, n in enumerate(number)) % 11 % 10)

# def validate(number: str) -> str:
#     number = compact(number)
#     if len(number) != 11:
#         raise InvalidLength()
#     if not _iso6346_re.match(number):
#         raise InvalidFormat()
#     if calc_check_digit(number[:-1]) != number[-1]:
#         raise InvalidChecksum()
#     return number

# def is_valid(number: str) -> bool:
#     try:
#         return bool(validate(number))
#     except ValidationError:
#         return False

# def format_number(number: str) -> str:
#     number = compact(number)
#     return ' '.join((number[:4], number[4:-1], number[-1:]))

# # ─────────────────────────────────────────────
# # Prefix Correction Logic
# # ─────────────────────────────────────────────

# digit_to_letter_map = {
#     '0': ['O', 'D'],
#     '1': ['I', 'L', 'T'],
#     '2': ['Z'],
#     '3': ['E'],
#     '4': ['A'],
#     '5': ['S'],
#     '6': ['G', 'C'],
#     '7': ['T'],
#     '8': ['B', 'X'],
#     '9': ['G']
# }

# def generate_possible_prefixes(prefix: str) -> list:
#     options = []
#     for ch in prefix:
#         if ch.isdigit():
#             options.append(digit_to_letter_map.get(ch, [ch]))
#         else:
#             options.append([ch])
#     return [''.join(p) for p in product(*options)]

# def find_corrected_container_code(container_input: str) -> dict:
#     try:
#         raw = compact(container_input)
#         if len(raw) != 11:
#             raise ValueError("Input must be 11 characters (4 prefix + 6 digits + 1 check digit).")
#         if raw[3] != 'U':
#             raw = raw[:3] + 'U' + raw[4:]
#         input_prefix  = raw[:4]
#         serial_number = raw[4:10]
#         given_check_digit = raw[10]
#         possible_prefixes = generate_possible_prefixes(input_prefix)
#         for candidate_prefix in possible_prefixes:
#             if not candidate_prefix.isalpha():
#                 continue
#             candidate_number = candidate_prefix + serial_number + given_check_digit
#             if is_valid(candidate_number):
#                 return {
#                     "original_input": container_input,
#                     "corrected_prefix": candidate_prefix,
#                     "corrected_code": candidate_number,
#                     "formatted": format_number(candidate_number),
#                     "check_digit_matches": True
#                 }
#         return {
#             "original_input": container_input,
#             "corrected_prefix": None,
#             "corrected_code": None,
#             "check_digit_matches": False,
#             "error": "No corrected prefix found that produces a valid check digit."
#         }
#     except ValueError as e:
#         return {
#             "original_input": container_input,
#             "corrected_prefix": None,
#             "corrected_code": None,
#             "check_digit_matches": False,
#             "error": str(e)
#         }

# # ─────────────────────────────────────────────
# # Load Valid Prefixes from prefix.json
# # ─────────────────────────────────────────────

# def load_valid_prefixes(file_path="prefix.json"):
#     try:
#         with open(file_path, 'r') as f:
#             prefixes = json.load(f)
#             valid_prefixes = {
#                 str(p).upper() for p in prefixes
#                 if isinstance(p, str) and len(p) == 4
#             }
#             print(f"Loaded {len(valid_prefixes)} valid prefixes.")
#             return valid_prefixes
#     except Exception as e:
#         print(f"Prefix load error: {e}")
#         return set()

# VALID_PREFIXES = load_valid_prefixes()

# def filter_text(text) -> tuple[str, str]:
#     """
#     Returns (corrected_code_or_empty, status_message).
#     status_message is used to drive the UI feedback.
#     """
#     if not text:
#         return "", "⚠ Empty input."

#     result = find_corrected_container_code(text)

#     if result["check_digit_matches"] and result["corrected_code"]:
#         corrected_prefix = result["corrected_prefix"]
#         if not corrected_prefix.isalpha():
#             return "", f"✘ Corrected prefix '{corrected_prefix}' is not alphabetic."
#         if VALID_PREFIXES and corrected_prefix not in VALID_PREFIXES:
#             return "", (
#                 f"✘ Original input: {text}\n"
#                 f"   Suggested code: {result['formatted']}\n"
#                 f"   Prefix '{corrected_prefix}' not in approved prefix list."
#             )
#         msg = ""
#         if compact(text) != result["corrected_code"]:
#             msg = f"ℹ Input corrected from '{text}' → '{result['formatted']}'"
#         else:
#             msg = f"✔ Valid: {result['formatted']}"
#         return result["corrected_code"], msg
#     else:
#         # Try to show all possible candidates for transparency
#         raw = compact(text)
#         candidates = []
#         if len(raw) == 11:
#             base = raw[:3] + 'U' + raw[4:]
#             for cp in generate_possible_prefixes(base[:4]):
#                 if not cp.isalpha():
#                     continue
#                 cn = cp + base[4:]
#                 candidates.append(format_number(cn))
#         suggestion = ""
#         if candidates:
#             suggestion = "\n   Possible codes (check digit may still fail):\n   " + ", ".join(candidates[:6])
#         return "", (
#             f"✘ Input '{text}' is invalid.\n"
#             f"   Error: {result.get('error', 'Unknown error')}"
#             + suggestion
#         )

# # ─────────────────────────────────────────────
# # API Send
# # ─────────────────────────────────────────────

# def send_tracker_data(container_number: str, mode: str) -> str:
#     """mode: 'entry' → A=2, 'exit' → A=3"""
#     url = "https://kds.bondstein.net/api/v1/insert-data"
#     auth_token = "a2RzQXV0aA=="
#     now = datetime.datetime.now(pytz.timezone('Asia/Dhaka'))
#     utc_now = now.astimezone(pytz.utc)
#     device_date = utc_now.strftime("%Y-%m-%d")
#     device_time = utc_now.strftime("%H:%M:%S")
#     a_value = "2" if mode == "entry" else "3"
#     params = {
#         "A": a_value,
#         "B": "", "C": "", "D": "", "E": "", "F": "",
#         "G": "", "H": "",
#         "I": container_number,
#         "J": "",
#         "K": device_date,
#         "L": device_time,
#         "Z": auth_token
#     }
#     try:
#         response = requests.get(url, params=params, timeout=8)
#         if response.status_code == 200:
#             return f"✔ Sent successfully ({mode.upper()}): {response.json()}"
#         else:
#             return f"✘ Send failed. HTTP {response.status_code}: {response.text}"
#     except Exception as e:
#         return f"✘ Network error: {e}"

# # ─────────────────────────────────────────────
# # GUI Application
# # ─────────────────────────────────────────────

# COLORS = {
#     "bg":         "#1E1E2E",
#     "panel_bg":   "#2A2A3E",
#     "entry_bg":   "#313150",
#     "border":     "#44445A",
#     "entry_blue": "#3A9BDC",
#     "exit_red":   "#DC5A3A",
#     "success":    "#4CAF50",
#     "warning":    "#FFC107",
#     "error":      "#F44336",
#     "info":       "#90CAF9",
#     "text":       "#E0E0F0",
#     "muted":      "#888AAA",
#     "white":      "#FFFFFF",
#     "btn_hover":  "#505070",
# }

# class ContainerPanel(tk.Tk):
#     def __init__(self):
#         super().__init__()
#         self.title("Container Number Validation Panel")
#         self.configure(bg=COLORS["bg"])
#         self.resizable(True, True)
#         self.minsize(820, 640)

#         self._build_header()
#         self._build_main_panels()
#         self._build_log()
#         self._build_footer()

#         self.center_window(880, 720)

#     def center_window(self, w, h):
#         self.update_idletasks()
#         sw = self.winfo_screenwidth()
#         sh = self.winfo_screenheight()
#         self.geometry(f"{w}x{h}+{(sw-w)//2}+{(sh-h)//2}")

#     # ── Header ────────────────────────────────
#     def _build_header(self):
#         hdr = tk.Frame(self, bg="#151525", pady=10)
#         hdr.pack(fill="x")
#         tk.Label(
#             hdr, text="🚢  Container Number Validation Panel",
#             font=("Segoe UI", 16, "bold"),
#             bg="#151525", fg=COLORS["white"]
#         ).pack()
#         tk.Label(
#             hdr, text="ISO 6346 · Prefix Verification · Live API Dispatch",
#             font=("Segoe UI", 9),
#             bg="#151525", fg=COLORS["muted"]
#         ).pack()

#     # ── Main Side-by-Side Panels ──────────────
#     def _build_main_panels(self):
#         wrapper = tk.Frame(self, bg=COLORS["bg"], padx=12, pady=12)
#         wrapper.pack(fill="x")
#         wrapper.columnconfigure(0, weight=1)
#         wrapper.columnconfigure(1, weight=1)

#         self.entry_panel = self._make_side_panel(
#             wrapper, col=0,
#             title="ENTRY",
#             accent=COLORS["entry_blue"],
#             mode="entry",
#             icon="➡"
#         )
#         self.exit_panel = self._make_side_panel(
#             wrapper, col=1,
#             title="EXIT",
#             accent=COLORS["exit_red"],
#             mode="exit",
#             icon="⬅"
#         )

#     def _make_side_panel(self, parent, col, title, accent, mode, icon):
#         frame = tk.Frame(parent, bg=COLORS["panel_bg"],
#                          highlightbackground=accent,
#                          highlightthickness=2,
#                          padx=16, pady=16)
#         frame.grid(row=0, column=col, sticky="nsew",
#                    padx=(0 if col == 1 else 0, 6 if col == 0 else 0),
#                    pady=4)
#         if col == 0:
#             frame.grid_configure(padx=(0, 6))
#         else:
#             frame.grid_configure(padx=(6, 0))

#         # Title
#         tk.Label(frame, text=f"{icon}  {title}",
#                  font=("Segoe UI", 13, "bold"),
#                  fg=accent, bg=COLORS["panel_bg"]).pack(anchor="w")
#         tk.Frame(frame, bg=accent, height=2).pack(fill="x", pady=(2, 10))

#         # Input row
#         inp_frame = tk.Frame(frame, bg=COLORS["panel_bg"])
#         inp_frame.pack(fill="x")
#         tk.Label(inp_frame, text="Container No.",
#                  font=("Segoe UI", 9), fg=COLORS["muted"],
#                  bg=COLORS["panel_bg"]).pack(anchor="w")

#         input_row = tk.Frame(inp_frame, bg=COLORS["panel_bg"])
#         input_row.pack(fill="x", pady=(2, 0))

#         var = tk.StringVar()
#         entry = tk.Entry(
#             input_row, textvariable=var,
#             font=("Consolas", 14, "bold"),
#             bg=COLORS["entry_bg"], fg=COLORS["white"],
#             insertbackground=COLORS["white"],
#             relief="flat", bd=0,
#             highlightthickness=1,
#             highlightbackground=COLORS["border"],
#             highlightcolor=accent,
#             width=16
#         )
#         entry.pack(side="left", ipady=7, ipadx=6, fill="x", expand=True)

#         # Validate button
#         btn = tk.Button(
#             input_row,
#             text="✔ Validate & Send",
#             font=("Segoe UI", 9, "bold"),
#             bg=accent, fg="white",
#             activebackground=COLORS["btn_hover"],
#             activeforeground="white",
#             relief="flat", bd=0, cursor="hand2",
#             padx=10, pady=6,
#             command=lambda m=mode, v=var: self._process(m, v)
#         )
#         btn.pack(side="left", padx=(8, 0))

#         # Bind Enter key
#         entry.bind("<Return>", lambda e, m=mode, v=var: self._process(m, v))

#         # Status label
#         status_var = tk.StringVar(value="Awaiting input…")
#         status_lbl = tk.Label(
#             frame, textvariable=status_var,
#             font=("Segoe UI", 9),
#             fg=COLORS["muted"], bg=COLORS["panel_bg"],
#             wraplength=340, justify="left", anchor="w"
#         )
#         status_lbl.pack(anchor="w", pady=(10, 0), fill="x")

#         # Last confirmed number
#         tk.Label(frame, text="Last Valid Sent:",
#                  font=("Segoe UI", 8), fg=COLORS["muted"],
#                  bg=COLORS["panel_bg"]).pack(anchor="w", pady=(12, 0))
#         last_var = tk.StringVar(value="—")
#         tk.Label(frame, textvariable=last_var,
#                  font=("Consolas", 13, "bold"),
#                  fg=COLORS["success"], bg=COLORS["panel_bg"]).pack(anchor="w")

#         # Clear button
#         clear_btn = tk.Button(
#             frame, text="Clear",
#             font=("Segoe UI", 8),
#             bg=COLORS["entry_bg"], fg=COLORS["muted"],
#             activebackground=COLORS["btn_hover"],
#             relief="flat", bd=0, cursor="hand2",
#             padx=8, pady=4,
#             command=lambda v=var, sv=status_var: self._clear(v, sv)
#         )
#         clear_btn.pack(anchor="e", pady=(8, 0))

#         return {"var": var, "status": status_var,
#                 "last": last_var, "entry": entry, "accent": accent}

#     # ── Activity Log ──────────────────────────
#     def _build_log(self):
#         log_frame = tk.Frame(self, bg=COLORS["bg"], padx=12)
#         log_frame.pack(fill="both", expand=True, pady=(0, 4))

#         header = tk.Frame(log_frame, bg=COLORS["bg"])
#         header.pack(fill="x")
#         tk.Label(header, text="📋  Activity Log",
#                  font=("Segoe UI", 10, "bold"),
#                  fg=COLORS["muted"], bg=COLORS["bg"]).pack(side="left")
#         tk.Button(
#             header, text="Clear Log",
#             font=("Segoe UI", 8),
#             bg=COLORS["entry_bg"], fg=COLORS["muted"],
#             activebackground=COLORS["btn_hover"],
#             relief="flat", bd=0, cursor="hand2",
#             padx=8, pady=3,
#             command=self._clear_log
#         ).pack(side="right")

#         self.log_text = tk.Text(
#             log_frame,
#             font=("Consolas", 9),
#             bg="#111120", fg=COLORS["text"],
#             insertbackground="white",
#             relief="flat", bd=0,
#             height=10,
#             state="disabled",
#             wrap="word"
#         )
#         self.log_text.pack(fill="both", expand=True, pady=(4, 0))

#         # Tag colors for log lines
#         self.log_text.tag_config("success", foreground=COLORS["success"])
#         self.log_text.tag_config("error",   foreground=COLORS["error"])
#         self.log_text.tag_config("warning", foreground=COLORS["warning"])
#         self.log_text.tag_config("info",    foreground=COLORS["info"])
#         self.log_text.tag_config("muted",   foreground=COLORS["muted"])

#         scrollbar = ttk.Scrollbar(log_frame, command=self.log_text.yview)
#         self.log_text.configure(yscrollcommand=scrollbar.set)

#     # ── Footer ────────────────────────────────
#     def _build_footer(self):
#         footer = tk.Frame(self, bg="#151525", pady=6)
#         footer.pack(fill="x", side="bottom")
#         self.footer_var = tk.StringVar(value=f"Prefixes loaded: {len(VALID_PREFIXES)}")
#         tk.Label(footer, textvariable=self.footer_var,
#                  font=("Segoe UI", 8),
#                  bg="#151525", fg=COLORS["muted"]).pack()

#     # ── Logic ─────────────────────────────────
#     def _process(self, mode: str, var: tk.StringVar):
#         raw_input = var.get().strip()
#         panel = self.entry_panel if mode == "entry" else self.exit_panel
#         accent = panel["accent"]

#         if not raw_input:
#             self._set_status(panel, "⚠ Please enter a container number.", "warning")
#             return

#         corrected, message = filter_text(raw_input)

#         if corrected:
#             # Valid — send to API
#             self._set_status(panel, message + "\n⏳ Sending to server…", "info")
#             self.update_idletasks()
#             api_result = send_tracker_data(corrected, mode)
#             full_msg = message + "\n" + api_result

#             if "✔" in api_result:
#                 self._set_status(panel, full_msg, "success")
#                 panel["last"].set(format_number(corrected))
#                 self._log(f"[{mode.upper()}] {format_number(corrected)} — SENT OK", "success")
#             else:
#                 self._set_status(panel, full_msg, "warning")
#                 panel["last"].set(format_number(corrected) + " (send failed)")
#                 self._log(f"[{mode.upper()}] {format_number(corrected)} — VALID but send failed", "warning")
#         else:
#             # Invalid
#             self._set_status(panel, message, "error")
#             self._log(f"[{mode.upper()}] INVALID: '{raw_input}'", "error")
#             for line in message.split("\n"):
#                 if line.strip():
#                     self._log(f"         {line.strip()}", "muted")

#     def _set_status(self, panel: dict, msg: str, tag: str):
#         colors = {
#             "success": COLORS["success"],
#             "error":   COLORS["error"],
#             "warning": COLORS["warning"],
#             "info":    COLORS["info"],
#             "muted":   COLORS["muted"],
#         }
#         panel["status"].set(msg)
#         # Find the status label widget and recolor
#         for widget in self.winfo_children():
#             pass  # walk handled via textvariable
#         # We update fg via a direct reference stored at build time
#         # (store label ref for clean color update)

#     def _clear(self, var: tk.StringVar, status_var: tk.StringVar):
#         var.set("")
#         status_var.set("Awaiting input…")

#     def _log(self, msg: str, tag="info"):
#         ts = datetime.datetime.now().strftime("%H:%M:%S")
#         self.log_text.configure(state="normal")
#         self.log_text.insert("end", f"[{ts}] {msg}\n", tag)
#         self.log_text.see("end")
#         self.log_text.configure(state="disabled")

#     def _clear_log(self):
#         self.log_text.configure(state="normal")
#         self.log_text.delete("1.0", "end")
#         self.log_text.configure(state="disabled")


# # ─────────────────────────────────────────────
# # Entry Point
# # ─────────────────────────────────────────────
# if __name__ == "__main__":
#     app = ContainerPanel()
#     app.mainloop()
