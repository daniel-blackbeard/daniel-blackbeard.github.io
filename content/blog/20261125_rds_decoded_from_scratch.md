---
author: "Daniel Blackbeard"
date: '2026-11-25T19:00:00+01:00'
draft: false
title: 'RDS in Python: Decoding a Station Name'
description: "Decoding FM RDS from scratch: a CIC decimator, two analysis scripts that misled, a false positive and finally readable Italian text."
cover:
  image: "images/pc_tool_tunning.jpg"
  alt: "Python tool used to decode radio packets from SDR showing the frequency used"
  relative: false
tags:
- hdl
- log
---

The RDS channel had been a noisy afterthought, full of signal leaking in from the stereo band. RDS is the slow data stream hidden inside an FM broadcast that carries the station's name and other text. This post follows it from noise to a decoded name.

The first stage is a five-stage CIC decimator, a filter that lowers the sample rate using only additions and subtractions. It went the way earlier signal processing blocks had. The difference section subtracted its own previous output instead of a properly delayed input. The registers were narrower than the theoretical growth of the numbers requires. The "valid" pulse was off by about one step. A missing output scaling stage caused wrap-around "noise" that looked like a design flaw and was not. A cycle-accurate testbench caught each in turn.

***

Next came two Python analysis scripts, and both had a flaw that would have produced a confident wrong answer if I had not tested them on data I already understood.

RDS bits are Manchester coded: every bit contains a flip in the middle. The first script looked for the symbol rate by autocorrelation, comparing the signal with a delayed copy of itself, and assumed there would be a positive peak one symbol later. On synthetic random data, where I knew roughly what to expect, there was almost no correlation at that delay. The real signature is a negative dip at half a symbol. The theory behind the detector was wrong.

The decoder script then reported "structured RDS group sync found", along with roughly 150 different candidate programme identification codes. What broke it open was asking whether any of this could be turned into something a person can read, or was gibberish. A station's code never changes, so 150 values in one capture confirmed nothing at all. The threshold for the verdict had been set using a short synthetic test, ignoring how many lucky matches the far longer real capture would produce. The fix was to compute the chance rate for the real conditions.

The corrected script, `rds_decode.py`, works out what chance alone would produce:

```python
chance_rate = 5 / 1024
expected_hits = n_windows * chance_rate
expected_pairs = n_windows * chance_rate ** 2
expected_triples = n_windows * chance_rate ** 3
```

***

Data arrives in blocks, each ending in a check word combined with a fixed pattern called an offset word that says which block it is. The corrected decoder demands a run of three or more consecutive good blocks instead of an isolated pair, which cut the rate of chance matches from roughly 0.5 to about 0.004. The same 30-second capture then gave 823 offset word hits where chance would give about 174, a run of 74 consecutive blocks, one station code repeating 134 times and a programme name that came out as legible Italian.

The readable text settles it better than any statistic. A confidence figure can say something is probably real, while words that match a broadcast cannot be produced by luck.

Instead of building the whole chain in hardware in one push, I kept the Python version as the reference and wrote a staged plan for porting the symbol demodulator, block synchronisation and text extraction into the FPGA myself, one stage at a time, as a deliberate learning exercise.
