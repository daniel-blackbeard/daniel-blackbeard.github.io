---
author: "Daniel Blackbeard"
date: '2026-09-21T19:00:00+02:00'
lastmod: '2026-12-04T08:00:00+01:00'
draft: false
title: 'AD9361 RX Synthesiser: Getting Lock'
description: "Bringing up the AD9361 RX synthesiser: a frozen LVDS link, a state machine stuck in ALERT, fractional LO dividers and the first live samples."
cover:
  image: "images/fpga_boards_and_leds.jpg"
  alt: "HamGeek Zynq-7020 SDR board and Arty A7 FPGA board with two LEDs"
  relative: false
tags:
- hdl
- log
---

Two weeks earlier I had [hit a wall](/blog/20260919_bbpll_lock_and_the_wall/): the AD9361 radio chip would reach its `ALERT` state, a sort of standby, and nothing I did pushed it into real receive. That needed a second frequency synthesiser, the one producing the receive local oscillator (the tone used for tuning), which I had never programmed. This is the day the wall came down, the longest single day of the project up to then.

It started as a scope question. The receive link kept losing lock, and the firmware would then appear to crash, ignoring queries on the serial port. The obvious fix on the FPGA side was to calibrate the sampling delay with `IDELAYE2` and `IDELAYCTRL`, built-in blocks that shift an incoming signal by tiny adjustable steps. A cheaper idea came first: the chip has its own coarse delay register, `REG_RX_CLOCK_DATA_DELAY`, which could be tried by hand over SPI (its serial control link) without touching the hardware design. I set the protocol:

> 1. Ping the board and verify it's still awake.
> 2. Send SPI commands by hand, checking that the error count stays stable via my AXI CDC status

The plan relied on something I was not yet taking for granted, that SPI commands could be sent through JTAG, the debug port that reaches into the chip from outside. That was settled by reading a register written once at boot and never again, and then a status bit set only by hardware, `BBPLL_LOCK`, which software never writes. Both read back correctly, so the method was not simply echoing my own writes back at me. It is a small exchange that holds much of this project's discipline: check the instrument before trusting what it says.

***

The sweep, first 18 and then 22 settings across the full range of the delay register, had exactly no effect. It was a well verified negative result, and it sent the investigation to the raw signal. I added debug taps that read the state of the link's wires before any decoding or gating.

What they showed was worse than misalignment. A signal that is merely offset still toggles, and delay steps could fix it. The frame and data lines were frozen, identical bit for bit over 20 consecutive samples, while a heartbeat counter on the same clock kept counting. The sampling clock was alive and the signal was dead.

I stopped and did some research, since something in my configuration of the chip was obviously wrong. It turned up that `ENABLE_RX_DATA_PORT_FOR_CAL`, the setting my test mode had relied on to force receive data on, was dead code. It had never worked, and the apparently working test mode had been an illusion.

One more experiment settled it. A full power cycle and fresh start-up reproduced the same brief burst followed by a freeze, with a different frozen value every time: 133, then 27, then 38. A real, repeatable pattern would lock to the same sequence after every reset. The earlier "valid" readings had been passing noise, and there had never been genuine data. The missing lock was also what made my AXI peripheral hang the firmware.

***

In parallel, hours of separate reading, from ADI's FAQ on the chip's self-test, the register map reference, the datasheet and an EngineerZone forum thread, had produced a proposal: step the chip's state machine, which ADI calls the ENSM, from `WAIT` to `ALERT` to `RX` over SPI using a bit named `FORCE_RX_ON`.

I checked it against the reference driver in the project's documentation. The status register, `REG_STATE`, had read `0x05`, meaning `ALERT`, in every capture all day. The chip had never left it. The driver function `ad9361_ensm_set_state()` showed why: reaching receive requires `FORCE_RX_ON`, and the calibration setting is no substitute. Writing `FORCE_RX_ON` still did not move the state, though. The status register of the receive synthesiser's oscillator read `0x00`, not locked. The chip was refusing the transition because it depended on a synthesiser that had never been programmed. The frozen signal, the dead setting and the failed forced transition were all one cause. I was not even expecting a pure digital test to need the local oscillator.

What followed was a derivation from first principles, register by register, against the driver functions for synthesiser calibration and divider arithmetic, with the same care as the [earlier PLL bring-up](/blog/20260919_bbpll_lock_and_the_wall/). One assumption was corrected on the way. I had taken it that the 40MHz reference was doubled to 80MHz for this path, and decoding the bits actually written showed a straight 40MHz pass-through, which changes every figure downstream.

The final numbers for a 98MHz oscillator were a divider of 5 after the voltage-controlled oscillator, an integer divider of 156 and a fractional part of 6710874. A fractional synthesiser can land between whole multiples of its reference by mixing divider values, and this word sets the mix. I verified the figures by hand on the real board and they worked first time. The oscillator locked immediately and `REG_STATE` moved from `0x05` to `0x08`, genuine receive. With the chip's built-in self-test armed, the received data changed on every sample across more than 20 consecutive polls. After three weeks of work, the digital receive path was alive.

The state change itself is a single write at the end of the common start-up routine:

```c
ad9361_spi_write(AD9361_REG_ENSM_CONFIG_1,
                  AD9361_LEVEL_MODE | AD9361_TO_ALERT | AD9361_FORCE_RX_ON);
```

***

With a real signal flowing, I repeated the coarse delay sweep that had done nothing at the start of the day. This time it found a sharp boundary. Below one setting the frame pattern stayed dead and an error counter ran freely. Above it the pattern settled, the errors stopped, and a counter of valid samples ran fast enough to wrap its 8-bit range between two readings 300 milliseconds apart. The experiment and the code were unchanged; there was finally something real for them to align.

Planning the permanent version, my first draft put the whole synthesiser start-up inside mission mode (reception of real radio waves), behind a console command. I caught that it was wrong. These settings are needed both there and in test mode, where the chip generates a pseudo-random sequence or a tone internally, so the common routine now always runs at boot. The day had just proved the point: reaching the receive state is what unblocked the test data. The functions `enter_test_mode()` and `enter_mission_mode()` shrank to their one specific step each.

I finished by adding console commands to read the receive diagnostic counters, previously visible only through JTAG, and by removing debug scaffolding that had outlived its bugs. It was a fun day.
