# 4. Arduino firmware

The Arduino runs `mux_test/mux_test.ino`. It has one job: translate short text commands from the PC into
register writes on the MCP23017, and report back what it did. All measurement logic is in the PC software.

## Interface

| Setting | Value |
|---|---|
| Port | USB serial, 115200 baud, 8N1 |
| Line ending | newline (`\n`), `\r\n` is accepted too |
| Commands | case-insensitive, at most 32 characters per line |
| I²C | 100 kHz (safe through the level shifter), 25 ms timeout so a stuck bus cannot freeze the Arduino |
| MCP23017 address | 0x20 (A0–A2 tied to GND) |

## Commands

| Command | Action | Reply |
|---|---|---|
| `a1` … `a16` | select S1…S16 on MUX A | `MUX A -> S5   measure D (pin 28) <-> S5 (pin 23)  expect ~5-15 ohm, other S = OL` |
| `b1` … `b16` | select S1…S16 on MUX B | same for MUX B |
| `a0`, `aoff`, `b0`, `boff` | switch one multiplexer off (EN low) | `MUX A -> OFF (EN low)` |
| `off` | both multiplexers off | two `OFF` lines |
| `status` | print the selection and read the MCP23017 port registers back | `Read-back GPIOA = … GPIOB = …` and `Pins match the selection: OK` or a warning |
| `scan a`, `scan b`, `scan` | step through S1…S16 (any key stops) | one line per channel |
| `delay <ms>` | time per channel during a scan (100–60000 ms, default 3000) | `Scan delay = … ms` |
| `i2c` | scan the I²C bus | list of addresses |
| `pintest` | MCP23017 pin test, used by the Wiring Test tab | `PT …` lines, see below |
| `help` | command list | |

A selection is only confirmed (`MUX A -> S5`) when the I²C write reached the MCP23017. If it fails the old
channel is kept and the reply is `I2C write FAILED - check wiring (MUX A unchanged)`. The software counts
these failures and stops a running test when one occurs.

The reply also tells which package pins to probe with a multimeter: D is pin 28 of the ADG1606 and the
selected source pin is given in brackets. With the channel selected, D to S*k* should read 5–15 Ω and every
other S pin open.

## Channel code

For channel S*k* the 4-bit code *k* − 1 is written to A3…A0 and EN is set high:

| Channel | A3 A2 A1 A0 | Channel | A3 A2 A1 A0 |
|---|---|---|---|
| S1 | 0000 | S9 | 1000 |
| S2 | 0001 | S10 | 1001 |
| S3 | 0010 | S11 | 1010 |
| S4 | 0011 | S12 | 1011 |
| S5 | 0100 | S13 | 1100 |
| S6 | 0101 | S14 | 1101 |
| S7 | 0110 | S15 | 1110 |
| S8 | 0111 | S16 | 1111 |

The bit position of each signal on the MCP23017 port is set in two tables at the top of the sketch
(`MUXA_BITS`, `MUXB_BITS`, order EN, A0, A1, A2, A3). The software has the same tables in `config.py`; both
must match the wiring. With these tables, for example, MUX A on S5 writes `1001 0000` (0x90) to port A:
EN on GPA7 and A2 on GPA4.

## MCP23017 register use

| Register | Address | Use |
|---|---|---|
| IODIRA / IODIRB | 0x00 / 0x01 | all pins outputs in normal operation |
| GPPUA / GPPUB | 0x0C / 0x0D | pull-ups, only during the pin test |
| GPIOA / GPIOB | 0x12 / 0x13 | read-back of the pin levels (`status`, `pintest`) |
| OLATA / OLATB | 0x14 / 0x15 | output latches written for every selection |

At start-up the latches are cleared **before** the pins are made outputs, so both multiplexers start with EN
low and no electrode is connected. If the MCP23017 does not answer at start-up, the sketch prints what to
check and tries again on the next command.

## Pin-test protocol

`pintest` is used by the MCP pin test on the Wiring Test tab. It prints raw port read-backs; the analysis is
done by the software.

```
PT BEGIN
PT PULLUP <A> <B>          all 16 pins input with pull-up
PT LOW <pin> <A> <B>       only <pin> output low, others input with pull-up (16 lines)
PT HIGH <pin> <A> <B>      all pins output, only <pin> high (16 lines)
PT END
```

`<pin>` is 0–7 for GPA0–GPA7 and 8–15 for GPB0–GPB7; `<A>` and `<B>` are the decimal values of GPIOA and
GPIOB. From these 33 readings the software finds pins shorted to ground, pins shorted to each other and outputs
that cannot drive high. GPA7 and GPB7 are output-only on current MCP23017 parts, so their input readings are
ignored. During the test the multiplexers see changing codes; the test ends with both switched off.

## Uploading

The **Multiplexer** tab compiles and uploads the sketch with arduino-cli (board selectable: Uno, Nano,
Nano with old bootloader, Mega 2560). The serial connection is closed for the upload and reopened afterwards.
The sketch can also be uploaded with the Arduino IDE; it only uses the built-in `Wire` library.
