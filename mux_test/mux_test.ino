/*
  MUX TEST - 1 x MCP23017 (0x20) + 2 x ADG1606   (breadboard test wiring)

  MCP23017: A0, A1, A2 = GND  -> I2C address 0x20, RESET (pin 18) = 3.3 V
  Arduino A4 (SDA) / A5 (SCL) -> level shifter (HV side) -> MCP23017 SDA / SCL

  MUX A (port A)                 MUX B (port B)
    GPA7 -> EN                     GPB0 -> EN
    GPA6 -> A0                     GPB1 -> A0
    GPA5 -> A1                     GPB2 -> A1
    GPA4 -> A2                     GPB4 -> A2   (moved from GPB3)
    GPA3 -> A3                     GPB5 -> A3   (moved from GPB4)

  NOTE: This is the BREADBOARD wiring. The PCB schematic uses a different
  pin order (U5: GPA3 = EN1, GPA4..7 = A0..A3) - change the bit table below
  when you move to the PCB.

  Serial Monitor: 115200 baud, line ending "Newline" (or "Both NL & CR")
  Commands (not case-sensitive):
    a1 .. a16     select S1..S16 on MUX A        a0 / aoff   MUX A off
    b1 .. b16     select S1..S16 on MUX B        b0 / boff   MUX B off
    off           both muxes off
    scan a        step MUX A through S1..S16 (any key stops)
    scan b        step MUX B through S1..S16
    scan          MUX A, then MUX B
    delay 3000    time per channel during scan, in ms (default 3000)
    status        show what is selected + read back the MCP23017 pins
    i2c           scan the I2C bus
    pintest       MCP23017 pin test (pull-up / bridge / drive), used by the app's Wiring Test
    help          show this list
*/

#include <Wire.h>

const uint8_t MCP_ADDR = 0x20;

// MCP23017 registers (IOCON.BANK = 0, power-on default)
const uint8_t IODIRA = 0x00;
const uint8_t IODIRB = 0x01;
const uint8_t GPIOA  = 0x12;
const uint8_t GPIOB  = 0x13;
const uint8_t OLATA  = 0x14;
const uint8_t OLATB  = 0x15;
const uint8_t GPPUA  = 0x0C;
const uint8_t GPPUB  = 0x0D;

// Bit positions on each port: { EN, A0, A1, A2, A3 }
const uint8_t MUXA_BITS[5] = { 7, 6, 5, 4, 3 };   // port A
const uint8_t MUXB_BITS[5] = { 0, 1, 2, 4, 5 };   // port B (A2 -> GPB4, A3 -> GPB5: rewired)

// ADG1606 package pin of each source S1..S16 (D = pin 28) - handy for the multimeter
const uint8_t S_PIN[17] = { 0, 19, 20, 21, 22, 23, 24, 25, 26, 11, 10, 9, 8, 7, 6, 5, 4 };

int chA = 0;                       // 0 = off, 1..16 = S1..S16
int chB = 0;
unsigned long scanDelayMs = 3000;
bool mcpOk = false;

// ---------- low level ----------
bool writeReg(uint8_t reg, uint8_t val) {
  Wire.beginTransmission(MCP_ADDR);
  Wire.write(reg);
  Wire.write(val);
  return Wire.endTransmission() == 0;
}

int readReg(uint8_t reg) {
  Wire.beginTransmission(MCP_ADDR);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return -1;
  if (Wire.requestFrom(MCP_ADDR, (uint8_t)1) != 1) return -1;
  return Wire.read();
}

// Build the port byte for one mux: ch = 0 -> EN low (all switches off)
uint8_t portValue(const uint8_t bits[5], int ch) {
  if (ch < 1 || ch > 16) return 0;
  uint8_t code = ch - 1;           // S1 = 0000 ... S16 = 1111
  uint8_t v = 1 << bits[0];        // EN high
  for (uint8_t i = 0; i < 4; i++) {
    if (code & (1 << i)) v |= 1 << bits[i + 1];
  }
  return v;
}

bool applyA() { return writeReg(OLATA, portValue(MUXA_BITS, chA)); }
bool applyB() { return writeReg(OLATB, portValue(MUXB_BITS, chB)); }

// ---------- printing ----------
void printBin8(uint8_t v) {
  for (int i = 7; i >= 0; i--) Serial.print((v >> i) & 1);
}

void printMux(char name, int ch) {
  Serial.print(F("MUX "));
  Serial.print(name);
  Serial.print(F(" -> "));
  if (ch == 0) {
    Serial.println(F("OFF (EN low)"));
  } else {
    Serial.print(F("S"));
    Serial.print(ch);
    Serial.print(F("   measure D (pin 28) <-> S"));
    Serial.print(ch);
    Serial.print(F(" (pin "));
    Serial.print(S_PIN[ch]);
    Serial.println(F(")  expect ~5-15 ohm, other S = OL"));
  }
}

