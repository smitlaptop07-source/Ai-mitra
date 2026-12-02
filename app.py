"""
Solar Panel Cleaner — Flask Backend
====================================
Controls a water spray pump and wiper motor
via Arduino UNO over USB serial.

INSTALL:
    pip install flask pyserial flask-cors

RUN:
    python app.py                        # auto-detect port, mock if not found
    python app.py --port COM3            # Windows
    python app.py --port /dev/ttyUSB0   # Linux / Mac
    python app.py --mock                 # no Arduino, simulation only
"""

import time
import argparse
import logging
import sys
from datetime import datetime
from flask import Flask, jsonify
from flask_cors import CORS

# ── pyserial guard ────────────────────────────────────────────────
try:
    import serial
    import serial.tools.list_ports
    SERIAL_OK = True
except ImportError:
    SERIAL_OK = False
    print("[WARN] pyserial not installed. Run:  pip install pyserial")
    print("[WARN] Starting in MOCK mode.\n")

# ── Logging ───────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger("solar")

# ── Serial commands sent to Arduino ──────────────────────────────
CMD_SPRAY_ON  = "SPRAY_ON"
CMD_SPRAY_OFF = "SPRAY_OFF"
CMD_WIPER_ON  = "WIPER_ON"
CMD_WIPER_OFF = "WIPER_OFF"
CMD_STATUS    = "STATUS"


# ════════════════════════════════════════════════════════════════
#  ARDUINO SERIAL BRIDGE
# ════════════════════════════════════════════════════════════════

class Arduino:
    """
    Sends single-line commands to Arduino and reads one-line responses.
    Falls back to mock mode if the port can't be opened.

    Commands:   SPRAY_ON / SPRAY_OFF / WIPER_ON / WIPER_OFF / STATUS
    Responses:  OK  or  ERROR:message
                STATUS response: OK:SPRAY=1,WIPER=0
    """

    def __init__(self, port="COM3", baud=9600, mock=False):
        self.port = port
        self.baud = baud
        self.mock = mock
        self.ser  = None

        # Mock internal state
        self._spray = False
        self._wiper = False

        if not mock:
            self._open()

    def _open(self):
        if not SERIAL_OK:
            log.warning("[Arduino] pyserial missing → MOCK mode")
            self.mock = True
            return
        try:
            self.ser = serial.Serial(self.port, self.baud, timeout=2)
            time.sleep(2)          # wait for Arduino reset after connect
            log.info(f"[Arduino] Connected on {self.port}")
        except Exception as e:
            log.error(f"[Arduino] Cannot open {self.port}: {e} → MOCK mode")
            self.mock = True

    def send(self, cmd: str) -> str:
        """Send command, return response string."""
        cmd = cmd.strip().upper()

        if self.mock:
            return self._mock(cmd)

        try:
            self.ser.reset_input_buffer()
            self.ser.write(f"{cmd}\n".encode())
            log.info(f"[Arduino] >> {cmd}")
            resp = self.ser.readline().decode("utf-8", errors="ignore").strip()
            log.info(f"[Arduino] << {resp}")
            return resp or "OK"
        except Exception as e:
            log.error(f"[Arduino] Serial error: {e}")
            return f"ERROR:{e}"

    def _mock(self, cmd: str) -> str:
        """Simulate Arduino responses without hardware."""
        if cmd == CMD_SPRAY_ON:
            self._spray = True;  return "OK"
        if cmd == CMD_SPRAY_OFF:
            self._spray = False; return "OK"
        if cmd == CMD_WIPER_ON:
            self._wiper = True;  return "OK"
        if cmd == CMD_WIPER_OFF:
            self._wiper = False; return "OK"
        if cmd == CMD_STATUS:
            return f"OK:SPRAY={int(self._spray)},WIPER={int(self._wiper)}"
        return "ERROR:Unknown"

    def parse_status(self, resp: str) -> dict:
        """Parse 'OK:SPRAY=1,WIPER=0' into {'spray': True, 'wiper': False}."""
        out = {"spray": False, "wiper": False}
        if resp.startswith("OK:"):
            for pair in resp[3:].split(","):
                if "=" in pair:
                    k, v = pair.split("=", 1)
                    if k == "SPRAY": out["spray"] = v == "1"
                    if k == "WIPER": out["wiper"] = v == "1"
        return out

    def close(self):
        if self.ser and self.ser.is_open:
            self.ser.close()


# ════════════════════════════════════════════════════════════════
#  FLASK APP
# ════════════════════════════════════════════════════════════════

app     = Flask(__name__)
CORS(app)

# Globals set in main()
arduino: Arduino = None

