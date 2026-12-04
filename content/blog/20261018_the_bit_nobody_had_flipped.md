---
author: "Daniel Blackbeard"
date: '2026-10-18T19:00:00+02:00'
lastmod: '2026-12-04T08:00:00+01:00'
draft: false
title: 'Zynq Data Cache: The Bit Left Unset'
description: "A recurring Zynq bare-metal crash traced to a data cache that was never enabled, and why the earlier clock jitter diagnosis was a false flag."
cover:
  image: "images/hamgeek_deploy.jpg"
  alt: "HamGeek Zynq-7020 SDR board ready for deploy"
  relative: false
tags:
- hdl
- log
---

With the [faulty cable]({{< ref "blog/20261011_ddr_bug_lived_in_a_usb_cable.md" >}}) replaced and the network console back in use, the old crash came back a third time. This post is about how it was finally pinned down to a single bit in a processor register that no line of my code had ever set.

It began as routine hardening. A pasted external code review, with sixteen ranked findings, led to a missing memory barrier (an instruction that forces writes into order) in the receive release path, missing checks on frame length and missing alignment checks on register writes from the console. All three were implemented, compiled and soak tested in turn. None changed anything. The same crash, at the same address with the same registers, kept returning within 60 to 120 seconds.

The signature was the program counter stuck inside the fault handler's loop that prints over the serial port, and the link register, which holds the address to return to, pointing at the base of the program's stack region. Every test had also shared a tight loop polling the board over JTAG, the debug port. One 5-minute run without any JTAG contact came back clean, and for a moment it looked as though the repeated halting had been corrupting things all along. A second, longer run, watched only through a passive serial listener, crashed at 4.5 minutes, faster than the run that had seemed to prove the opposite. The earlier clean result had been a lucky sample, and one data point had been overclaimed.

It was the same trap as the 40-minute clean run in [the jitter hunt]({{< ref "blog/20261004_clock_jitter_or_was_it.md" >}}), caught this time within the hour instead of after a day.

***

With a wrong theory in hand and no progress, I went back to method. Experience on this project said that bisection finds answers faster than a favourite theory, so functionality came out piece by piece until nothing was left to remove. Stripping the command handling from reception still crashed. So did removing ARP, leaving a bare loop that took and released frames without looking at them, which crashed faster. Enlarging the receive ring from 8 to 512 entries, in case wrapping round mattered, changed nothing. Replacing the poll function with one that always returned nothing, never touching a descriptor, still crashed, in 15 seconds. Disabling reception altogether, so that not a single frame arrived, still crashed, in 40 seconds. Emptying the main loop to an endless jump with no function calls after boot finally gave a clean 10 minutes. The cause lay in the act of calling functions over and over, independent of the network, the radio chip or anything else.

Reading the crash dump correctly took one more insight. The handler's printing loop reuses several registers, so most of what JTAG had been showing was the handler's own working state. The handler does save the true registers to a fixed memory address before touching anything, and those showed the fault happening in the receive release function at the moment it returned. That function never writes the link register itself, yet the register came back holding the base address of the stack region. Meanwhile a small assembly test from the memory investigation, a tight loop of calls and returns whose stack lived in on-chip memory instead of external DDR, ran clean for over 35 minutes across two runs. The one structural difference between always crashing and never crashing was which memory the calls were touching.

***

That pointed at something checkable. My start-up file, `startup.S`, had enabled the instruction cache during [the very first hang]({{< ref "blog/20260916_the_week_long_hang.md" >}}), but had never set the data cache enable bit, `SCTLR.C`, in the ARM system control register. A cache is a small fast memory inside the processor that holds recently used contents of the slow external one. Without it, every save and restore on the stack had been a full round trip to external memory, since the first line of assembly this project ever had. Enabling the data cache on the fastest reproducer, a build that crashed every time within 15 to 40 seconds, ran clean for 30 minutes. It was a striking result, and the false alarm earlier in the day had earned it some suspicion. Before believing it, I wanted the cache removed again and the crashes counted over another 30 minutes, to tell coincidence from statistical evidence.

That comparison immediately exposed a flaw in the test rig. A warm reset over JTAG does not reliably return the processor's control settings to their power-on values, so removing the line and reloading did not guarantee the cache was off. Successive attempts produced two new crash signatures, matching neither each other's origin nor the original bug, until this was understood. The start-up code now clears the bit explicitly before setting anything, much as the cable episode had shown that state left behind by an earlier reload cannot be trusted.

With the bit forced to a known value in both directions, the result was unambiguous. With the data cache off, the board crashed on every boot with byte-identical registers within one to two seconds, 679 times in a row. With it on, the same firmware, reload path and real network traffic ran 30 minutes without a failure. The full application restored on top, with real reception, the ARP responder, the command console and the original 8-entry ring, ran another clean 30 minutes.

In the final code, the cache, address translation and instruction cache bits are all set explicitly:

```armasm
mrc     p15, 0, r0, c1, c0, 0
orr     r0, r0, #(1 << 2)
orr     r0, r0, #1
orr     r0, r0, #(1 << 12)
mcr     p15, 0, r0, c1, c0, 0
dsb
isb
```

> "I flies over my head why d cache helps, but I will accept the fact."

***

I then laid the two investigations side by side:

> "Jitter was a false flag: it was a statistical explanation (among many one could come up) that explained the random phenomenon of the cable creating issues on DDR."

What had looked like two separate multi-day mysteries was one timeline. The underlying weakness, an instruction cache switched on and a data cache never touched, was present throughout both. The bad cable was injecting electrical noise into those exposed memory transactions at the same time, which is what made the first hunt so much worse and stranger; the swap and the 5.5-hour clean run confirm the cable's part. A jitter model describes random, memoryless corruption just as well as a bad cable produces it, so the figures agreed to within a picosecond while describing the wrong cause. Replacing the cable did not remove the cache gap. It lowered the failure rate to a much quieter level, which is what resurfaced days later as a seemingly new bug.