void printStatus() {
  printMux('A', chA);
  printMux('B', chB);
  int a = readReg(GPIOA);
  int b = readReg(GPIOB);
  if (a < 0 || b < 0) {
    Serial.println(F("Read-back FAILED - MCP23017 not answering (check SDA/SCL, 3.3 V, GND, RESET)"));
    return;
  }
  Serial.print(F("Read-back  GPIOA = "));
  printBin8(a);
  Serial.print(F("   GPIOB = "));
  printBin8(b);
  Serial.println();
  uint8_t wantA = portValue(MUXA_BITS, chA);
  uint8_t wantB = portValue(MUXB_BITS, chB);
  if ((uint8_t)a == wantA && (uint8_t)b == wantB) Serial.println(F("Pins match the selection: OK"));
  else Serial.println(F("WARNING: pins do NOT match the selection (short on a GPIO line?)"));
}

void printHelp() {
  Serial.println(F("Commands: a1..a16  b1..b16  a0/aoff  b0/boff  off"));
  Serial.println(F("          scan a | scan b | scan   delay <ms>   status   i2c   pintest   help"));
}

void i2cScan() {
  Serial.println(F("I2C scan:"));
  uint8_t found = 0;
  for (uint8_t addr = 1; addr < 127; addr++) {
    Wire.beginTransmission(addr);
    if (Wire.endTransmission() == 0) {
      Serial.print(F("  device at 0x"));
      if (addr < 16) Serial.print('0');
      Serial.println(addr, HEX);
      found++;
    }
  }
  if (found == 0) Serial.println(F("  nothing found"));
}

// ---------- pin test ----------
// Prints raw read-backs; the app analyses them. Muxes see random codes during the test - it ends with both OFF.
//   PT PULLUP <A> <B>        all 16 pins input + pull-up
//   PT LOW <pin> <A> <B>     only <pin> output LOW, others input + pull-up   (finds shorts between lines)
//   PT HIGH <pin> <A> <B>    all outputs, only <pin> HIGH                     (finds stuck / shorted outputs)
void printPT(const __FlashStringHelper *tag, int pin) {
  int a = readReg(GPIOA), b = readReg(GPIOB);
  Serial.print(F("PT ")); Serial.print(tag);
  if (pin >= 0) { Serial.print(' '); Serial.print(pin); }
  Serial.print(' '); Serial.print(a);
  Serial.print(' '); Serial.println(b);
}

void pinTest() {
  Serial.println(F("PT BEGIN"));
  writeReg(OLATA, 0x00); writeReg(OLATB, 0x00);
  writeReg(GPPUA, 0xFF); writeReg(GPPUB, 0xFF);
  writeReg(IODIRA, 0xFF); writeReg(IODIRB, 0xFF);
  delay(5);
  printPT(F("PULLUP"), -1);
  for (int pin = 0; pin < 16; pin++) {          // 0..7 = GPA0..7, 8..15 = GPB0..7
    uint8_t da = 0xFF, db = 0xFF;
    if (pin < 8) da &= ~(1 << pin); else db &= ~(1 << (pin - 8));
    writeReg(IODIRA, da); writeReg(IODIRB, db);
    delay(3);
    printPT(F("LOW"), pin);
  }
  writeReg(GPPUA, 0x00); writeReg(GPPUB, 0x00);
  writeReg(IODIRA, 0x00); writeReg(IODIRB, 0x00);
  for (int pin = 0; pin < 16; pin++) {
    writeReg(OLATA, pin < 8 ? (1 << pin) : 0);
    writeReg(OLATB, pin >= 8 ? (1 << (pin - 8)) : 0);
    delay(3);
    printPT(F("HIGH"), pin);
  }
  chA = 0; chB = 0;
  writeReg(OLATA, 0x00); writeReg(OLATB, 0x00);
  Serial.println(F("PT END"));
  printMux('A', chA); printMux('B', chB);
}

// ---------- scan ----------
// returns false if the user pressed a key to stop
bool scanMux(char name) {
  Serial.print(F("Scanning MUX "));
  Serial.print(name);
  Serial.print(F(", "));
  Serial.print(scanDelayMs);
  Serial.println(F(" ms per channel. Send any key to stop."));
  for (int ch = 1; ch <= 16; ch++) {
    bool ok;
    if (name == 'A') { chA = ch; ok = applyA(); }
    else             { chB = ch; ok = applyB(); }
    if (!ok) { Serial.println(F("I2C write FAILED - check wiring, scan stopped")); return false; }
    printMux(name, ch);
    unsigned long t0 = millis();
    while (millis() - t0 < scanDelayMs) {
      if (Serial.available()) {
        delay(20);                 // let the rest of the line arrive
        while (Serial.available()) Serial.read();
        Serial.println(F("Scan stopped - channel stays selected."));
        return false;
      }
    }
  }
  if (name == 'A') { chA = 0; applyA(); }
  else             { chB = 0; applyB(); }
  printMux(name, 0);
  return true;
}

