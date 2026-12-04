---
author: "Daniel Blackbeard"
date: '2026-09-16T19:00:00+02:00'
lastmod: '2026-12-04T08:00:00+01:00'
draft: false
title: 'Zynq Instruction Cache: A Week-Long Hang'
description: "Chasing an intermittent lockup on a bare-metal Zynq-7020: ruling out UART drift, DDR and ARM errata before enabling the instruction cache."
cover:
  image: "images/hamgeek_board_ddr.jpg"
  alt: "HamGeek Zynq-7020 SDR development board with AD9361 transceiver and DDR3"
  relative: false # To use relative path for cover image, used in hugo Page-bundles
tags:
- hdl
- log
---

The console on my new radio board would run fine for a while and then stop, completely unresponsive. Sometimes it happened while idle, sometimes under traffic, and the only cure was to load the software again. The FPGA configuration did not need reloading and the board did not need its power cycled, so whatever was wrong lived in software state. This is the week I spent finding it, in the order I ruled things out.

A fault that appears "sometimes, after a while, for no obvious trigger" removes almost every quick debugging technique.

The first suspect was clock drift on the UART, the serial link to the PC. A slightly wrong baud rate (the agreed speed of the bits) can corrupt text in a way that looks exactly like a hang if it hits the wrong byte. I measured the error at about 64ppm, or parts per million, several orders of magnitude too small. It also failed to explain hangs that arrived after idle periods, with nothing being sent to drift against.

Next came general corruption of the DDR memory (the board's main RAM) or of the processor system's setup. I ran a soak test, a long deliberately punishing run, driven over JTAG, the debug port that can inspect a chip from outside. It hammered the memory for over 300 passes with zero errors, including straight through a live hang.

The processor core is an ARM Cortex-A9, and ARM publishes errata, its list of known silicon bugs. Erratum 794073 looked promising. I applied the standard workaround, confirmed it was active by reading the system control register, `SCTLR`, back over JTAG, and the hang returned anyway. Two others, 742230 and 743622, appear in the board support package of the vendor's first-stage boot loader, and both apply only to silicon revision r2p2 or earlier. I read the chip's identification register, `MIDR`: `0x413fc090`, which decodes to r3p0. This chip needs neither.

The last conventional suspect was that the MMU, the unit that translates addresses and assigns their caching rules, was switched off. I turned it on with a flat map that behaved exactly as if it were off, changing a single bit of `SCTLR` and nothing else. Same fault, same instruction.

***

At this point I stopped guessing and started reading what the captures were showing. Every one caught the corruption on the same short sequence of instructions: a `movw` and `movt` pair, which build a 32-bit address 16 bits at a time, followed by a load from that address. The address belonged to a UART register. Because the console touches it for every byte read or written, this was by a wide margin the most often repeated piece of code in the whole program.

In the clearest capture the faulty value differed from the correct one by exactly one bit, in the half that a `movt` had just written. That pointed at something specific. The arithmetic afterwards was fine, and the instruction itself had come back wrong from DDR on that particular read.

With that framing, the fix was to enable the instruction cache (`SCTLR.I`), a small fast memory inside the processor that keeps recently used instructions close by. On this core, whether memory may be cached is set in the page tables the MMU reads, so the MMU had to be on. I built a minimal flat table that marks DDR as normal, cacheable memory and everything else as strongly ordered, meaning accessed exactly as written. The busy loop is now fetched from DDR once and served from the cache every time after that.

The first loop of the table, in `startup.S`, marks the DDR range as cacheable, one megabyte per entry:

```armasm
    ldr     r0, =mmu_table
    mov     r1, #0
    ldr     r4, =0x1C0E
    mov     r2, #1024
1:
    orr     r3, r1, r4
    str     r3, [r0], #4
    add     r1, r1, #0x00100000
    subs    r2, r2, #1
    bne     1b
```

That configuration ran clean for over two hours of continuous use. No earlier one had lasted ten minutes.

***

The fix proves less than it might sound. It identifies where the corruption was being exposed, a repeated uncached instruction fetch from DDR, without identifying the physical defect underneath. The Zynq on this board is a reclaimed part, with its package markings and QR code deliberately sanded off. JTAG confirms it is genuine Xilinx silicon, but its speed grade (the factory rating for how fast it may run) cannot be confirmed and is plausibly lower than assumed, and it runs without a heatsink. My best theory is a timing margin that only gives way under the access pattern of a tight, uncached loop. It remains a theory.

What I can say is that the fix works for now, and has held for more than two hours where nothing else held for ten minutes. The next job was getting the radio chip's frequency synthesisers running.
