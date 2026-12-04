---
author: "Daniel Blackbeard"
date: '2026-09-27T19:00:00+02:00'
lastmod: '2026-12-04T08:00:00+01:00'
draft: false
title: 'Zynq Ethernet Transmit: First Frames'
description: "Zynq GEM Ethernet transmit on bare metal: a stuck TXGO bit, a lost bitstream, duplicate packets from a one-entry ring and an uncleared .bss."
cover:
  image: "images/tx_connected.jpg"
  alt: "HamGeek Zynq-7020 SDR board transmitting over ethernet"
  relative: false
tags:
- hdl
- log
---

At some point I will want to do something with the samples coming out of the [AD9361 radio chip]({{< ref "blog/20260921_the_day_the_rx_synth_locked.md" >}}), and the board makes that awkward. It has few spare pins, hidden behind a fan whose mount I never bothered to 3D print again and better. Something like the logic I wrote for the [guitar effect]({{< ref "blog/20251227_guitar_effect_chain_intro.md" >}}) months ago could not be wired up in a short time. The simplest route was to send the samples over the network to a PC and play them through its sound card. This post covers the first half of one very long sitting, spent getting the board to transmit a single Ethernet frame.

The path runs from the radio chip into the FPGA logic, then by DMA (hardware that copies data into memory on its own) to the processor side, then out through the GEM, the Zynq's built-in Ethernet controller. The GEM takes its work from a ring of descriptors, small records in memory that say where each outgoing packet lives, arranged in a circle. So we needed to build that transmit ring and configure the controller. That sounds easy.

***

Setting a bit called `TXGO` is meant to start transmission. It was being set and then just sitting there, with nothing sent. With the datasheet and the technical reference manual at hand, the work settled into a routine: a hypothesis backed by a real citation from the manual, implemented, tried on hardware, with a report on whether it moved anything. I had five register-level ideas tested and eliminated this way: a glitch in a live clock divider, the readiness of the receive queue pointer `RXQBASE` and the DMA it shares, the byte-order bit in `DMACR`, the burst length field in the same register, and an explicit reset of the controller followed by the full initialisation sequence from the manual (UG585), which had been skipped entirely.

Earlier experiments had left me with a tool chain based on XSDB, Xilinx's command-line debugger. I had it brought up end to end, with a batch script to launch `xsdb` and a direct PowerShell connection to the board's serial port. That turned the rest of the day from describing a test into running it and reading the result. That shift mattered more than any single register fix.

Testing the reset idea on a real power cycle then produced a hard hang. The JTAG debugger's own `stop` command timed out, the serial port went silent, and a second attempt left the debug port wedged so badly that only another power cycle cleared it. The newly added reset code got the blame and was disabled. I argued that this was wrong, from what had and had not changed, before any more debugging showed it.

This board boots entirely over JTAG, with no first-stage loader and nothing stored in flash that starts by itself. The FPGA's configuration, the bitstream, lives in volatile memory that forgets everything at power-off, and it had not been loaded again after either power cycle. Every successful test all session had been riding on a configuration loaded once, hours before the debugging began. Vivado's hardware manager confirmed the device as not programmed. After loading things in the right order (bitstream, then processor system set-up, then application), the very next test produced the first completed transmission of the whole investigation. A packet capture on the PC confirmed a real frame had arrived: source `02:00:de:ad:be:ef`, broadcast, 142 bytes.

***

Wireshark, the packet capture program, then showed two identical packets for each single trigger, on the same interface with the same displayed timestamp. The first explanation was a known quirk in which the Windows capture driver records a packet twice, with the identical timestamps as support. I pushed back from what I could see at the desk:

> "The fact that they have the same timestampt makes me think of wireshark duplication (in my case indicated as 5909.102810, hence down to the microsecond, still could see two packets on 40ns period)"

Extracting per-packet timestamps from the capture file did not settle it. The underlying capture clock was rounded to whole microseconds despite a field that claimed nanoseconds, so equal times could not separate one frame recorded twice from two frames less than a microsecond apart. The answer came from outside the capture altogether: the network card driver's own packet counters, compared with an idle control run to exclude background traffic. In two isolated trials, each trigger added exactly 2 frames. The hardware really was sending twice.

The cause was my ring of one. It had a single descriptor with the "wrap" bit set, pointing back to itself. The controller runs freely: once told to send with `TXGO`, it is supposed to clear the bit itself, and it came round to the same descriptor faster than that happened, so it sent the packet again. Real drivers use rings of dozens or hundreds of entries, and the documentation had hinted at it. I made the ring 64 entries and called it good.

***

Rebuilding the ring raised a design question. The same ring would have to serve two producers: commands and replies over UDP (a simple, connectionless network protocol) that would replace the serial console, and later a stream of samples written by the FPGA logic. Radio data only flows from board to PC, and the other direction carries nothing but small requests. Letting the logic write directly into the buffers would be trickier than I first thought, since it would then have to assemble entire frames.

The design we settled on keeps the logic's job small. It never builds an Ethernet frame; it only deposits raw data into a space that software has already reserved. Software owns every header and still hands each descriptor to the controller. The same reserve and commit rule serves a tiny command reply and a fast sample producer, with no special cases. I added one rule, with its reason:

The commit step in `eth0.c` arms the descriptors in a deliberate order and ends with a memory barrier before starting the controller:

```c
void eth_tx_commit(uint16_t len){
    uint32_t content_idx = tx_next * 2u;
    uint32_t trailer_idx = content_idx + 1u;
    uint32_t trailer_wrap = (trailer_idx == GEM_TX_RING_SIZE - 1u) ? (1u << 30) : 0u;
    GEM_DESC_BUF(trailer_idx)   = FRAME_BASE_ADDR + tx_next * sizeof(eth_frame);
    GEM_DESC_FLAGS(trailer_idx) = (0u << 31) | trailer_wrap | (1u << 15) | 0u;
    GEM_DESC_BUF(content_idx)   = FRAME_BASE_ADDR + tx_next * sizeof(eth_frame);
    GEM_DESC_FLAGS(content_idx) = (0u << 31) | (0u << 15) | len;
    __asm__ volatile ("dsb" ::: "memory");
    GEM_NWCTRL = GEM_NWCTRL | (0x1u << 9);
    tx_next = (tx_next + 1u) % GEM_TX_FRAME_SLOTS;
}
```

> "There should never be the situation where we fill a buffer faster than it's discharged... for this application if we can't stay behind we drop samples... not handling the null is not only cheap, it's correct for the application."

Testing the new ring crashed the processor at once. A read-only halt over JTAG showed it parked in abort mode, and the disassembly led to an exact instruction inside the new ring code. The ring was not at fault. My start-up file, `startup.S`, had never cleared `.bss`, the memory region where C variables that should begin at zero are kept. Nothing had needed it before, because every earlier line of this firmware simply poked registers; the ring's index was the first variable that had to persist. A thing every C programmer assumes without thinking had been missing since the first commit, and unrelated new code found it.

The missing step, now in `startup.S`:

```armasm
    ldr     r0, =__bss_start
    ldr     r1, =__bss_end
    mov     r2, #0
3:
    cmp     r0, r1
    strlt   r2, [r0], #4
    blt     3b
```

With transmit finally solid, reception came together quickly, until it very much did not. That is [the second half of the day]({{< ref "blog/20260927_longest_day_part2_rx_and_midnight_mystery.md" >}}).
