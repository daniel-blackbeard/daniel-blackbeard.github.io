---
author: "Daniel Blackbeard"
date: '2026-09-19T19:00:00+02:00'
lastmod: '2026-12-04T08:00:00+01:00'
draft: false
title: 'AD9361 BBPLL: Lock, Then a Wall'
description: "Locking the AD9361 baseband PLL from a bare-metal Zynq-7020: a clobbered default bit, a missed XO bypass, and a missing RX synthesiser."
cover:
  image: "images/hamgeek_board_FSM.jpg"
  alt: "HamGeek Zynq-7020 SDR development board with AD9361 transceiver and DDR3"
  relative: false # To use relative path for cover image, used in hugo Page-bundles
tags:
- hdl
- log
---

With the console finally stable, I could start on the part of this project I care about most: getting real samples out of the AD9361 radio chip. The first step was to connect `ad9361_if_rx.sv`, my receive-only block for the chip's LVDS link (fast data sent as small voltage differences over wire pairs). Before it could do anything, the chip's digital side and its converters needed a clock.

That clock comes from the BBPLL, the chip's baseband phase-locked loop, a circuit that generates a fast stable frequency from a slower reference. On this board it had to lock, meaning settle on the right frequency, at 960MHz from a 40MHz reference. The datasheet was my friend up to a point. It is a huge document, yet it misses some of the low-level details I wished it had. The only thing left was to write a start-up routine to the best of my understanding and send it over SPI, the simple serial control link, checking it against the reference driver.

Two bugs came out of that check before either cost me debugging time on the hardware.

A register called `REF_DIVIDE_CONFIG_1_DFLT` holds a bit that is set when the chip powers on, and my full-byte write over the UART console silently cleared it. The result was nasty and quiet: the lock flag, `BBPLL_LOCK`, would never rise however often I repeated the calibration of the oscillator, because part of the reference path had been zeroed by a write that was never meant to touch it. Writing a whole byte to a register with meaningful default bits looks harmless until it is not.

The other was a missed `XO_BYPASS` setting. This board feeds the chip an external reference clock instead of using a crystal (a small quartz resonator) of its own, and the default clock settings assume the crystal. The driver source made that assumption visible in a way the datasheet's field descriptions had not.

In the final code, both settings are explicit in `main.c`:

```c
ad9361_spi_write(AD9361_REG_REF_DIVIDE_CONFIG_1,
                  AD9361_REF_DIVIDE_CONFIG_1_DFLT | AD9361_RX_REF_RESET_BAR);
ad9361_spi_write(AD9361_REG_REF_DIVIDE_CONFIG_2, 0x73u);
ad9361_spi_write(AD9361_REG_CLOCK_ENABLE,
                  AD9361_DIGITAL_POWER_UP | AD9361_CLOCK_ENABLE_DFLT |
                  AD9361_BBPLL_ENABLE | AD9361_XO_BYPASS);
```

***

With both fixed, I checked the chain of clock dividers on real hardware with a very plain instrument: an LED driven by a counter on `dsp_clk`, the signal processing clock, and a stopwatch to measure the blink period. Two configured rates, 15MHz and 30MHz, matched the divider arithmetic to within measurement noise. An LED blinking at the rate you calculated is a surprisingly hard thing to fake.

Then I hit the wall. The chip has a state machine, a fixed set of operating modes it steps between, and its status register, `REG_STATE`, reached `ALERT` (`0x05`), exactly where I expected it at this stage. Going further, to the `RX` (receive) state, needed a second PLL that I had not touched at all: the synthesiser for the receive local oscillator, the tone the radio mixes with the antenna signal to tune it.

I left the function `enter_mission_mode()` in my firmware as a deliberately empty stub, with the sequence as far as I knew it written in a comment instead of in code I was not ready to trust. Mission mode is my name for receiving real radio signals; test mode uses data generated inside the chip. Test mode seemed to work, because a setting called `ENABLE_RX_DATA_PORT_FOR_CAL` appeared to force the receive data port on without any change of state. It was good enough to keep testing the digital interface while the synthesiser waited.

Two weeks later that setting turned out to have been doing nothing at all.
