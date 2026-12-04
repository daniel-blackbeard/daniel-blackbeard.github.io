---
author: "Daniel Blackbeard"
date: '2026-09-10T19:00:00+02:00'
lastmod: '2026-12-04T08:00:00+01:00'
draft: false
title: 'RISC-V Pipeline: Closing Timing at 100 MHz'
description: "Building a five-stage RV32I RISC-V pipeline in SystemVerilog: forwarding, load-use hazards, branch resolution and closing timing at 100 MHz."
cover:
  image: "images/riscv_arty.jpg"
  alt: "Digilent Arty A7 FPGA board running pipelined RISCV32I core at 100MHz"
  relative: false # To use relative path for cover image, used in hugo Page-bundles
tags:
- hdl
- arch
- log
---

The processor I built had to run at 100 MHz on an Arty A7-100T board, straight from the board's own oscillator, with no PLL (a circuit that multiplies or divides clocks) to help. This post is about getting a pipelined RISC-V core there: one wrong fix, a diagnosis that turned out to be bigger than any tidying of the code could solve, and a few deliberate changes to the architecture, some of which simplified other parts of the design as a side effect.

The [single-cycle RISCV32I post]({{< ref "blog/20260724_single_cycle_riscv_datapath.md" >}}) ended with a promise: "this single-cycle design became the baseline for the pipelined RISCV32I CPU I'm currently building... that comparison is next up." Writing it took longer than expected, because the pipeline got finished and its timing closed, and I moved on before putting it into words. The project is no longer fresh in my head, so what follows is reconstructed from the actual hardware description and the real Vivado timing reports.

RV32I is the basic 32-bit integer instruction set of RISC-V. A single-cycle processor does all the work for one instruction within one tick of the clock. A pipelined one splits the work into stages, here five of them, so that several instructions are in progress at once, like cars on an assembly line. The stages are fetch, decode, execute (EX), memory access (MEM) and write-back (WB). The design also needs full forwarding, shortcuts that hand a fresh result to a later instruction before it has been stored, and a load-use hazard detector, which pauses the line when an instruction needs data still on its way from memory.

I set the 100 MHz number myself. The design did not force it, but matching the board's oscillator was an obvious line to hold, one I would not drift away from once it became inconvenient. Written down as a constraint, it turns "is this fast enough" into a yes or no line in a timing report.

***

A review of the pipeline code turned up the usual worthwhile problems before timing analysis even started. The `flags` output of the ALU (the arithmetic and logic unit) was left unconnected at the top level. The block RAM used for data memory had no initialisation or clearing on reset. The load-use detector, recurring from the single-cycle project, did not check for register `x0`, which in RISC-V always reads as zero:

```systemverilog
//assign stall = (curr_inst_type == L_TYPE) & ((next_rs1 == curr_rd) | (next_rs2 == curr_rd));
assign stall = (curr_inst_type == L_TYPE) & (curr_rd != 5'b0) & ((next_rs1 == curr_rd) | (next_rs2 == curr_rd));
```

Without the `curr_rd != 5'b0` term, `lw x0, 0(x6)` followed by anything that reads `x0` would insert a pointless stall, treating a write that can never happen as a real dependency. Branches use `x0` as a source of zero all the time.

None of that was the timing problem. The critical path is the slowest route a signal must travel between two flip-flops (one-bit memory elements) within a single clock cycle. Tracing it by hand in the synthesis report showed the forwarding selection feeding the ALU, the ALU result feeding the branch decision, and the decision feeding the multiplexer (a signal selector) that picks the next program counter. All of it landed, in the same cycle, on the synchronous reset pins of the roughly 45 flip-flops between decode and execute, in a module called `reg_id_ex`.

Vivado had recognised "clear this register to an empty value when flush is asserted" as a reset pattern and wired the `flush` signal directly to every one of those pins. One signal now had to reach 45 flip-flops and more across the module, a fanout (number of destinations) of over 70 on the final net. The wiring, not the logic, was consuming 83% of the delay.

***

My first attempt at shortening the path restructured the data. Instead of making the same five-way choice twice, once for forwarding and once for the final register write, one result field, `ex_result`, would be computed where the ALU result first appears and carried forward. The first implementation had a bug:

```systemverilog
always_comb begin
  case(mem_wb_ctrl.reg_src)        // WRONG — this belongs to the MEM-stage instruction
    REGSRC_ALU    : ex_result = alu_res;         // these are all EX-stage (current-cycle) values
    REGSRC_PC_4   : ex_result = ex_pc_plus_4;
    REGSRC_PC_IMM : ex_result = pc_plus_imm;
    REGSRC_IMM    : ex_result = ex_imm;
    default       : ex_result = alu_res;
  endcase
end
```

The selector read `mem_wb_ctrl.reg_src`, the control field of whatever instruction sat in the memory stage in order to choose between values belonging to the instruction in the execute stage. Whenever the two did not happen to share an encoding, the wrong candidate was picked silently, breaking register writes and both forwarding paths for most instructions. I caught it before trusting any timing figure from that build, since a report on broken logic proves nothing about the design you mean to ship.

