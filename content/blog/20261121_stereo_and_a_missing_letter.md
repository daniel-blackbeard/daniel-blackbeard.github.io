---
author: "Daniel Blackbeard"
date: '2026-11-21T19:00:00+01:00'
draft: false
title: 'FM Stereo on FPGA: One Missing Letter'
description: "Building FM stereo and RDS demodulation with a Costas loop on an FPGA: an unreproducible stall and a bug caused by one missing letter."
cover:
  image: "images/rtl_pll_module.jpg"
  alt: "RTL of a PLL module"
  relative: false
tags:
- hdl
- log
---

Over two days and a night I took the receiver from no stereo at all to a genuinely locking, audible stereo signal, and the fix that mattered most turned out to be one character long.

FM stereo is built around a faint 19kHz pilot tone. The receiver must reconstruct that tone exactly in order to separate the left and right channels and to decode RDS, the data stream carrying a station's name. The tool for this is a Costas loop, a feedback circuit that steers a local oscillator until it matches the incoming one in step. Mine drives three oscillators while sharing one CORDIC (the angle calculator), each taking its turn.

Early on, a diagnostic build left the radio chip detuned after reprogramming. No packets arrived, there was no audio, and the meter read 0.00MB/s. I joked that I had become a reverse King Midas: every time I touched the board, the signal got worse. The way out was to stop guessing with more slow hardware builds and check things in simulation.

***

On one boot the demodulator's "output ready" signal stopped dead after exactly four pulses. On the very next boot, with no change to the design, it ran perfectly for over 500,000. I ran three careful simulations: the loop alone with a real pilot tone, the loop alone with pure noise, and the whole real chain (rate reduction, filter, CORDIC, the second rate reduction and the loop) at realistic timing. All three ran clean. The stall never came back and was never explained. My best guess is a race while the recovered clock was first locking, appearing only under unlucky timing at boot. I moved on.

***

While working out why the loop was not correcting, an explanation based on even and odd trigonometric functions was put forward, in which the mixer might be blind to phase right at the lock point. I did not accept it: a product of sines does not magically become a cosine. The sound reasoning needs no identities. Either that operating point is stable, in which case there is no drift, only a wrong final phase, or it is unstable and the loop will move away by itself.

I asked whether the mathematics held or the problem lay in the dynamics. To find out, I had values traced from the hardware simulation compared with an independent Python version of the same equations. The first Python version had a translation error: it used a register's new value where real hardware still sees the old one until the clock edge. The mismatch it produced made no sense on its own terms, which gave it away, and the model was fixed before anything it said was trusted.

***

The actual bug was in a rounding term of the loop's filter, `32'd128` where `32'sd128` was needed. The `s` marks a number as signed, able to be negative. In SystemVerilog a single unsigned operand makes a whole expression unsigned, so the filter's arithmetic went silently haywire every time its running difference went below zero, roughly half the time, producing huge false corrections instead of small ones. The corrupted value, worked out by hand, matched the logged trace bit for bit. That one letter explained a loop that had seemed broken in every way: drifting, not really closed, and unmoved by deliberately flipping its sign.

The corrected filter, from `pll.sv`:

```systemverilog
if(vco1_ready_d1) begin
    pilot_dc1 <= pilot_dc1 + ((pilot_mix - pilot_dc1 + 32'sd128) >>> 8);
    pilot_dc2 <= pilot_dc2 + ((pilot_dc1 - pilot_dc2 + 32'sd256) >>> 9);
    pilot_dc  <= pilot_dc  + ((pilot_dc2 - pilot_dc  + 32'sd512) >>> 10);
end
```

With that fixed, the loop still rang, overshooting and wobbling before settling. The gain constants of its phase detector and oscillator are not known precisely enough to calculate the two settings of the filter, the proportional and integral gains. So I had them made into parameters, with four combinations run in a single simulation sharing one input and compared on one plot.

On the real board the loop locks at 19.000kHz with 22.3dB of purity and holds solidly. The next observation was that strong content from the stereo sideband, the neighbouring band that carries the difference between left and right, was leaking into the RDS channel through a filter too weak to reject it.
