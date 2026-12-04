---
author: "Daniel Blackbeard"
date: '2026-08-19T19:00:00+02:00'
lastmod: '2026-12-04T08:00:00+01:00'
draft: false
title: 'Zynq Bring-Up: Two Silicon-Only Bugs'
description: "First bring-up of a bare-metal Zynq-7020 SDR board with an AD9361: an inherited PS7 setup and two bugs that only real silicon could show."
cover:
  image: "images/hamgeek_board.jpg"
  alt: "HamGeek Zynq board during hardware bring-up"
  relative: false # To use relative path for cover image, used in hugo Page-bundles
tags:
- hdl
- log
---

After the RISC-V detour I am back on the radio side of things, which is where this whole hobby started for me. The new project, `fm_receiver`, is a software-defined radio (a radio whose tuning and decoding happen in digital logic and code) built on a HamGeek board. The board pairs a Zynq-7020, a chip with ARM processor cores and an FPGA (rewirable logic) side by side, with an AD9361, the radio chip at the heart of Analog Devices' own ADALM-Pluto. This post covers the first bring-up, the act of coaxing a new board into life, and two bugs that no simulation of mine could have shown.

I am building it with custom peripherals, bare-metal firmware (code with no operating system underneath), no first-stage boot loader and no vendor support library. The radio chip's start-up sequence is being derived register by register against ADI's own reference driver instead of copied from an example project. The FPGA tool, Vivado, runs entirely from scripts; I have never once created a `.xpr` project file for this. I will be documenting it the same way I documented the CPU build, as it happens, wrong turns included.

***

One part is not written from scratch. The PS7, the block that represents the processor system inside the Zynq, sets the clocks, the controller for the DDR memory (the board's main RAM) and the multiplexed pins. I inherited that block from the vendor's reference project instead of deriving it from the schematic.

That is a real double standard, and the reason for it is risk. Get the DDR3L timing or the pin and clock parameters slightly wrong by hand and the failure is rarely clean. The board turns flaky, and the platform underneath whatever bug you are chasing can no longer be trusted. Everything else in this project is worth re-deriving in order to learn it. The vendor's parameters have already been validated in silicon, including values such as the delays between the DDR memory and the processor, so re-deriving them would have bought risk without buying understanding.

The first task on the inherited design was mechanical: upgrading it from Vivado 2021 to 2025, which meant regenerating the PS7 block to the newer revision. Then came the obvious blinking LED, which was less immediate than it sounds. Blinking an LED from the FPGA fabric alone takes one trivial upload of a bitstream (the file that configures the logic). What I needed was proof that I could control the LED along this whole path, from a PC over the serial port (UART), through a processor write, across the on-chip AXI bus, into the logic:

```
PC->UART->PS store instruction->AXI->PL
```

Without this, I wouldn't be happy.

***

That milestone broke immediately. I had written my own `axi_interconnect`, a small address decoder that takes requests from one bus master (the side that starts a transfer) and hands each to one of several peripherals. It sat between the processor's `M_AXI_GP0` port and everything else in the design. Writing the bus logic by hand was a deliberate learning exercise. The moment I loaded the bitstream, the whole register console I had built over the serial port, my window onto every AXI request, went silent. Two independent bugs were stacked on top of each other.

The first was missing ID routing. AXI tags each request with an identification number, and the reply has to carry the same tag back. My interconnect passed through the address, length, size and burst fields, along with the data and response channels, but never touched `AWID`, `ARID`, `WID`, `BID` or `RID`. I had hardcoded the two reply tags, `BID` and `RID`, to zero and called it done. A real AXI3 master insists that the reply tag matches the one it sent. The PS7 does exactly that, so it stalled forever, waiting for a tag that would never arrive because my logic never produced it. My testbench (the simulated environment around a design) did not model a master that checks IDs, since I had never had a reason to think about it.

The reply tags now come back from whichever peripheral is selected. This is from `axi_interconnect.sv`, a block I have since retired:

```systemverilog
for (int j = 0; j < NUM_SLAVES; j++) begin
    if (aw_sel[j])   m_awready = s_awready[j];
    if (w_sel[j])    m_wready  = s_wready[j];
    if (ar_sel[j])   m_arready = s_arready[j];
    if (aw_sel_q[j]) begin
        m_bvalid = s_bvalid[j];
        m_bresp  = s_bresp[j];
        m_bid    = s_bid[j];
    end
    if (ar_sel_q[j]) begin
        m_rvalid = s_rvalid[j];
        m_rdata  = s_rdata[j];
        m_rresp  = s_rresp[j];
        m_rid    = s_rid[j];
        m_rlast  = s_rlast[j];
    end
end
```

The second was a peripheral sitting in unreachable address space. I had placed the SPI peripheral, `axi_spi`, which drives the simple serial link to the radio chip, at `0x8000_0000`. The Zynq-7000 reference manual fixes the system address map, and that address belongs to the window of a second port, `M_AXI_GP1`. My design only connects `M_AXI_GP0`, which covers `0x4000_0000`–`0x7FFF_FFFF`. Nothing in the logic or in timing analysis could flag the address as wrong. The processor side decides where an access goes before it ever reaches the FPGA.

Both bugs depend on things that live on the processor side of the boundary, how a real master behaves and how the address space is split, and neither is visible from a simulation of my own logic, however clean it looks.

***

Separately, the AD9361 was returning `0xFF` on every register read over SPI, no matter which address I asked for. The cause was almost embarrassing once found. The chip has a reset pin, `RESETB`, which holds it in reset while low, and my signal for it, `gpio_resetb`, had never been wired to a port at the top level of `fm_receiver.sv`. The pin floated, the chip stayed in reset, and its SPI interface had been dead the entire time I was debugging the interconnect.

One added port and one `assign` line later, the product ID register, `REG_PRODUCT_ID`, read back `0x0A`, matching the expected product and silicon revision. Writing a second register and reading it back confirmed that SPI worked in both directions.

The project now had its starting line: an LED blinking at my command, a radio chip answering over SPI, and a console on the serial port talking to real silicon through an AXI bus I had written. The console would run for a while and then stop responding, and finding out why took a week.
