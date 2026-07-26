/*
  gse_fake_sensor.ino
  ───────────────────
  Flash on any Arduino / ESP32 / MKR board.
  Sends a realistic 20s burn profile over USB Serial at 115200 baud, 20 Hz.

  Packet format (one line per 50 ms):
    SEQ,TIMESTAMP_MS,PRESSURE_PSI,THRUST_N,TEMP_C,CHECKSUM\n

  CHECKSUM = XOR of all bytes before the last comma.

  When RYLR998 arrives:
    - It appears as a COM port too
    - Change serial.port in config/config.yaml to that port
    - Packet format stays identical — zero code changes needed
*/

unsigned long seq = 0;
unsigned long fireTime = 0;
bool burning = false;

void setup() {
  Serial.begin(115200);
  while (!Serial) delay(10);
  delay(500);
  fireTime = millis() + 3000;  // start burn 3s after boot
}

void loop() {
  unsigned long now = millis();

  if (!burning && now >= fireTime) {
    burning = true;
    fireTime = now;
  }

  float pressure = 0, thrust = 0, temp = 25;

  if (burning) {
    float t = (now - fireTime) / 1000.0;
    float bell = 0;

    if (t < 0.5) {
      bell = (t / 0.5) * 0.3;
    } else if (t < 20.0) {
      float f = (t - 0.5) / 19.5;
      bell = exp(-pow(f - 0.4, 2) / 0.18) * 0.9 + 0.1;
    } else if (t < 28.0) {
      bell = 0.15 * exp(-(t - 20.0) * 0.8);
    }

    pressure = 1200.0 * bell + randG(0, 3);
    thrust   = 2550.0 * bell + randG(0, 5);
    float frac = min(t / 20.0, 1.0);
    float cool = t < 20.0 ? 1.0 : exp(-(t - 20.0) / 30.0);
    temp = 25.0 + 250.0 * frac * cool + randG(0, 1);
  }

  String pkt = String(seq)       + "," +
               String(now)       + "," +
               String(pressure, 2) + "," +
               String(thrust, 2)   + "," +
               String(temp, 2);

  uint8_t chk = 0;
  for (int i = 0; i < pkt.length(); i++) chk ^= (uint8_t)pkt[i];

  Serial.println(pkt + "," + String(chk));
  seq++;
  delay(50);
}

float randG(float mean, float std) {
  float u1 = (float)random(1, 1000000) / 1000000.0;
  float u2 = (float)random(1, 1000000) / 1000000.0;
  return mean + std * sqrt(-2.0 * log(u1)) * cos(2.0 * PI * u2);
}
