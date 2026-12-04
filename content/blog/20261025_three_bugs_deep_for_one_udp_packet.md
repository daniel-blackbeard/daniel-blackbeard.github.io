---
author: "Daniel Blackbeard"
date: '2026-10-25T19:00:00+01:00'
draft: false
title: 'Zynq Sample Streaming: Three Stacked Bugs'
description: "Three stacked bugs between a passing testbench and the first UDP sample stream on Zynq: a double driver, a stuck ring and a cached DMA region."
cover:
  image: "images/cdc_synch.jpg"
  alt: "Snippet of DSP code with a CDC synchronizer"
  relative: false
tags:
- hdl
- log
---

My new logic block passed its testbench, the simulated trial run, with 3160 checks and zero failures. On the real board it produced exactly zero notifications, permanently, however long it ran. The block, `axi_dsp`, writes samples from the radio chip straight into memory: reduced-rate I/Q pairs, the two numbers that together describe a radio signal at one instant. Three independent bugs stood between it and the first packet of samples to reach my PC, each visible only once the one in front was gone.

It came after the [data cache fix]({{< ref "blog/20261018_the_bit_nobody_had_flipped.md" >}}) had finally closed a long run of crashes.

***

The first was a signal with two drivers. In `axi_dsp.sv`, the reset branch of a clocked block set `pl_wen`, a write enable, to zero, with no other assignment to it there. A separate assignment outside the block drove the same signal. It looks legal and is not. Vivado, which turns the description into hardware (synthesis), resolved the conflict by keeping the flip-flop, a one-bit memory element. Fed only by the reset assignment, it became a permanent zero, and the real logic was silently thrown away. The warning had been in the log the whole time:

In the final code, `pl_wen` has a single driver:

```systemverilog
assign pl_wen   = (pl_addr_curr == 3'b0) & (pl_addr_last == 3'b111);
```

```
CRITICAL WARNING: [Synth 8-6859] multi-driven net on pin Q with 1st driver
pin 'u_axi_dsp/pl_wen_reg/Q'
CRITICAL WARNING: [Synth 8-6858] multi-driven net Q is connected to at
least one constant driver which has been preserved, other driver is
ignored
```

The simulator resolved the same conflict the other way, which is why 597 passing testbench runs never saw it. Both tools accepted the illegal construct without an error and silently chose opposite answers.

Two more exotic ideas came first: a missing reset synchroniser between two clocks, and a race in the handshake where a flag was set and cleared in the same cycle. Both were worth fixing on their own merits. What exposed the real fault was a small debug tap copying the block's internal state into spare status registers. The write address was advancing beautifully all along, while the notification logic had been dead from the start.

***

The second bug came from a fix. The Ethernet controller (the GEM) works through a ring of descriptors, records pointing to the packets to send. I had given sample packets their own range of descriptors, apart from the existing [single-buffer]({{< ref "blog/20260927_longest_day_part1_tx_works.md" >}}) one used for [console and ARP replies]({{< ref "blog/20260927_longest_day_part2_rx_and_midnight_mystery.md" >}}). The reason was sound. When a packet spans several descriptors, the hardware only marks the first one as done, so mixing packets of one and two descriptors on a shared position counter makes it impossible to know whether a second slot is free.

The controller, however, walks its list strictly in order and cannot skip a quiet region. Nothing was using the original range any more, so it stuck there permanently the first time it arrived. I had suspected this would be a problem before it was confirmed.

The fix put both kinds of traffic on one ring in which every packet, a rare reply or one of the constant sample packets, always takes exactly two descriptors. Equal sizes solve the first problem, and one shared ring kept turning by the busy sample stream solves the second. Either change alone was insufficient.

***

Even then the controller kept halting on descriptors that looked perfectly prepared whenever the processor read them back. They were prepared, in the processor's data cache, its private fast copy of memory. The controller reads the main memory directly and never sees that copy, and the region holding its descriptors and packet buffers was still marked cacheable. A descriptor the processor had written could sit in the cache indefinitely while the controller kept reading the old contents. The same class of fault had been fixed for the sample buffer earlier that day, but not for this region. The old single descriptor probably survived by luck, since sparse console traffic left the cache time to write itself out, and a continuous stream removed the luck.

The fix marks those regions as uncached. This is the entry for the transmit descriptors:

```armasm
ldr     r0, =mmu_table
add     r0, r0, #(8 * 4)
ldr     r4, =0xC02
ldr     r1, =0x00800000
orr     r3, r1, r4
str     r3, [r0]
```

This was where I reached the edge of my own knowledge. Once the issue had been explained in simple terms, I proposed marking the sample data descriptors ready first and the header descriptor afterwards, so that no packet could start until every part was in place. The code turned out to do exactly that already, which prompted a closer look at what ordering meant here and uncovered the cache problem underneath. Even then there was a piece of hard-won history to check, since the data cache had been the cure for earlier mysterious hangs. The two do not conflict. The [earlier fix]({{< ref "blog/20261018_the_bit_nobody_had_flipped.md" >}}) concerned an uncached stack causing crashes, and this one a cached region going stale, but given what that part of the processor had already cost, the link was worth spelling out.

***

With all three fixed, over 100,000 real packets arrived at the PC in a 15-second capture, correctly addressed and at a sustained high rate. For the first time the chain from a sample in the radio chip to a packet on my desk worked from end to end.

A separate red herring ran through the whole session. Loading a new FPGA configuration without cycling the power reliably wedged the debug port, and it cost several trips to the power switch before I called a stop and went back to the main problem. The wedge was left for later, still unexplained.
