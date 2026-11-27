# 9. Troubleshooting

Most problems on the test bench were wiring, contact or soldering faults. The software has a check for each of
them; this chapter lists what we met, how it shows up and how to find the cause.

## Quick checks in order

1. **Console `status`** – the MCP23017 answers and the pins match the selection.
2. **Wiring Test → MCP pin test** – no shorts or stuck pins on the MCP23017.
3. **Wiring Test → address-line test** – every channel lands on the right switch.
4. **ShortCal** – all channels around 10 Ω, no flags.
5. **Position check** – the electrode order is found clearly (score close to 100 %).

## Faults found during bring-up

| Symptom | Cause | How it was found | Fix |
|---|---|---|---|
| S5–S8 behave like S1–S4 (or S13–S16 like S9–S12) | address line A2 of one multiplexer not connected (stuck low) | address-line test: "MUX B A2 stuck LOW" | reconnect / move the wire (A2 now on GPB4) |
| S9–S16 behave like S1–S8 | address line A3 not connected | address-line test; multimeter: A3 does not beep to the MCP pin | replace the jumper |
| Two address lines change together | short between GPA4 and GPB3 on the breadboard | MCP pin test | A2 of MUX B moved to GPB4 |
| One channel has no signal | solder bridge between S8 (pin 26) and VSS (pin 27) under the TSSOP pin | address-line test "no path on S8"; continuity S8 ↔ VSS on the bare adapter | reflow with flux and wick |
| One channel noisy, results change between runs | loose breadboard contact on an S pin | ShortCal flags "noisy / unstable"; results differ run to run | reseat the wire, solder if possible |
| MCP23017 stops answering at random | loose SDA/SCL contact, RESET not tied high | `status` reports read-back failed | tie RESET (pin 18) to 3.3 V, reseat the wires |
| All impedances shift by ~1.5 Ω between two calibrations | contact in the AD5933 ↔ D path | ShortCal comparison / drift check | fix the VOUT/VIN wiring |

## Multimeter checks

With the circuit **powered** and a channel selected:

- D (pin 28) to the selected S pin: 5–15 Ω; all other S pins open.
- A beep between an address pin and VSS/GND means the pin is connected to the MCP23017: an MCP output at 0 sinks
  to ground. A missing beep on one address pin points to an open wire.

With the circuit **unpowered** and the adapter removed from the breadboard:

- No S pin may beep to VSS, GND or a neighbouring pin. A beep here is a solder bridge.

## Messages in the software

| Message | Meaning | What to do |
|---|---|---|
| `MCP23017 not answering at 0x20` | no I²C answer | check SDA/SCL through the level shifter, 3.3 V, GND, RESET high, A0–A2 to GND |
| `I2C write FAILED - check wiring` | a selection did not reach the MCP23017 | same as above; the channel was not changed |
| `pins do NOT match the selection` | read-back differs from what was written | short on a GPIO line; run the MCP pin test |
| `Invalid gain factor: … points read exactly 0` | no signal at VIN during calibration | calibration resistor connected? multiplexers on the right channels? ADI software closed? |
| `no valid impedance … zero DFT magnitude` | open path during ShortCal or a measurement | look at the named electrode; run the address-line test |
| `Connect failed … is the ADI evaluation software still open?` | USB board locked | close the ADI software, reconnect |
| `ShortCal table is INVALID (changed: …)` | settings differ from the table | run ShortCal again or restore the settings |
| `Order differs from the wiring` | electrode wires not in the standard order | swap the wires named in the hint, or save the order |

## Image problems

| Observation | Likely reason | What helps |
|---|---|---|
| Empty tank vs. reference shows a busy pattern | automatic colour scale stretches noise | use the fixed scale (±1); check the peak value |
| Object appears at the wrong position | electrode order or direction wrong | run the position check, then the metal step |
| Rings of opposite colour around an object | large change, linear reconstruction | raise Smoothing to 0.5–0.6 |
| Whole image slightly shifted to one colour | reference too old (drift) | new empty-tank reference before the object |
| Object weak or blurred | object small, far from the electrode plane, or adjacent/opposite pattern | use *All pairs*, place the object vertically through the electrode height |