The idea itself never reached the final design. The real fix closed timing on its own, so `reg_ex_mem`, the register between execute and memory, still carries `alu_res`, `pc_plus_4`, `pc_plus_imm` and `imm` as four separate fields.

With the selector bug fixed and `flush` narrowed to the few bits that needed it (`reg_w_en`, `mem_w_en`, the instruction type used for load hazards, and `pc_src`), the numbers barely moved. The worst negative slack, the amount by which the slowest path misses the clock, was still **-5.427ns** after routing, on the same kind of path, across 364 to 366 failing endpoints. That is roughly half the clock period.

The size of the miss was the useful clue. Even a perfectly narrow flush signal still had to pay for a 32-bit ALU operation, the forwarding selection and the gate that merges the result into `flush` before reaching any register. That is realistically 8 to 10 levels of logic at the very least, already several nanoseconds on this family of FPGA once wiring is counted. Local clean-up was never going to recover half a period. The remaining options were a deeper pipeline or a slower clock, and 100 MHz was the part I was not willing to move. Resolving branches one stage later was the most immediate way to deepen the path, so that is what I built.

***

The decision on branches and jumps moved from the execute stage to the memory stage. The program counter and `flush` now work from values already stored in a register, instead of the raw output of the execute logic:

```systemverilog
always_comb begin
    case(mem_if_ctrl.pc_src)
        PCSRC_PC_4   :  pc = pc_plus_4;
        PCSRC_PC_IMM :  pc = mem_pc_plus_imm;                        // JAL
        PCSRC_ALU    :  pc = {mem_alu_res[31:1], 1'b0};               // JALR
        PCSRC_BRANCH :  pc = mem_alu_branch ? mem_pc_plus_imm : pc_plus_4;
        default      :  pc = pc_plus_4;
    endcase
end

assign flush = (mem_alu_branch | mem_inst_type == JAL_TYPE | mem_inst_type == JALR_TYPE);
```

The extra register between "the ALU has decided" and "the program counter has to act" is what bought back the time. The price is a heavier penalty: a taken branch or jump (`JAL`, `JALR`) now throws away three partly processed instructions instead of two. It is a deliberate trade of more wasted cycles for a correct design at the target speed, and nothing in this project is sensitive enough to latency to make it expensive.

Going back through the changes, I noticed that the move had also made the stall much cheaper to wire up. Previously the program counter was a real register, explicitly held during a stall, and both the instruction memory and the register after it needed their own `stall` inputs. Three separate places had to get it right. In the current design the program counter is pure combinational logic (it has no memory of its own), and the stall matters in one line upstream of everything else:

```systemverilog
assign pc_plus_4 = stall ? pc_next : pc_next + 4;
```

When stalled, the counter simply holds its value. The address given to the instruction memory does not change, so the memory keeps re-reading the same word and never needs to know a stall is happening:

```systemverilog
// instruction_memory.sv — no stall port anymore
always_ff @(posedge clk) begin
    inst <= rom[addr[INST_MEM_ADDR_SIZE-1:2]];
end
```

The register between fetch and decode shrank in the same way, to a plain pass-through with neither a `stall` nor a `flush` port:

```systemverilog
module reg_if_id(
    input  logic                          clk,
    input  logic                          rstb,
    input  logic                   [31:0] i_pc,
    input  logic                   [31:0] i_inst,
    output logic                   [31:0] o_pc,
    output logic                   [31:0] o_inst
);

always_ff @(posedge clk) begin
    o_pc <= i_pc;
end

assign o_inst = i_inst;

endmodule
```

I had not set out to simplify anything. Freezing the counter at the source meant that everything downstream saw a stable instruction during a stall without being told to hold it.

***

The register file, the processor's 32 working registers, went back to being boring. The earlier pipeline had made its read ports synchronous (answering one clock later), the way block RAM naturally behaves. That required a clever and fragile alignment in which the register file's own output supplied the one cycle of delay that the two source operands needed, so the following register passed them straight through. It worked only as long as the timing of two separate modules stayed exactly matched.

Once the real bottleneck turned out to be the branch chain, the cleverness stopped earning its keep. The final version reads immediately, as the single-cycle design always did:

```systemverilog
logic [31:0] regs[0:31];

always_ff @(posedge clk) begin
    if(~rstb) begin
        for(int i=0; i<32; i++) begin
            regs[i] <= '0;
        end
    end
    else if(wr_en) begin
        regs[addr_rd] <= (addr_rd == 5'b0) ? '0 : wr_reg;
    end
end

assign rs1 = regs[addr_rs1];
assign rs2 = regs[addr_rs2];
```

The register after it took back the one honest stage of delay that had been split across two modules:

```systemverilog
o_rs1 <= i_rs1;
o_rs2 <= i_rs2;
```

A 32-entry file is small enough that an immediate read was never going to stand between this design and 100 MHz.

