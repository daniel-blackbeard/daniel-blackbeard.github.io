---
author: "Daniel Blackbeard"
date: '2026-11-07T19:00:00+01:00'
draft: false
title: 'AD9361 Mission Mode: First Antenna Signal'
description: "First real antenna signal on a Zynq and AD9361 receiver: a rate collapse caused by a reset pin, and an RF input that was never enabled."
cover:
  image: "images/scope_idle.jpg"
  alt: "A siglent scope on idle state"
  relative: false
tags:
- hdl
- log
---

The day began with a mixer whose outputs went nowhere and ended with a working radio: a real signal from the antenna on a live spectrum display, and a gain slider that audibly did something to it. In between was one of the longer single-day hunts of the project, and almost none of the fixes were where the symptoms first pointed. The mixer, which shifts the chosen frequency down to zero, needed its outputs connected, the FIR filter (a weighted sum of recent samples) needed redesigning to share work between the I and Q halves of the signal, and none of it had run on hardware.

First came a pleasant puzzle: how to prove on real silicon that the oscillator and mixer rotate the signal correctly, with no spectrum analyser and no known station to compare against. The radio chip's built-in test tone sits at a precisely known frequency, set by its own configuration. I set my oscillator to the same frequency in the opposite direction. If the mixer was doing its sums correctly, the tone should land exactly at zero frequency, a steady value. It did.

***

Then I added control of the receive gain, a necessary step nobody had done, since the chip ships with no gain table at all. Right after loading the new code, the sample stream, a steady 9.6MB/s or so minutes before, fell to about 191 packets per second, a 46-fold drop. Switching into mission mode (reception of real signals) changed nothing, and writes over the serial port seemed not to land.

I first suspected the new gain code, perhaps a missing settling pulse that the reference driver describes. Adding it changed nothing. I then removed the entire new block from the build with `#if 0`, rebuilt, reloaded and measured again: exactly 191 packets per second. The new code was innocent. So was a real bug found around the same time in the PC console, where a fresh serial connection could receive two unrequested debug words from boot as part of its first reply and stay out of step for ever after.

The cause was one layer up. I had been reloading only the program over JTAG, the debug port, several times in a row, which is quick when only the C code changes. The chip's reset pin, `RESETB`, is driven by a register in the FPGA logic that such a reload never touches. The firmware only ever releases the pin and never pulls it low first. Across those reloads the radio chip had been running on whatever degraded analogue and PLL state (its clock generators) an earlier bad boot had left, and no amount of correct reconfiguration could repair that without a real reset.

Loading the full FPGA configuration, which does reset the pin, plus a power cycle (needed anyway, because live reprogramming had wedged the processor's debug port for the third time) brought the rate back to 9.6MB/s, better than a figure from earlier that day which I had accepted as the real rate. That one, too, had been measured on a chip in a degraded state. A tool that reloads quickly does not necessarily reset everything.

***

With the rate restored, signals from the antenna were still weak, while the test tone, moved about freely by my oscillator, looked perfectly healthy. The difference was the clue. The tone is injected digitally, after the whole analogue radio front end, so a weakness affecting only real signals had to lie in the analogue path. The register that selects which physical receive pins are electrically active had never been written by my firmware, in the entire history of the project. One write of the standard balanced setting, used on essentially every AD9361 reference board, and real signal appeared. The gain slider visibly worked and the spectrum showed real filtered content for the first time.

In the final code, it is one line of the start-up routine:

```c
ad9361_spi_write(AD9361_REG_INPUT_SELECT, AD9361_INPUT_SELECT_RX1A_RX2A_BALANCED);
```

Twice in one day the evidence pointed one layer away from the fault. A collapse that began right after a firmware change was a reset problem, and a tone that worked while real signals did not was pointing at the analogue input, even though at first it seemed to clear it. The session closed with the rate dropping again, and I have no explanation for that yet.
