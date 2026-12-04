---
author: "Daniel Blackbeard"
date: '2026-12-04T08:00:00+01:00'
draft: false
title: 'RDS on Hardware: The Station Name Appears'
description: "Finishing an FPGA RDS decoder: simpler block synchronisation, text extraction, a debug channel for 592 bits and the first live reception."
cover:
  image: "images/rds_decode.jpg"
  alt: "PC python tool showing RDS decoding and lock status"
  relative: false
tags:
- hdl
- log
---

Two days earlier, the station's name had come out of a Python script. Today it came out of the FPGA, from hardware I had built by hand one stage at a time: the same programme identification code, the same name and a long RadioText string, read from a live Italian broadcast through the RDS data channel.

The hard stage was block synchronisation, finding where each 26-bit block of data begins. My first design had three state machines (circuits stepping through fixed states) in a relay. Each hunted for a match, confirmed it 26 bits later and handed over to the next. It failed in ways that were individually easy to explain and collectively confusing. A counter started at 1 and compared at 25, one bit early, which I fixed in the first machine and forgot in the other two. A "valid" signal stayed high instead of pulsing for one cycle, so a testbench counted nearly 22 million events where 38 were expected. Underneath both, each machine dropped its chain after a success and took up whatever match came next, so "three matches" could mean three links from three unrelated alignments.

The correct rule is far simpler. A real match only ever looks exactly 26 bits back, so a chance match falling between two genuine ones must not interfere. Recast as a look back over the block types seen in the last 52 bits, lock became one comparison at three fixed positions, 52, 26 and 0 bits ago, plus a single 26-bit block counter afterwards. A hundred and fifty-six flip-flops, the one-bit memory elements, replaced open-ended counters tracking every possible alignment. It felt almost embarrassingly simple once seen. A state machine is the natural way to think about events unfolding in time, and the gain came from laying the same problem out in space.

The three-position comparison in `rds.sv`:

```systemverilog
always_comb begin : SYNC_SEQUENCE_CHECK
    ok_52_26    = ((t_m52 == OFFSET_A) & (t_m26 == OFFSET_B))
                | ((t_m52 == OFFSET_B) & ((t_m26 == OFFSET_C) | (t_m26 == OFFSET_CP)))
                | (((t_m52 == OFFSET_C) | (t_m52 == OFFSET_CP)) & (t_m26 == OFFSET_D))
                | ((t_m52 == OFFSET_D) & (t_m26 == OFFSET_A));
    ok_26_now   = ((t_m26 == OFFSET_A) & (t_now == OFFSET_B))
                | ((t_m26 == OFFSET_B) & ((t_now == OFFSET_C) | (t_now == OFFSET_CP)))
                | (((t_m26 == OFFSET_C) | (t_m26 == OFFSET_CP)) & (t_now == OFFSET_D))
                | ((t_m26 == OFFSET_D) & (t_now == OFFSET_A));
    ok_last_now = ((last_type == OFFSET_A) & (t_now == OFFSET_B))
                | ((last_type == OFFSET_B) & ((t_now == OFFSET_C) | (t_now == OFFSET_CP)))
                | (((last_type == OFFSET_C) | (last_type == OFFSET_CP)) & (t_now == OFFSET_D))
                | ((last_type == OFFSET_D) & (t_now == OFFSET_A));
end
// ...
end else if(ok_52_26 & ok_26_now) begin
    o_locked      <= 1'b1;
    blk_cnt       <= '0;
    last_type     <= t_now;
    o_block_data  <= syn_barrel[25 -: 16];
    o_block_type  <= t_now;
    o_block_valid <= 1'b1;
end
```

***

The stage that extracts the code, name and text had a classic waiting bug. Each state decided whether to advance or fall back to the start from a pulse lasting one cycle, but the next block does not arrive for another 26 symbols, about 22 milliseconds or something like 650,000 clock cycles. Every waiting state fell back on the very next cycle. The waveform viewer never showed it, because a one-cycle blip is invisible when zoomed out far enough to see 650,000 cycles.

Two more sat behind it. One character was sampled during another character's pulse, so it silently held a duplicate. And each new group of letters overwrote the entire output register instead of its own 16-bit slot, so a corrupted log value decoded to the last group's two letters mangled by a shift that assumed it owned the whole word. The earlier description of this stage had stressed where each character ends up and under-stressed the more important point, that one group must only touch its own slot.

***

Getting the result out raised a design question I sat with for a while. The debug channel carries one 16-bit sample at a time, 48,000 times a second, and I had 592 bits of text and status to send continuously without real added complexity.

I asked for suggestions, and the answer I took was to stop treating it as a stream. Every sample became an address and a byte, and a scanner sweeps all 75 bytes, covering the identification code, name, RadioText and a lock flag, once every 1.56 milliseconds. The PC keeps a table indexed by address. There is no framing, a marker can never be confused with ordinary text, a lost sample only delays one byte until the next sweep, and a listener can join at any point and have the whole picture within one sweep.

The whole scanner is a counter and one register in `dsp.sv`:

```systemverilog
always_ff @(posedge clk) begin : RDS_SCAN
    if(~rstb) begin
        rds_scan_addr <= '0;
        rds_dbg_word  <= '0;
    end else if(mpx_demod_valid) begin
        rds_dbg_word  <= {1'b0, rds_scan_addr, rds_scan_byte};
        rds_scan_addr <= (rds_scan_addr == RDS_LAST_ADDR) ? 7'd0 : rds_scan_addr + 7'd1;
    end
end
```

I had the scheme checked before it touched hardware, by extracting the scanner from the mixer module, simulating it with known good text and decoding the output with the console's real functions. One run deliberately discarded 35 percent of the words to confirm that loss degraded gracefully. The PC console became simpler as it gained this: the old eye diagram and RDS spectrum views came out, since this channel is no longer really a signal, the audio channels were labelled for what they are, and stereo playback returned. It had been forced to mono while the stereo loop was not yet locking reliably.

***

On the first live contact the data flowed and the code, name and RadioText were all correct, but the signal-to-noise ratio was poor and lock dropped repeatedly before recovering on its own. I had three candidate explanations. The symbol clock runs at a nominal 48,000Hz while the real rate measures closer to 48,000.3Hz, about half a symbol of drift per minute. The synchroniser drops lock at the first bad block and needs three good ones to recover, with no tolerance and no error correction. Or the signal is simply noisy. Later the same day I settled on the last: the drops follow the signal-to-noise ratio, which varies with the surroundings, and are no design flaw. On that basis I am calling the project concluded.

The last change was a small comfort in the PC console. Tuning had meant writing a raw frequency value into a register by hand. It is now six buttons, minus 250, minus 25, minus 10, plus 10, plus 25 and plus 250kHz, which turn each step into the oscillator's setting behind the scenes, while the radio chip's centre frequency stays fixed at 98MHz and out of sight. A project that started with hexadecimal register writes typed by hand ends with a radio you tune by pressing a plus sign.