Another change attacks the same critical path from a different side. A branch used to run the ALU as a subtraction and read the answer from the result's zero and sign bits, so the decision had to wait for a full 32-bit subtractor even though only a comparison was needed. The final ALU compares the two inputs directly, whatever operation it happens to be performing that cycle:

```systemverilog
// Flags — all computed directly from op1/op2, independent of op_sel/res
assign flags[3] = (op1 == op2);                                // zero / equal
assign flags[2] = ($signed(op1) < $signed(op2));                // slt
assign flags[1] = (op1 < op2);                                  // sltu
assign flags[0] = (op1[31] == op2[31]) && (res[31] != op1[31]); // overflow (arith-only, not on branch path)
```

A comparator is a shorter structure than a subtractor followed by a test for zero, and the branch decision now runs alongside the adder instead of behind it. On the one path that had already caused the most trouble, it was worth doing even after timing had closed.

The most visible change is that every enumerated control signal moved to one-hot encoding, where each choice gets its own bit and exactly one is set:

```systemverilog
// riscv_pipeline_base
typedef enum logic [3:0] {
  ADD  = 4'b0000,
  SUB  = 4'b0001,
  AND  = 4'b0010,
  OR   = 4'b0011,
  XOR  = 4'b0100,
  SLL  = 4'b0101,
  SRL  = 4'b0110,
  SRA  = 4'b0111,
  SLT  = 4'b1000,
  SLTU = 4'b1001
} alu_op_t;

// riscv_pipeline_improved
typedef enum logic [9:0] {
  ADD  = 10'b00_0000_0001,
  SUB  = 10'b00_0000_0010,
  AND  = 10'b00_0000_0100,
  OR   = 10'b00_0000_1000,
  XOR  = 10'b00_0001_0000,
  SLL  = 10'b00_0010_0000,
  SRL  = 10'b00_0100_0000,
  SRA  = 10'b00_1000_0000,
  SLT  = 10'b01_0000_0000,
  SLTU = 10'b10_0000_0000
} alu_op_t;
```

The same treatment went to `pc_src_t`, `reg_w_src_t`, `mem_d_size_t`, `mem_d_sign_t`, `alu_comp_t` and the forwarding selector `reg_fw_t`. Ten bits to name ten operations looks wasteful, but the design uses 1458 flip-flops on a device with over 126,000, so the extra ones cost nothing that mattered. In return, every decision downstream checks whether one particular bit is set instead of matching a whole binary pattern, which is shallower logic at every point that uses the signal.

***

The final report:

```
    WNS(ns)      TNS(ns)  TNS Failing Endpoints  TNS Total Endpoints
      0.485        0.000                      0                 2931

All user specified timing constraints are met.
```

After synthesis alone the margin is a little tighter, +0.427ns. On the XC7A100T the design takes 1403 look-up tables (2.21%, the FPGA's basic logic blocks) and 1458 flip-flops (1.15%). The stress test that exercises both forwarding paths, both sides of the load-use hazard, every branch condition, `JAL`, and the `JALR` case where a naive target address mask goes wrong still passes all 31 checks on the exact design that met timing:

```
PASS [4]       x4  (EX/MEM fwd) = 0x0000003c
PASS [5]       x5  (MEM/WB fwd) = 0x00000032
PASS [7]     x7  (load-use rs1) = 0x00000033
PASS [9]     x9  (load-use rs2) = 0x0000003d
PASS [28]  x31 == x27 (jalr &~1) = 0x0000009c
=== ALL 31 CHECKS PASSED ===
```

Later versions of that test carry hand-written program counter comments beside the awkward instructions, such as `# PC=0x34` and `# PC=0x70`, from checking the expected behaviour against a real disassembly instead of trusting the assembler blindly.

***

While going through the final data memory for this post I found something I am not certain is intentional. The earlier pipeline split storage into four byte-wide block RAMs with masking on writes and sign extension on reads, so it supported the instructions that load and store single bytes and 16-bit halves (`LB`, `LH`, `LBU`, `LHU`, `SB`, `SH`) as well as whole words. The final data memory is a single 32-bit block with none of that left:

```systemverilog
module data_memory(
    input  logic                          clk,
    input  logic                          w_en,
    input  logic [DATA_MEM_ADDR_SIZE-1:0] addr,
    input  logic                   [31:0] data_in,
    output logic                   [31:0] data_out
);
// RISCV addressing is per byte, however this module will return an entire word of 4bytes
// Processing of this word happens outside this block
```

Nothing outside the block in the current `riscv_datapath.sv` does that processing any more; `data_out` goes straight into the write-back selector. The tests never notice because they only use `sw` and `lw`, the whole-word instructions. From the evidence alone I cannot tell whether this was a deliberate narrowing of scope or a gap left by some other change. Before anyone builds on this version, the byte handling should be restored or the design labelled as word access only.

The ALU was a childhood fixation of mine and the reason I got into any of this. Building a processor by hand, from single-cycle to pipelined, on real hardware, closes that thread. I have no next step queued for it. If I need serious processing power later I will reach for an established core or a complete system on chip, and the interest may come back one day.