// ---------- command parser ----------
void handleCommand(String cmd) {
  cmd.trim();
  cmd.toLowerCase();
  if (cmd.length() == 0) return;

  if (!mcpOk && cmd != "i2c" && cmd != "help") {
    // try again in case it was connected after start-up
    mcpOk = writeReg(OLATA, 0x00) && writeReg(OLATB, 0x00) &&
            writeReg(IODIRA, 0x00) && writeReg(IODIRB, 0x00);
    if (!mcpOk) {
      Serial.println(F("MCP23017 not answering at 0x20 - check wiring, then try again."));
      return;
    }
    chA = 0; chB = 0;
  }

  if (cmd == "help")   { printHelp(); return; }
  if (cmd == "status") { printStatus(); return; }
  if (cmd == "i2c")    { i2cScan(); return; }
  if (cmd == "pintest") { pinTest(); return; }
  if (cmd == "off") {
    chA = 0; chB = 0;
    bool ok = applyA() & applyB();
    printMux('A', chA); printMux('B', chB);
    if (!ok) Serial.println(F("I2C write FAILED - check wiring"));
    return;
  }
  if (cmd.startsWith("delay")) {
    long ms = cmd.substring(5).toInt();
    if (ms >= 100 && ms <= 60000) {
      scanDelayMs = ms;
      Serial.print(F("Scan delay = "));
      Serial.print(scanDelayMs);
      Serial.println(F(" ms"));
    } else {
      Serial.println(F("Use: delay 100 .. 60000"));
    }
    return;
  }
  if (cmd.startsWith("scan")) {
    String which = cmd.substring(4);
    which.trim();
    if (which == "a")      scanMux('A');
    else if (which == "b") scanMux('B');
    else if (which == "")  { if (scanMux('A')) scanMux('B'); }
    else Serial.println(F("Use: scan a | scan b | scan"));
    return;
  }

  char m = cmd.charAt(0);
  if (m == 'a' || m == 'b') {
    String rest = cmd.substring(1);
    rest.trim();
    int ch = -1;
    if (rest == "off") ch = 0;
    else if (rest.length() > 0 && rest.length() <= 2 && isDigit(rest.charAt(0)) &&
             (rest.length() == 1 || isDigit(rest.charAt(1)))) ch = rest.toInt();
    if (ch >= 0 && ch <= 16) {
      // only confirm ("MUX A -> S5") when the write really reached the MCP23017
      if (m == 'a') {
        int old = chA; chA = ch;
        if (applyA()) printMux('A', chA);
        else { chA = old; Serial.println(F("I2C write FAILED - check wiring (MUX A unchanged)")); }
      } else {
        int old = chB; chB = ch;
        if (applyB()) printMux('B', chB);
        else { chB = old; Serial.println(F("I2C write FAILED - check wiring (MUX B unchanged)")); }
      }
      return;
    }
  }
  Serial.print(F("Unknown command: "));
  Serial.println(cmd);
  printHelp();
}

// ---------- setup / loop ----------
void setup() {
  Serial.begin(115200);
  Wire.begin();
  Wire.setClock(100000);           // 100 kHz, safe through the level shifter
  Wire.setWireTimeout(25000, true); // a stuck bus (loose SDA/SCL) must not freeze the Arduino
  delay(100);

  Serial.println();
  Serial.println(F("=== MUX TEST: MCP23017 @0x20 + 2 x ADG1606 ==="));

  // Order matters: latch = 0 first, THEN make the pins outputs,
  // so both muxes start with EN low (all switches off).
  mcpOk = writeReg(OLATA, 0x00) && writeReg(OLATB, 0x00) &&
          writeReg(IODIRA, 0x00) && writeReg(IODIRB, 0x00);

  if (mcpOk) {
    Serial.println(F("MCP23017 found at 0x20. Both muxes OFF."));
  } else {
    Serial.println(F("MCP23017 NOT found at 0x20!"));
    Serial.println(F("Check: SDA/SCL through the level shifter, MCP VDD = 3.3 V, GND common,"));
    Serial.println(F("       RESET (pin 18) = 3.3 V, A0-A2 = GND."));
    i2cScan();
  }
  printHelp();
}

void loop() {
  static String line;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      if (line.length() > 0) {
        handleCommand(line);
        line = "";
      }
    } else if (line.length() < 32) {
      line += c;
    }
  }
}
