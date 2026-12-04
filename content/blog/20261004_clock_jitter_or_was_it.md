---
author: "Daniel Blackbeard"
date: '2026-10-04T19:00:00+02:00'
lastmod: '2026-12-04T08:00:00+01:00'
draft: false
title: 'Zynq Crashes: The Case for Clock Jitter'
description: "Three days chasing a rare Zynq crash: bisection, survival statistics, a self-checking return address and a clock jitter diagnosis."
cover:
  image: "images/hamgeek_board.jpg"
  alt: "HamGeek Zynq-7020 SDR board"
  relative: false
tags:
- hdl
- log
---

The fix for the midnight crash ([part 1]({{< ref "blog/20260927_longest_day_part1_tx_works.md" >}}), [part 2]({{< ref "blog/20260927_longest_day_part2_rx_and_midnight_mystery.md" >}})) was real: drain every waiting network frame on each pass instead of one, and acknowledge the hardware's "buffer not available" flag. My own code review added three more safeguards, each justified on its own. A magic number at the front of each command packet stops any stray packet to the right address from being executed as register commands. Fragmented frames are now rejected. Each receive buffer holds a full 1536-byte Ethernet frame, so a frame can never spill across two. All three shipped, and the crash did not go away. This post follows the next three days.

The first day was notable for how many reasonable theories died against direct evidence. One was that repeated reloading through JTAG, the debug port, left state behind that only a power cycle would clear. A cold power cycle, a fresh load and the cable disconnected still crashed within about five minutes, in the same way. That also demoted an earlier clean run of more than 40 minutes to an outlier. Two further ideas, each with citations, were examined and set aside. The command handler accepted any hardware address (a real flaw worth fixing), but the crash appears with no command ever sent. Stale data in the data cache, a fast copy of memory inside the processor, could not be responsible because that cache was confirmed switched off.

The day ended with "not our bug. I'm out of ideas for now, I will have to sleep over this."

***

The next stretch turned the method round. Instead of hunting for what was wrong, I set out to prove what was not required, one change at a time, each checked on the board. Removing the call tracing, the fragment rejection and the descriptor ownership check, replaced by a fixed value, made no difference. Neither did emptying the whole loop body down to a bare return. At my request, a synthetic version with generic functions named only by their depth in the call chain removed any doubt that something about the network driver's code or its position in memory mattered. It produced the identical fault at a completely different address.

This process of elimination, which engineers call bisection, ran alongside two pieces of statistics, and both caught mistakes in method. A comparison of two configurations first seemed to change which type of fault appeared, until five repeats of each showed the same type ten times out of ten. Then an overnight batch of 43 runs reversed the picture: about 81% survived to the 5-minute limit, where nearly every one of about 14 daytime attempts had crashed. Runs that end without a crash still carry information, since they show how long the board survived. A fit that counts that time properly put the average time to failure at roughly 24 minutes, within 1% of a completely separate estimate made minutes earlier. A 5-minute soak could therefore easily pass on a board that was not fixed at all.

***

Comparing the garbage return addresses with the memory map showed something consistent. Every captured fault, across dozens of unrelated configurations, had sent the processor into the stack, the scratch memory where a function notes where to return. The question changed from which line of code was wrong to what was corrupting a saved value between the moment it was written and the moment it was trusted again.

The cleanest experiment of the whole hunt used two versions of one loop, with the same number of repetitions on the same hardware. One called a real function, saving a return address to the stack; the other did the same work inline with a plain jump backwards. The version without calls ran clean for a full 60 minutes, three times in a row. Restoring only the function call brought the crash back within 5 minutes, three times in a row.

To find out whether the value was damaged when written or while it waited, I used a hand-written assembly routine that checks its own saved return address twice, just after storing it and just before using it, and traps into a safe handler on any mismatch. Every earlier capture had shown only the wreckage after a wild jump. This one would catch the corruption before anything acted on it.

It caught something within five minutes and overturned the theory. The value on the stack was completely correct. The wrong one was the constant it was being compared with, loaded from a literal pool, a small table of constants compiled into the program, which is never written while the code runs. Moving the test's stack to an untouched region of memory gave the same pattern, and in the same capture the trap handler's own diagnostic constant, a separate pool in another function, came back corrupted too. Two bad reads, in two functions and two regions of memory, in one halt.

I raised two objections instead of accepting the result:

> "The only thing really bugging me however is: 1. we did a ram stress test: we never caught this 2. I tried the firmware with this board... the operation was stable."

The clean memory test fits the findings, since its plain pattern of reads and writes resembles the loop without calls that never failed. The stable reference firmware is harder to dismiss. Either it never produces this pattern of calls in volume, or a short bring-up check is too short a window for a fault this rare; the same vulnerable code had already survived a clean hour by chance. That one stayed open.

***

The last turn came from my day job, designing PLLs, the circuits that generate clock signals. Jitter is the small random variation in when each clock edge arrives. If an edge strays far enough, data misses the window in which it must be stable to be captured, and a wrong bit is stored. Treating the jitter as Gaussian (bell-curve distributed) and solving for the amount that would give one failure in roughly 1.3 billion clock cycles, the measured average, gives about 125 picoseconds of RMS jitter, a measure of its typical size. An independent check agreed to within 1 picosecond.

The model predicted that slowing the processor from 666MHz to 500MHz would improve the failure rate roughly a million times over, and a separate calculation agreed. It also explained almost everything found by experiment. A fixed chance on every clock edge gives exactly the random, memoryless statistics observed. Only this loop repeated often enough to expose it. A store followed closely by a read of the same address presses hard on timing. A bad edge does not care whether it hits a stack read or a code read.

Three days of bisection, controlled trials, statistics and a self-checking diagnostic had arrived at a cause that software could only work around. I already know how the story continues, and the diagnosis later turned out to be sound mathematics fitted precisely to the wrong physical mechanism.
