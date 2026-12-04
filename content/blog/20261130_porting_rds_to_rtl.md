---
author: "Daniel Blackbeard"
date: '2026-11-30T19:00:00+01:00'
draft: false
title: 'RDS in RTL: Porting a Decoder'
description: "Porting an FM RDS decoder to RTL with one golden testbench for nine stages: LFSR syndromes, fixed-point filters and signedness bugs."
cover:
  image: "images/hamgeek_full_system.jpg"
  alt: "Hamgeek connected to the whole system, ready for full bring up"
  relative: false
tags:
- hdl
- log
---

The Python tools had already decoded a real Italian station from its RDS data, the text channel inside an FM broadcast. The job now was to rebuild the whole chain by hand in RTL (register-transfer level, the code that describes digital hardware), with the Python decoder as the trusted reference. There are nine stages: a rate-reducing CIC filter, a low-pass filter, an oscillator that recovers the symbol timing, detection of each bit, differential decoding, a syndrome check for errors, matching of block markers, block synchronisation, and extraction of the station code, name and RadioText. By the end of the day the first seven passed.

I turned the usual order round. Instead of writing a test for each block after building it, I rebuilt the chain against one testbench (a simulated trial run) and a Python generator that I asked for before the new modules existed. The generator makes a synthetic 240kHz RDS signal and the expected output of every stage. I added output ports to the design, widths guessed, and let the compiler and one summary table say what was missing, one row per stage, failing until the stage existed and matched.

Stage zero, the CIC filter built earlier, passed bit for bit on the first run, 43,700 samples out of 43,700, which also validated the Python model of it for free. My guessed port widths were wrong, with 16-bit placeholders where a 1-bit flag, a 32-bit phase word and a 512-bit text buffer belonged, and they compiled with nothing worse than warnings. I only found them by reading the log.

Before relying on the generator, I had it checked against independent references: its block encoder against the decoder's error check, its recovered bits against those it had sent, its final text against the earlier Python decoder, and its symbol timing against an estimate from the delay of the filters, which agreed to about 0.28 samples.

***

The first bug was in the generator. Its encoder failed the cross-check because it pushed ten extra zero bits through an LFSR, a shift register with feedback that performs polynomial division, in a form that already includes that factor of x^10. The flush counted it twice.

Hours later the hardware syndrome stage, which computes the leftover of that division to detect errors, failed for the mirror-image reason. I had fed each incoming bit into the feedback path, which is the structure of the encoder, when the receiver needs it injected at bit zero. The same misunderstanding had been made independently in two pieces of code on two different days, so this point about LFSRs is genuinely easy to get backwards. A second flaw rode alongside: a running register never forgets old bits, so it cannot check a sliding window unless each departing bit is cancelled explicitly, using the constant `x^26 mod g`, which works out to `0xEE`.

The working version in `rds.sv`:

```systemverilog
assign lfsr_calc = {lfsr[8], lfsr[7] ^ lfsr[9], lfsr[6] ^ lfsr[9], lfsr[5],
                             lfsr[4] ^ lfsr[9], lfsr[3] ^ lfsr[9], lfsr[2] ^ lfsr[9], lfsr[1],
                             lfsr[0],           lfsr[9] ^ o_data_bit};
// ...
o_syn_valid <= o_data_valid;
if(o_data_valid) begin
    syn_barrel <= {syn_barrel[24:0], o_data_bit};
    lfsr <= syn_barrel[25] ? lfsr_calc ^ 10'hEE : lfsr_calc;
end
```

Before anything changed, the wrong values were reproduced with a plain running register in a short Python script, which confirmed that the structure was at fault and not the timing. The first attempt at a windowed version also failed to match. The hardware was only touched once a version agreed bit for bit across the whole stream. A smaller third bug came along: the feedback bit had been stored in a register, delaying it one symbol too long. Looking back, it was not that complicated. The wording of what each form computes had confused me, and these polynomials are worth studying properly instead of re-deriving under pressure.

***

The low-pass stage is a biquad, a small filter that feeds its past outputs back into itself, set to a 2.5kHz cutoff at 48kHz. It had to stay within 4 LSB (steps of the smallest bit) of an ideal calculation. Trying fixed-point versions in Python first showed something unexpected. Feeding back the rounded 16-bit output gave an error of exactly 4 LSB even with infinitely precise coefficients, because this filter magnifies rounding errors in its feedback about 11.6 times. Truncating instead of rounding made it 10. Keeping four extra guard bits in the feedback brought it to 1, so the limit was noise in the feedback path rather than coefficient width.

The coefficients also fit exactly within the 18-bit input of a DSP48, the FPGA's built-in multiplier, so the whole filter can share one. A later trial synthesis (turning the code into hardware) used exactly one, and the CIC's fifteen 28-bit registers and ten 28-bit adders dominated the resource count.

***

My state machine for the filter, a circuit stepping through fixed states, never raised its "output ready" pulse, because it jumped from one waiting state to the next without visiting the one that emits. A closer look found four more faults behind it. A later assignment in the same block silently overrode the clearing of the running sum. The input history shifted at the start of a computation instead of the end. The feedback coefficients had the wrong sign and were declared as 16-bit constants that silently cut off a larger value. The output fired one step early.

A few rounds later the filter reported -13 where -18 was expected at one sample. The recorded signals showed the history one step behind. A non-blocking assignment, the kind that takes effect only after the clock edge, meant I was reading the old output, not the one just computed. It was the same mistake the Python model of the stereo loop had made, now in real hardware code.

The bit detector failed in three ways at once. It triggered when the top bit of the phase counter rose, which is the middle of a symbol, instead of when the counter wrapped, which is the boundary. It used the previous sample's half of the symbol to decide whether to add or subtract. Its running sum was unsigned, so negative samples were padded with zeros and added as large positive numbers, 65,536 too high each. Expected -9,612 for one symbol, it produced 454,486, almost exactly seven multiples of 65,536 too much. It was the third time this project had been bitten by a missing `signed` marker. I found the last part myself in the log: the output bit had to be `(soft > 0)`, not the raw sign bit, which is 1 for negative numbers, so the polarity was backwards.

The detector as it stands in the final code, where the output bit is taken from the inverse of bit 21 of the sum:

```systemverilog
nco_acc_msb <= nco_acc[31];
if(nco_acc_msb & ~nco_acc[31]) begin
    o_soft   <= acc_soft;
    o_soft_valid <= 1'b1;
    o_biphase    <= ~acc_soft[21];
    acc_soft <= o_lpf_data;
end else begin
    acc_soft <= nco_acc[31] ? acc_soft - o_lpf_data : acc_soft + o_lpf_data;
end
```

***

The tools had a bad day too. A simulation that sat for over ten minutes looked like a heavy test and was in fact the compiler hanging on a reused library, a trap already written in the project's build notes. A first guess, made without measuring, blamed a debug flag, and had to be withdrawn when the run measured sixteen seconds, waveform recording included.

Then a waveform file turned out to be older than the code change it was supposed to show, which I was right to distrust. The simulation script now deletes the old file and writes a fresh one on every run. Smaller pratfalls added to the comedy: the MSYS version of Python could not open Windows-style `/c/...` paths, the simulator's compiler does not expand wildcards, and a batch script needs an explicit `call` or it stops silently after its first command.

By the end of the day block synchronisation existed only as a state machine I was working through on paper.
