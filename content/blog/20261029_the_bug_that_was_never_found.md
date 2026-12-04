---
author: "Daniel Blackbeard"
date: '2026-10-29T19:00:00+01:00'
draft: false
title: 'AD9361 Data Rate: One Valid Sample in Four'
description: "An unsolved Zynq network stall, then two real finds in the AD9361 path: one valid sample in four clocks and missing signed declarations."
cover:
  image: "images/ad9361_schematic.jpg"
  alt: "Printed schematic of the connections to the AD9361 chip"
  relative: false
tags:
- hdl
- log
---

The command console over the network had passed sixty round trips out of sixty the day before. Then I ran the sample stream, the continuous flow of radio data to the PC, at full rate for the first time, and the console began dropping out. This post covers the most exhaustive hunt of the project so far, which ends without a root cause, and the two real problems found next to it.

Memory bandwidth went first: the load needed was under 4% of the peak of HP0, the fast port from the FPGA logic to memory. I gave replies priority in the transmit ring (the queue of outgoing packets), measured, and saw no change. I gave replies a buffer pool of their own, apart from the samples, and saw no change again. I went through the PC's network driver settings one by one, disabling anything that might be holding packets back or merging them. A live capture showed replies arriving up to 2.4 seconds late and out of order rather than lost, which pointed to something queueing or stalling. At one point I caught the PC's own ARP table, its list of which hardware owns which network address, stuck in an `Incomplete` state that Windows was not even retrying.

My own reading held up against everything I tried: this was never a transmit problem, since transmission was nowhere near full. If anything was starving, it had to be reception. That is very likely right and it is the open lead, but the cause was never found. What shipped instead is a switch in the PC console that moves commands between the serial port and the network while running, so that reading registers is not held hostage by this mystery.

***

Something that seemed to belong to the same hunt turned out to be a different kind of problem. A four-way mismatch between the expected and measured data rate had been set aside as a puzzle. The radio chip's datasheet settled it. The samples are 12-bit I and Q values (the two halves of a radio sample) on a shared bus. In one cycle of the data clock the chip sends 6 bits of I on the rising edge and another 6 on the falling edge. At 30MHz that is 24 bits arriving at an effective rate of 15MHz. The two receive channels share that path, so with both running, the rate for each is half again.

I checked this against the frame matching logic of the interface, and it was exactly right. With two receivers, the "valid" pulse that marks a fresh sample fires only once every four cycles of `dsp_clk`, the processing clock. The signal existed and nothing downstream consulted it. My decimator, a block that averages groups of samples to lower the rate, treated every cycle as new data when only one in four was.

***

Making the accumulator wait for the valid pulse fixed the obvious case. A review found a subtler one right beside it: the `dec_done` branch, which ends one group and seeds the next, one `if` away, was still unconditional. I fixed it and folded the three copies of the check into one, keeping the change small.

The RTL that decides when a group of eight samples is complete now waits for `adc_valid`:

```systemverilog
    if (adc_valid) begin
        dec_counter <= dec_counter + 3'b1;
        if (dec_done) begin
            data_rx0_i <= adc_data_i1;
            data_rx0_q <= adc_data_q1;
            data_rx1_i <= adc_data_i2;
            data_rx1_q <= adc_data_q2;
        end else begin
            data_rx0_i <= data_rx0_i + adc_data_i1;
            data_rx0_q <= data_rx0_q + adc_data_q1;
            data_rx1_i <= data_rx1_i + adc_data_i2;
            data_rx1_q <= data_rx1_q + adc_data_q2;
        end
    end
// ...
assign dec_done = dec_counter == 3'b0;
```

The eye diagram, a plot that overlays many samples to show their spread, still looked wrong, with values bunched between about 14,000 and 22,000 instead of around zero. I first suspected the new signed and unsigned toggle in the PC console. It could not be that: reinterpreting a 16-bit number as signed only changes values above 32,768, and all of mine were below. The real cause was a bug from several nights earlier showing up a second time. I had declared the receive data registers `signed` (able to hold negative numbers), but not the four raw inputs from the converter that were added to produce them. In SystemVerilog, if even one operand of an expression is unsigned, the whole of it is treated as unsigned. That had defeated the earlier fix on every addition, with no warning. Declaring the four inputs `signed` turned an offset of about +17,000 into a small, sensible cluster around -375.

***

One loose end remained. An old comment in the code said the tone from the chip's built-in self-test sat at "~931kHz", derived as `dsp_clk/32`. Having worked out that samples arrive at `dsp_clk/4`, and checking against the chip's reference driver, I found the expected frequency is 232.8kHz. The tone has 32 samples per cycle and the decimator averages 8 at a time, so after decimation it lands at exactly a quarter of the new sample rate, whatever the clock.

With the signal processing now correct, the work could turn from bring-up plumbing to the radio itself. The network stall stays open, written down and deliberately not allowed to block anything else.