# In-memory state (mirrors what Arduino holds)
state = {"spray": False, "wiper": False}


# ── CORS for every response ───────────────────────────────────────
@app.after_request
def cors(r):
    r.headers["Access-Control-Allow-Origin"]  = "*"
    r.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    r.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return r

@app.route("/<path:p>", methods=["OPTIONS"])
def preflight(p): return "", 204


# ── Helper ────────────────────────────────────────────────────────
def respond(success, message, code=200):
    return jsonify({
        "success": success,
        "message": message,
        "spray":   state["spray"],
        "wiper":   state["wiper"],
        "time":    datetime.now().strftime("%H:%M:%S"),
    }), code


# ════════════════════════════════════════════════════════════════
#  ENDPOINTS
# ════════════════════════════════════════════════════════════════

@app.route("/spray_on", methods=["POST"])
def spray_on():
    """Start the water spray pump."""
    if state["spray"]:
        return respond(False, "Spray is already ON")

    resp = arduino.send(CMD_SPRAY_ON)
    if resp.startswith("ERROR"):
        return respond(False, f"Arduino error: {resp}", 502)

    state["spray"] = True
    log.info("[State] Spray → ON")
    return respond(True, "Spray started ✓")


@app.route("/spray_off", methods=["POST"])
def spray_off():
    """Stop the water spray pump."""
    if not state["spray"]:
        return respond(False, "Spray is already OFF")

    resp = arduino.send(CMD_SPRAY_OFF)
    if resp.startswith("ERROR"):
        return respond(False, f"Arduino error: {resp}", 502)

    state["spray"] = False
    log.info("[State] Spray → OFF")
    return respond(True, "Spray stopped ✓")


@app.route("/wiper_on", methods=["POST"])
def wiper_on():
    """Start the wiper motor."""
    if state["wiper"]:
        return respond(False, "Wiper is already ON")

    resp = arduino.send(CMD_WIPER_ON)
    if resp.startswith("ERROR"):
        return respond(False, f"Arduino error: {resp}", 502)

    state["wiper"] = True
    log.info("[State] Wiper → ON")
    return respond(True, "Wiper started ✓")


@app.route("/wiper_off", methods=["POST"])
def wiper_off():
    """Stop the wiper motor."""
    if not state["wiper"]:
        return respond(False, "Wiper is already OFF")

    resp = arduino.send(CMD_WIPER_OFF)
    if resp.startswith("ERROR"):
        return respond(False, f"Arduino error: {resp}", 502)

    state["wiper"] = False
    log.info("[State] Wiper → OFF")
    return respond(True, "Wiper stopped ✓")


@app.route("/status", methods=["GET"])
def status():
    """
    Return current spray and wiper state.
    Also syncs from Arduino so state stays accurate.
    """
    resp = arduino.send(CMD_STATUS)
    parsed = arduino.parse_status(resp)

    # Sync local state from Arduino truth
    state["spray"] = parsed["spray"]
    state["wiper"] = parsed["wiper"]

    return jsonify({
        "success": True,
        "spray":   state["spray"],
        "wiper":   state["wiper"],
        "time":    datetime.now().strftime("%H:%M:%S"),
    }), 200


# ── Error handlers ────────────────────────────────────────────────
@app.errorhandler(404)
def not_found(e):
    return jsonify({"success": False, "message": "Not found"}), 404


# ════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ════════════════════════════════════════════════════════════════

def main():
    global arduino

    parser = argparse.ArgumentParser(description="Solar Panel Cleaner — Flask Server")
    parser.add_argument("--port", default="COM3",      help="Arduino serial port")
    parser.add_argument("--baud", default=9600, type=int, help="Baud rate (default 9600)")
    parser.add_argument("--mock", action="store_true", help="Simulate Arduino (no hardware)")
    args = parser.parse_args()

    arduino = Arduino(port=args.port, baud=args.baud, mock=args.mock)
    mode_str = "MOCK" if arduino.mock else args.port

    print(f"""
╔═══════════════════════════════════════╗
║   Solar Panel Cleaner  —  Backend     ║
╠═══════════════════════════════════════╣
║  URL      →  http://localhost:5000    ║
║  Arduino  →  {mode_str:<26}║
╠═══════════════════════════════════════╣
║  POST /spray_on    POST /spray_off    ║
║  POST /wiper_on    POST /wiper_off    ║
║  GET  /status                         ║
╚═══════════════════════════════════════╝
""")

    try:
        app.run(host="0.0.0.0", port=5000, debug=False)
    except KeyboardInterrupt:
        log.info("Server stopped.")
    finally:
        arduino.close()


if __name__ == "__main__":
    main()
