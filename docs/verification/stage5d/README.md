# Densha 99 Stage 5d build test · 17 December 2026

**PASS with warnings** on Nexys A7-100T (xc7a100tcsg324-1). The default 3D build completed at 40 MHz. No source or script edits were needed. All archived inputs matched byte for byte after the run.

Densha 99, commit bcb6d6d93859 (2026-12-16), zip made 2026-12-17
Full commit hash: bcb6d6d9385933fa3d163c7a961d8a35be7720d3

## Gameplay timing

None of the five slowest paths starts or ends in game_fsm (u_game). All five are in u_render. No timing failure calls for an extra scoring pipeline stage. Timing passed with little margin, so check it again after changes.

```text
vivado v2026.1 (64-bit)
Setup timing    WNS 0.121 ns, failing paths 0          PASS
Hold timing     WHS 0.020 ns                         PASS
LUT-RAM         1837 primitives (table 1837, the vertex cache and flags; 1653..2296)  PASS
Worst 5 setup paths (start -> end, slack ns):
   u_render/gen_3d.u_core/u_eng/u_d/u_s/vy_reg[1][0]/C -> u_render/gen_3d.u_core/u_eng/u_d/u_s/evalid_reg[1]_rep/D  0.121
   u_render/gen_3d.u_core/u_eng/u_d/u_s/vy_reg[1][0]/C -> u_render/gen_3d.u_core/u_eng/u_d/u_s/evalid_reg[2]_rep/D  0.249
   u_render/gen_3d.u_core/u_eng/u_d/u_s/vy_reg[1][0]/C -> u_render/gen_3d.u_core/u_eng/u_d/u_s/evalid_reg[1]/D  0.368
   u_render/gen_3d.u_core/u_eng/u_d/u_s/vy_reg[1][0]/C -> u_render/gen_3d.u_core/u_eng/u_d/u_s/evalid_reg[2]/D  0.734
   u_render/gen_3d.u_core/u_eng/u_d/u_s/vy_reg[1][0]/C -> u_render/gen_3d.u_core/u_eng/u_d/u_s/mid_reg[9]/D  2.437
```

## Report review

- All user-specified timing constraints met. TNS and THS 0.000 ns. No failing setup or hold endpoints. Both no_clock and unconstrained_internal_endpoints were zero. External I/O paths are excepted in the supplied XDC.
- CDC reported 19 safe, 0 unsafe and 0 unknown. All 38 ASYNC_REG flip-flops retained. No matching warnings or errors for ignored synchronizers, sensitivity lists, process(all), start_note or osc_param.
- Zero DRC errors and zero latches. All 14 VGA outputs packed in I/O blocks. AUD_PWM uses OBUFT.
- Methodology warnings included SYNTH-5 (44 distributed RAM mappings), SYNTH-6 (8 RAM timing notices) and SYNTH-10 (8 wide multipliers).
- Block RAM is tight. u_render uses 107 RAMB36 and 48 RAMB18, or 131 of 135 tiles against 126 predicted. Only four tiles remain.
- u_render uses 32 DSPs against 33 predicted. gpu_scene used 7 vs 4, gpu_pixel 2 vs 4 and densha_render 0 vs 2. u_phys uses zero and u_game uses three. Total 35 of 240.
- Synthesis flagged pp_reg and pal_reg for register storage. No engine memory was flagged and all 22 checked instances matched. The 102 removed-logic messages were in graphics modules. None named game_fsm.
- The probe passed its baseline and both Boolean overrides. Vivado ignored assertions in modes 1–3. Synthesis alone cannot verify those assertions.

## Runs and board programming

Vivado ran `scripts/build_probe.tcl` and the default 3D `scripts/build.tcl` in batch mode. The standalone GPU check ran on an earlier release only. This test skipped the optional flat build and did not include behavioral simulation.

On 17 December, `scripts/program.tcl` loaded the verified 3D bitstream onto `xc7a100t_0` via JTAG. Vivado reported startup HIGH and `PROGRAM_OK`. The script prints a DONE LED message automatically. No visual confirmation was recorded. Reload after power loss.

See the [build summary](summary.txt) and [probe output](probe_summary.txt). The separate `Densha99-Stage5d-results.zip` contains the build logs and detailed timing reports. It predates programming.

## SHA-256

- Input ZIP `585cf99ef2cb6c2a6db275d45e29cbec052687b59f57341c1f59a953db7721d3`
- densha_top.bit `3079ec2d425287beb0a823bbeae5a748178ae4907ea2babd692298decb551d15`
