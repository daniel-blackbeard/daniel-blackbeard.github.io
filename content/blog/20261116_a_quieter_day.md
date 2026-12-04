---
author: "Daniel Blackbeard"
date: '2026-11-16T19:00:00+01:00'
draft: false
title: 'FM Frequency Correction: A 1000x Slip'
description: "A leaky integrator for automatic frequency control on an FPGA FM receiver, a repeated typo and an estimate wrong by 1000 times."
cover:
  image: "images/hamgeek_board_detail.jpg"
  alt: "Hamgeek board zoom in"
  relative: false
tags:
- hdl
- log
---

After the day of the opera I spent a quieter one building a rudimentary automatic frequency control, a loop that corrects small tuning errors by itself. It uses a leaky integrator, a running total that slowly forgets old values, to follow the steady part of the demodulated signal. A station that is slightly off tune leaves a steady offset there, and the loop feeds a correction back into the oscillator that does the tuning.

In the final code, the integrator and its correction are a few lines of `dsp.sv`:

```systemverilog
assign phase_step_corrected = cfg0[0] ? phase_step + mpx_data_lowfreq : phase_step;
// ...
logic signed [31:0] mpx_data_accum;
always_ff @(posedge clk) begin
    if(disc_done) mpx_data_accum <= mpx_data_accum + mpx_data - (mpx_data_accum >>> 15);
end
assign mpx_data_lowfreq = mpx_data_accum >>> 7;
```

The previous session had suffered from one mistyped signal name in the data path. This one had the same class of typo in a different signal, the accumulator this time. It is a recurring failure of typing a name quickly from memory instead of copying one already known to be correct.

***

Mid-design, a rough ceiling for the loop's largest correction was estimated at about 0.23 Hz and accepted without a check. When the real numbers were later run in Python, the figure was about 229 Hz. The estimate was wrong by a factor of 1000, which is a good reason to compute a figure before building on it.

***

For the size of the correction range I used a physical limit instead of "more is better". The receiver's channel filter passes frequencies up to a point and rejects them beyond another, roughly 130 to 272kHz. Past that boundary the wanted station's energy has been removed before the discriminator (the audio extraction stage) ever sees it, so extra correction gain has nothing left to steer towards.

A direct consequence pleased me. The oscillator's frequency is set by a 32-bit number, and the shift amount chosen for the loop translates into how many of those bits I have to get right by hand, call it a nine-bit tolerance. Earlier I had computed the setting for 99.9MHz exactly, to the last bit. With the loop doing the fine correction, that precision no longer matters, and a good guess is enough.
