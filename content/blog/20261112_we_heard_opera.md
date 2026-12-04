---
author: "Daniel Blackbeard"
date: '2026-11-12T19:00:00+01:00'
draft: false
title: 'FPGA FM Radio: First Opera'
description: "From a frozen CORDIC discriminator to audible Italian opera: three FIR filter bugs, a stale test file and audio demodulated on the PC."
cover:
  image: "images/hamgeek_board_ready.jpg"
  alt: "Hamgeek board connected to a switch ready to transmit"
  relative: false
tags:
- hdl
- log
---

At the start of the day my receiver was essentially useless. By the end, real Italian opera from a local broadcaster was coming out of my PC speakers.

For days the suspect had been the discriminator, the part that turns an FM radio signal back into audio by tracking how fast its phase angle turns. It uses a CORDIC, a way of computing angles with shifts and additions, and on the real board the angle looked frozen. I had twice reproduced the difference between simulation and hardware without explaining it. To catch it in the act I built an on-chip logic analyser, a recorder of internal signals, into the design. The capture showed the CORDIC had been innocent all along.

The very first capture from the analyser looked broken too, with values jumping about senselessly. My diagnostic script had connected the probe bits in reverse order. The instrument lied first.

***

"The audio sounds quiet" unravelled into three separate problems around the FIR filter, which smooths the signal by taking a weighted sum of recent samples. One corrupted data as the filter's pipeline emptied, and every earlier test had missed it because they all used a constant input; it appeared with the first testbench whose input changed. Another was a plain overflow of the 16-bit output. The real cause of the gain mystery was a third: the script that generated the filter's weights had scaled them by a number that was not a power of two, which no bit shift in hardware can exactly undo. For days I had attributed the result to "the filter's designed gain".

In the final code, a delayed copy of the fetch flag keeps the filter from adding results that have not arrived yet:

```systemverilog
done     <= 1'b0;
fetch_d1 <= fetch;
fetch_d2 <= fetch_d1;
// ...
if (fetch_d2) begin
  if (state == MAC_I) accum_i <= accum_i + partial_sum;
  else                 accum_q <= accum_q + partial_sum;
end
```

I fixed it at the source with an explicit power-of-two scale and checked it against golden vectors, expected outputs computed by a Python model running the hardware's exact arithmetic with the real weight file. All 600 samples out of 600 matched bit for bit.

The two lines in the weight generator, `gen_fir_taps.py`:

```python
QUANT_SCALE = 2 ** 16
quantized, scale = quantize_taps(taps, COEFF_WIDTH, scale=QUANT_SCALE)
```

Then it turned out the check had been reading the wrong file. A script had written its output to the project root instead of the source directory, so the "verified, bit-exact" test had been looking at the old, unfixed version. I only noticed because I stopped and asked: wait, so the DC gain (the gain for a steady input) isn't actually 1?

***

A bit-exact match also proves less than it seems. It shows that the hardware implements the algorithm as described, not that the algorithm is right, and I had written both the hardware and the model. What gave real independence was a check in the frequency domain, running through completely different code, together with an earlier hand trace of the order in which the filter uses its weights.

Meanwhile the wedged debug port kept getting worse. It started as "just retry after a power cycle", grew during the day to "can now kill the DSP clock itself, not just the debug port", and ended with a deliberate attempt to clear it from software, which was tried and flatly did not work.

***

Rather than risk another hardware reload just to get mono audio, I moved the last step to the PC, in Python, reusing the sample stream already arriving over the network. The console gained an optional stage, off unless I ask for it, that filters the demodulated signal, reduces it to 48kHz and plays it through the sound card. There was no new hardware risk, and audio was working in under an hour. A new rate-reducing stage also narrowed the spectrum display enough to show, for the first time, the 19kHz pilot tone, the marker FM stations broadcast to signal stereo.

The opera was in mono, from a receiver that had begun that day with a frozen discriminator, a corrupted filter and the wrong gain.
