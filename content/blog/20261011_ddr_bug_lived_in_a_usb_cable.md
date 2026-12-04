---
author: "Daniel Blackbeard"
date: '2026-10-11T19:00:00+02:00'
lastmod: '2026-12-04T08:00:00+01:00'
draft: false
title: 'Zynq DDR Corruption and a Bad USB Cable'
description: "Hunting Zynq DDR corruption: a 400 MHz retune, a PHY eye scan, a crash on stock PlutoSDR firmware and a JTAG USB cable at the root of it."
cover:
  image: "images/faulty_cable.jpg"
  alt: "HamGeek Zynq-7020 SDR board with a faulty USB cable"
  relative: false
tags:
- hdl
- log
---

> "Ok, this is the 5th day since the bug (although most of today I was away) I got feed of this stuff so let's apply the fix I was thinking since the beginning: Change PCW_UIPARAM_DDR_FREQ_MHZ from 533 → 400 and soak with our usual protocol for one hour."

That is how I opened a session in the middle of a second mystery that followed close behind [the jitter hunt]({{< ref "blog/20261004_clock_jitter_or_was_it.md" >}}). Data read from the DDR memory, the board's main RAM, was coming back corrupted now and then, causing random crashes and hangs of the Linux kernel. Error correction was disabled, so nothing repaired itself and every corruption stayed visible. This one was also chased through firmware and settings and turned out to live outside the code, and what cracked it was my own ear.

The change lowered the memory clock from 533MHz to 400MHz and restored a delay correction for the data strobe (the timing signal that travels with the data), measured separately on this board. It was applied through Vivado's configuration commands instead of editing the project file by hand, after confirming that this setting would not trip a range check that had forced hand edits on an earlier attempt. An hour of soak testing, a long deliberately punishing run, passed with no hangs, so I asked for an overnight one. It showed the real picture: 12 hangs in roughly nine hours, with no clean rhythm, some two minutes apart and others nearly fifty. The failure rate had clearly moved without the fault being fixed.

***

During the soak I proposed a direct measurement. The memory interface circuit, the PHY, aligns its timing using adjustable delay lines made of small steps called taps, and my correction might have pushed them to an extreme. Reading the tap values for each byte lane over JTAG, the debug port, showed every one within single digits of zero, nowhere near the maximum. The correction's effect was real but tiny, and the premise was gone.

That led to the cleanest instrument of the investigation, an eye scan written from scratch. The "eye" is the window in which a signal can be sampled reliably. The tool stepped through every possible tap value for reading and writing on the two affected lanes, first coarsely and then finely, checking a small region of memory at each point. Every tap across the whole range passed, so the delay setting was not where the failures came from. The tool needed its own debugging first: in the Tcl scripting language, `expr {0x$var & $mask}` fails because the expression compiler tries to read the bare `0x` as a number before the variable is substituted, and switching to `scan` fixed it.

***

The turning point came from booting the vendor's own reference firmware, a real ADI PlutoSDR Linux image on an SD card, with none of my configuration changes in it. I logged in over the serial port with the well-known default password and confirmed from the running kernel's clock tree that it drove the memory at the standard 533.33MHz.

It crashed as well. Different boots failed differently, always with the flavour of corrupted processor or kernel state: a fault in the entry code of the exception handler, a null pointer in the scheduler, a bad pointer during ordinary network reception. One sequence revealed that the stock image runs a 10-second watchdog, a timer that reboots a system which stops responding, so this class of failure may have been quietly tolerated in normal use all along. Whatever it was, my firmware had nothing to do with it.

With software and configuration cleared, I reported something that had never appeared in any log:

> "I think I found the issue, but it's an ugly one: while connecting the jtag cable there is an audible electrical 'click'."

The controlled test was about as clean as this kind of bug allows. Stock firmware, the JTAG cable fully disconnected, only the serial and network links attached, soaked overnight. In roughly thirteen hours or more there was one non-fatal kernel error and one reboot, whereas every run of the whole investigation with JTAG connected had failed within twenty to fifty minutes, sometimes within minutes of plugging in. Reconnecting the original cable brought a quick crash back. The schematic ruled out an electrical path from the board's other USB port to JTAG, and showed that JTAG and the serial port share one connector, which explained why the console had survived every test that disconnected JTAG alone.

Then came a scrappy and decisive experiment:

> "Since I'm poor and dirty but have plenty of USB cables around, I changed the one I'm using for JTAG, is not data isolated, but it might actually block it."

With a different cable, not even an isolated one, I reconnected JTAG and ran my own bare-metal soak for a full five hours without a hang. A harmless quirk of the supervising script stretched it to about five and a half hours, still without one. It was the best result of the whole investigation, from the one variable nobody had suspected, because a cable is neither code nor configuration and writes nothing to a log.

***

Since my whole development flow loads firmware through JTAG, I looked for a way round it and found a shortcut. The board's flash memory already holds a real boot image made with Xilinx's `bootgen` tool, confirmed by the boot ROM's sync word and the Xilinx identification bytes at the expected places. Decoding a partition name stored with its bytes swapped revealed a working first-stage boot loader for this exact hardware, ready to extract instead of having to be generated.

The session closed on cautious optimism:

> "Later on if this works we will have to revert a lot of things. Hopefully this is the solution."

The condition in that sentence is deliberate. Solving it also meant walking back several days of changes to memory frequency and delay settings that had addressed a problem which was never really there. I did not yet know that this mystery and the jitter one were the same bug.
