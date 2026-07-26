/*
  esp32_gse_sensor.ino
  ────────────────────
  ESP32S Static Fire Simulator
  Controlled by GSE app over USB Serial.

  COMMANDS (sent from GSE → ESP32):
    ARM\n    → enters armed state, LED slow-pulses amber
    FIRE\n   → starts burn profile, LED tracks thrust brightness
    SAFE\n   → immediate abort back to idle, LED off
    RESET\n  → clears burn, ready for next test
    PING\n   → responds "PONG\n" so GSE can verify connection

  PACKET OUTPUT (ESP32 → GSE, every 50ms):
    SEQ,TIMESTAMP_MS,PRESSURE_PSI,THRUST_N,TEMP_C,CHECKSUM\n
    CHECKSUM = XOR of all bytes before the last comma

  LED WIRING:
    GPIO 2  → onboard LED (most ESP32 devkits) — always used
    GPIO 18 → external LED pin (wire your brighter LED here)
              connect: GPIO18 → 220Ω resistor → LED anode → LED cathode → GND

  SERIAL:
    Baud: 115200
    USB-serial via onboard CH340 / CP2102 (no adapter needed)
*/

#include <math.h>

// ── Pin config ────────────────────────────────────────────────────────────────
#define LED_ONBOARD   2     // built-in LED on most ESP32 devkits
#define LED_EXTERNAL  18    // wire your external LED here
#define PWM_CHANNEL_A 0
#define PWM_CHANNEL_B 1
#define PWM_FREQ      5000  // Hz
#define PWM_RES       8     // bits → 0–255

// ── Timing ────────────────────────────────────────────────────────────────────
#define PACKET_INTERVAL_MS  50    // 20 Hz
#define BURN_DURATION_S     20.0f
#define IGNITION_DELAY_S    0.5f
#define TAILOFF_DURATION_S  8.0f

// ── Sensor ranges (update from real specs before motor test) ──────────────────
#define MAX_PRESSURE_PSI    1200.0f   // peak chamber pressure
#define MAX_THRUST_N        2550.0f   // peak thrust
#define MAX_TEMP_C          275.0f    // peak casing temp above ambient

// ── States ────────────────────────────────────────────────────────────────────
typedef enum {
  STATE_IDLE,
  STATE_ARMED,
  STATE_BURN,
  STATE_COMPLETE
} GseState;

GseState gseState = STATE_IDLE;

// ── Runtime vars ──────────────────────────────────────────────────────────────
unsigned long seq         = 0;
unsigned long lastPacket  = 0;
unsigned long fireTime    = 0;   // millis() when FIRE received
float         thrustFrac  = 0;   // 0.0–1.0, used for LED

// LED pulse vars (armed state breathing)
float pulsePhase = 0.0f;

// ── Gaussian noise (Box-Muller) ───────────────────────────────────────────────
float randGauss(float mean, float stddev) {
  float u1 = ((float)random(1, 1000000)) / 1000000.0f;
  float u2 = ((float)random(1, 1000000)) / 1000000.0f;
  float z  = sqrtf(-2.0f * logf(u1)) * cosf(2.0f * M_PI * u2);
  return mean + stddev * z;
}

// ── Bell-curve burn profile ───────────────────────────────────────────────────
// Returns 0.0–1.0 fraction of peak
float burnBell(float t_burn) {
  if (t_burn < 0) return 0.0f;

  if (t_burn < IGNITION_DELAY_S) {
    // ignition ramp
    return (t_burn / IGNITION_DELAY_S) * 0.3f;
  }

  float t = t_burn - IGNITION_DELAY_S;

  if (t < BURN_DURATION_S) {
    // main burn — Gaussian bell shape (progressive grain regression)
    float f = t / BURN_DURATION_S;
    float v = expf(-powf(f - 0.4f, 2) / 0.18f) * 0.9f + 0.1f;
    return min(v, 1.0f);
  }

  float tt = t - BURN_DURATION_S;
  if (tt < TAILOFF_DURATION_S) {
    // exponential tail-off
    return 0.15f * expf(-tt * 0.8f);
  }

  return 0.0f;
}

// ── LED helpers ───────────────────────────────────────────────────────────────
void setLED(uint8_t brightness) {
  ledcWrite(PWM_CHANNEL_A, brightness);
  ledcWrite(PWM_CHANNEL_B, brightness);
}

void ledIdle() {
  setLED(0);
}

// Slow amber-ish pulse for ARMED state
// Called every loop iteration; uses pulsePhase accumulated over time
void ledArmedPulse(float dt_s) {
  pulsePhase += dt_s * 1.2f;  // ~1.2 Hz breathing
  if (pulsePhase > 2.0f * M_PI) pulsePhase -= 2.0f * M_PI;
  // sine 0→1→0, scaled to 20–180 brightness range (amber feel)
  float sine = (sinf(pulsePhase) + 1.0f) / 2.0f;
  uint8_t brightness = (uint8_t)(20 + sine * 160);
  setLED(brightness);
}

// Tracks thrust — full brightness white = full thrust
void ledBurnTrack(float thrustFraction) {
  uint8_t brightness = (uint8_t)(thrustFraction * 255.0f);
  // minimum glow during burn so it's visible even at tail-off start
  brightness = max(brightness, (uint8_t)10);
  setLED(brightness);
}

// 3 quick flashes for complete
void ledCompleteFlash() {
  for (int i = 0; i < 3; i++) {
    setLED(220);
    delay(120);
    setLED(0);
    delay(120);
  }
}

// ── Checksum ──────────────────────────────────────────────────────────────────
uint8_t calcChecksum(const String& s) {
  uint8_t chk = 0;
  for (int i = 0; i < s.length(); i++) chk ^= (uint8_t)s[i];
  return chk;
}

