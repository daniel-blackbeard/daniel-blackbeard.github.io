---
author: "Daniel Blackbeard"
date: '2026-09-27T19:01:00+02:00'
lastmod: '2026-12-04T08:00:00+01:00'
draft: false
title: 'Zynq Ethernet Receive: A Crash at Midnight'
description: "Zynq GEM Ethernet receive and a UDP console on bare metal, then a CPU crash traced to an exhausted receive ring with a fault handler."
cover:
  image: "images/hidden_gpio.jpg"
  alt: "HamGeek Zynq-7020 SDR board with a blocked GPIO"
  relative: false
tags:
- hdl
- log
---

[The first half of the day]({{< ref "blog/20260927_longest_day_part1_tx_works.md" >}}) ended with the board able to send Ethernet frames. In the second half it learned to receive them, gained a command console over the network, and then began crashing as soon as the network spoke to it.

The controller on the Zynq, the GEM, places incoming frames into a ring of descriptors, records in memory that point to empty buffers. Setting up that receive ring took several rounds of review of my own code. A wrap bit sat in the wrong position. A formula rounding up the buffer spacing had a rounding bug and an operator precedence bug: in C, `+` binds more tightly than `<<`, so the expression was not read the way I assumed. I settled on a plain fixed spacing of 256 bytes. A last review caught two more problems before hardware saw the code. The receive enable bit, `RXEN`, was never set in an earlier draft, so a perfect ring would have caught nothing. After I added it, a memory barrier was missing between writing the ring and enabling reception. A barrier forces earlier writes to land before later ones, and transmit had already taught this project that lesson once.

It worked on the first real test. Ordinary broadcast chatter on my network appeared in the ring within seconds of boot, with no prompting from the PC. The status register reported a frame, the first descriptor's ownership flag flipped as the layout predicted, and a second frame landed in the second descriptor, so the controller really was walking the ring. Decoding the bytes by hand gave a genuine broadcast packet, addresses and headers intact.

***

Four design questions were settled before writing any more code: the board's fixed address, `192.168.3.50`, chosen to match the traffic already seen; the UDP port for commands, `5555`; whether to answer ARP, the protocol that asks "who has this address", or rely on an entry typed in by hand on the PC (I chose to build the real thing); and how to return answers to a request carrying several commands, which became one reply mirroring the request.

The console reused the groundwork. Receive got poll and release functions that mirror transmit's reserve and commit. The table that decodes commands was extracted so that the serial port and the network share it. The main loop changed from waiting on the serial port to checking both on every pass. The command list ends at a stop marker or at the length of the frame actually received, whichever comes first, so a truncated packet cannot march the parser off the end of a buffer.

Then it did not work. Ping and ARP got nothing back, for a simple reason: the board was still running the previous build. Loading the new one revealed something far worse than a missing feature. The serial console, which had survived everything so far, went silent within seconds of a real ARP request arriving.

***

What followed was the longest debugging stretch of the project to that point, and for a while it ended with no root cause. The crash was a genuine processor exception and it repeated exactly: the same fault address and the same return address over several fresh loads, hours apart. That address pointed at a command word inside a one-off boot routine that restores a setting in the PHY, the chip that drives the network cable. A breakpoint proved the routine was never run again. A watchpoint, a trap on access to one address, confirmed that something did read that address, although the program counter it reported was nonsense, a documented limit of this debug hardware for this kind of fault. The best clue came from a breakpoint that caught the processor executing inside `.bss`, the tiny region holding the program's only three static variables. It was running whatever bits happened to be in them as if they were instructions, with a perfectly sane stack pointer.

I reviewed every function on the ARP reply path against its disassembly and all matched: no write out of bounds, no stack overflow even in the worst case, no bad pointer arithmetic. Unlike any earlier bug, repeated attempts disagreed. One run completed the ARP reply cleanly and the next crashed before reaching the same point. The symptom was rock solid while the path to it wandered, which suggested a timing interaction between the controller, writing to memory on its own, and the processor.

Instead of a fix, the stretch produced tools I still use. The fault handlers no longer spin in silence. They save the registers from the moment of the fault to a fixed memory address that the debugger can read, and report the fault over the serial port, in hand-written assembly that uses no stack, so it stays trustworthy even when the crash has wrecked the stack pointer. A test function plants a fake ARP request in the receive ring on command. A hunt that depended on waiting for real traffic and luck now took a few seconds per attempt.

The data abort handler saves the registers before touching any of them:

```armasm
ldr     sp, =FAULT_REGDUMP_ADDR
stmia   sp, {r0-r12}
mrc     p15, 0, r0, c5, c0, 0
mrc     p15, 0, r1, c6, c0, 0
mov     r2, lr
ldr     r3, =0xDEADFA13
b       fault_report
```

***

A tracing build, which logged every function call, produced the most important clue by accident: tracing slowed the loop enough that the crash vanished for a clean three minutes. Timing mattered. Sending trace text over the serial port was the wrong tool, since each call could wait tens of microseconds and hide the very problem. The redesign wrote one byte per call into a ring buffer in memory, and the fault handler dumped the whole buffer after a crash. The cost moved from every pass of the loop to a single report after the fact.

The root cause showed up in one capture. The registers from before the crash held a valid frame pointer and a valid descriptor address, so the data was not corrupt. The controller's status register showed "buffer not available", and all eight receive descriptors were marked as owned by software. The ring had run completely out of empty buffers. A fresh board driven into the same state by a burst of forced ARP requests then sat there for over a hundred seconds, ring full, running perfectly. Running out was only a precondition. A rarer event on top of it, almost certainly the hardware's handling of an incoming frame with nowhere to put it colliding with the processor's instruction fetch, did the damage, which would explain why the type of fault changed from one crash to the next.

In one sentence: the receive loop drained only one frame per pass, real traffic can outrun that for long enough to fill an 8-entry ring, and a starved controller then had a chance of corrupting whatever the processor was doing. It was an ordinary, fixable shortfall in drain rate, combined with a hardware condition the software had never acknowledged or cleared. The ring fix held, but the same crash signature came back twice more before [its actual cause was found]({{< ref "blog/20261004_clock_jitter_or_was_it.md" >}}).

In the final code, the service loop drains every waiting frame and then acknowledges the flag:

```c
while ((frame = (uint8_t *)eth_rx_poll(&len)) != NULL) {
// ...
    eth_rx_release();
}
if (GEM_RXSR & 0x1u) {
    GEM_RXSR = 0x1u;
}
```