// ── Send one data packet ──────────────────────────────────────────────────────
void sendPacket(float pressure, float thrust, float temp) {
  String payload = String(seq)              + "," +
                   String(millis())         + "," +
                   String(pressure, 2)      + "," +
                   String(thrust, 2)        + "," +
                   String(temp, 2);

  uint8_t chk = calcChecksum(payload);
  Serial.println(payload + "," + String(chk));
  seq++;
}

// ── Generate idle noise (pre/post burn) ───────────────────────────────────────
void sendIdlePacket() {
  float pressure = max(0.0f, randGauss(0.0f, 1.5f));
  float thrust   = max(0.0f, randGauss(0.0f, 2.0f));
  float temp     = randGauss(25.0f, 0.5f);
  sendPacket(pressure, thrust, temp);
}

// ── Generate burn packet ──────────────────────────────────────────────────────
void sendBurnPacket() {
  float t_burn  = (millis() - fireTime) / 1000.0f;
  float bell    = burnBell(t_burn);
  thrustFrac    = bell;

  float pressure = MAX_PRESSURE_PSI * bell + randGauss(0, 3);
  float thrust   = MAX_THRUST_N     * bell + randGauss(0, 5);

  // Temperature rises with integrated thrust, cools after burn
  float frac    = min(t_burn / (BURN_DURATION_S + IGNITION_DELAY_S), 1.0f);
  float cool    = (t_burn < BURN_DURATION_S + IGNITION_DELAY_S)
                    ? 1.0f
                    : expf(-(t_burn - BURN_DURATION_S - IGNITION_DELAY_S) / 30.0f);
  float temp    = 25.0f + MAX_TEMP_C * frac * cool + randGauss(0, 1);

  pressure = max(0.0f, pressure);
  thrust   = max(0.0f, thrust);

  sendPacket(pressure, thrust, temp);

  // Auto-complete when burn is fully done
  float total_burn = IGNITION_DELAY_S + BURN_DURATION_S + TAILOFF_DURATION_S + 1.0f;
  if (t_burn > total_burn && gseState == STATE_BURN) {
    gseState = STATE_COMPLETE;
    thrustFrac = 0;
    Serial.println("STATUS:COMPLETE");
    ledCompleteFlash();
    ledIdle();
  }
}

// ── Parse incoming serial commands ────────────────────────────────────────────
void handleCommand(const String& cmd) {
  if (cmd == "PING") {
    Serial.println("PONG");

  } else if (cmd == "ARM") {
    if (gseState == STATE_IDLE || gseState == STATE_COMPLETE) {
      gseState  = STATE_ARMED;
      pulsePhase = 0;
      Serial.println("STATUS:ARMED");
    } else {
      Serial.println("ERR:INVALID_STATE");
    }

  } else if (cmd == "FIRE") {
    if (gseState == STATE_ARMED) {
      gseState = STATE_BURN;
      fireTime = millis();
      thrustFrac = 0;
      Serial.println("STATUS:BURN");
    } else {
      Serial.println("ERR:NOT_ARMED");
    }

  } else if (cmd == "SAFE") {
    gseState   = STATE_IDLE;
    thrustFrac = 0;
    ledIdle();
    Serial.println("STATUS:SAFE");

  } else if (cmd == "RESET") {
    gseState   = STATE_IDLE;
    thrustFrac = 0;
    seq        = 0;
    ledIdle();
    Serial.println("STATUS:RESET");

  } else {
    Serial.println("ERR:UNKNOWN_CMD:" + cmd);
  }
}

// ── Setup ─────────────────────────────────────────────────────────────────────
void setup() {
  Serial.begin(115200);
  while (!Serial) delay(10);

  // Configure PWM channels for both LEDs
  ledcSetup(PWM_CHANNEL_A, PWM_FREQ, PWM_RES);
  ledcSetup(PWM_CHANNEL_B, PWM_FREQ, PWM_RES);
  ledcAttachPin(LED_ONBOARD,  PWM_CHANNEL_A);
  ledcAttachPin(LED_EXTERNAL, PWM_CHANNEL_B);

  ledIdle();
  randomSeed(analogRead(34));   // float pin for entropy

  // Boot confirmation
  Serial.println("STATUS:READY");
  Serial.println("GSE_ESP32S v1.0");
}

// ── Main loop ─────────────────────────────────────────────────────────────────
void loop() {
  unsigned long now = millis();
  static unsigned long lastLedUpdate = 0;

  // ── Read serial commands ────────────────────────────────────────────────────
  if (Serial.available()) {
    String cmd = Serial.readStringUntil('\n');
    cmd.trim();
    cmd.toUpperCase();
    if (cmd.length() > 0) {
      handleCommand(cmd);
    }
  }

  // ── Send data packet at 20 Hz ───────────────────────────────────────────────
  if (now - lastPacket >= PACKET_INTERVAL_MS) {
    lastPacket = now;

    switch (gseState) {
      case STATE_IDLE:
      case STATE_COMPLETE:
        sendIdlePacket();
        break;

      case STATE_ARMED:
        sendIdlePacket();   // still send idle data while armed (sensor is live)
        break;

      case STATE_BURN:
        sendBurnPacket();
        break;
    }
  }

  // ── LED updates (independent of packet rate) ────────────────────────────────
  float dt = (now - lastLedUpdate) / 1000.0f;
  if (now - lastLedUpdate >= 16) {  // ~60 Hz LED update
    lastLedUpdate = now;

    switch (gseState) {
      case STATE_IDLE:
      case STATE_COMPLETE:
        // already set to off by state transitions
        break;

      case STATE_ARMED:
        ledArmedPulse(dt);
        break;

      case STATE_BURN:
        ledBurnTrack(thrustFrac);
        break;
    }
  }
}
