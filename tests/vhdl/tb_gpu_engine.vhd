-- tb_gpu_engine: one engine job (clear, scene, drop, draw) for a view's pos_mm into
-- gpu_fb's back buffer (Stage 1b M4). Drafted with generative AI (Claude Opus, Stage 1b
-- coder session); starting point: tests/vhdl/tb_gpu_draw.vhd.
--
-- Prints "TB_GPU_ENGINE PASS heading=.. clear=.. scene=.. drop=.. instances=..
-- vertices=.. skip=.. clip=.. setup=.. spans=.. pixels=.. drain=.. total=.. elapsed=.."
-- (elapsed: job_start to job_done, counted here) and dumps the buffer as tb_gpu_raster.
-- RST_AT > 0 (ruling R71, one reset for every block): in the job's cycle RST_AT the
-- engine and gpu_fb are reset for one cycle; for the RST_GAP cycles after it nothing
-- of the old job may run on (no buffer write: the clear's, the pixels'; the scene's
-- phase, drop scan and head search off: FAIL otherwise); then a job for POS_B starts,
-- and the counts, elapsed and the buffer are that job's.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use ieee.std_logic_textio.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity tb_gpu_engine is
  generic (
    POS    : natural;
    DUMP   : string;
    DITHER : natural := 0;
    LIMIT  : natural := 1536;
    FLAT   : boolean := true;
    EMPTY  : boolean := false;
    SLOW   : natural := 0;
    RST_AT : integer := -1;
    POS_B  : natural := 0;
    RST_GAP : natural := 64
  );
end entity;

architecture sim of tb_gpu_engine is
  signal clk  : std_logic := '0';
  signal stop : boolean := false;
  signal rst, swap, job_start, job_done, busy : std_logic := '0';
  signal clear_start, clear_done, front, front_valid : std_logic;
  signal p_dr_en, dr_en, fw_en : std_logic;
  signal p_dr_addr, dr_addr, fw_addr : faddr_t;
  signal dr_data, fw_depth : depth_t;
  signal fw_colour : c12_t;
  signal sr_en : std_logic := '0';
  signal sr_addr : faddr_t := (others => '0');
  signal sr_data : c12_t;
  signal dump_mode, t_dr_en : std_logic := '0';
  signal t_dr_addr : faddr_t := (others => '0');
  signal heading : yaw_t;
  signal counts : ecnts_t;
  signal pos_s : unsigned(23 downto 0) := to_unsigned(POS, 24);
begin
  clk <= not clk after 12.5 ns when not stop;

  u_e : entity work.gpu_engine generic map (G_FLAT => FLAT, G_LIMIT => LIMIT, G_EMPTY => EMPTY,
                                         G_HEAD_SLOW => SLOW)
    port map (clk => clk, rst => rst, job_start => job_start, pos => pos_s,
              dither => to_unsigned(DITHER, 2), job_done => job_done, busy => busy,
              heading => heading, counts => counts, clear_start => clear_start,
              clear_done => clear_done, dr_en => p_dr_en, dr_addr => p_dr_addr,
              dr_data => dr_data, fw_en => fw_en, fw_addr => fw_addr, fw_colour => fw_colour,
              fw_depth => fw_depth);
  u_fb : entity work.gpu_fb generic map (G_FLAT => FLAT)
    port map (clk => clk, rst => rst, clear_start => clear_start, clear_done => clear_done,
              swap => swap, front => front, front_valid => front_valid,
              pw_en => fw_en, pw_addr => fw_addr, pw_colour => fw_colour, pw_depth => fw_depth,
              dr_en => dr_en, dr_addr => dr_addr, dr_data => dr_data,
              sr_en => sr_en, sr_addr => sr_addr, sr_data => sr_data);
  dr_en <= t_dr_en when dump_mode = '1' else p_dr_en;
  dr_addr <= t_dr_addr when dump_mode = '1' else p_dr_addr;

  drive : process
    file o : text open write_mode is DUMP;
    variable ol : line;
    variable el : natural := 0;
    variable bad : boolean := false;
    variable hd_at_done : natural := 0;
    variable was_reset : boolean := false;
    procedure f(name : string; v : natural) is
    begin
      write(ol, " " & name & "=" & integer'image(v));
    end procedure;
  begin
    rst <= '1';
    wait until rising_edge(clk);
    rst <= '0';
    wait until rising_edge(clk);
    job_start <= '1';
    loop
      wait until rising_edge(clk);
      job_start <= '0';
      el := el + 1;
      if el = RST_AT and not was_reset then
        was_reset := true;
        rst <= '1';
        wait until rising_edge(clk);
        rst <= '0';
        for i in 1 to RST_GAP loop
          wait until rising_edge(clk);
          if << signal .tb_gpu_engine.u_fb.w_en_c : std_logic >> = '1' or
             << signal .tb_gpu_engine.u_e.u_s.sc_on : std_logic >> = '1' or
             << signal .tb_gpu_engine.u_e.u_s.dr_on : std_logic >> = '1' or
             << signal .tb_gpu_engine.u_e.u_s.srch : std_logic >> = '1' or busy = '1' then
            report "tb_gpu_engine: the old job runs on after the reset" severity error;
            bad := true;
          end if;
        end loop;
        pos_s <= to_unsigned(POS_B, 24);
        job_start <= '1';
        el := 0;
        next;
      end if;
      hd_at_done := to_integer(heading);      -- the heading in job_done's cycle (gpu_core samples it there)
      exit when job_done = '1';
      if el > 2000000 then bad := true; exit; end if;
    end loop;
    wait until rising_edge(clk);
    if busy = '1' then bad := true; end if;
    swap <= '1';
    wait until rising_edge(clk);
    swap <= '0';
    dump_mode <= '1';
    wait until rising_edge(clk);
    for a in 0 to G_BUF_PIXELS + 2 loop
      if a < G_BUF_PIXELS then
        sr_en <= '1'; sr_addr <= to_unsigned(a, 17);
        t_dr_en <= '1'; t_dr_addr <= to_unsigned(a, 17);
      else
        sr_en <= '0'; t_dr_en <= '0';
      end if;
      wait until rising_edge(clk);
      if a >= 3 then
        hwrite(ol, std_logic_vector(sr_data));
        write(ol, ' ');
        hwrite(ol, std_logic_vector(dr_data));
        writeline(o, ol);
      end if;
    end loop;
    write(ol, string'("TB_GPU_ENGINE "));
    if bad then write(ol, string'("FAIL")); else write(ol, string'("PASS")); end if;
    f("heading", hd_at_done);
    f("clear", counts(E_CLEAR)); f("scene", counts(E_SCENE)); f("drop", counts(E_DROP));
    f("instances", counts(E_DRAW + PH_INST)); f("vertices", counts(E_DRAW + PH_VERT));
    f("skip", counts(E_DRAW + PH_SKIP)); f("clip", counts(E_DRAW + PH_CLIP));
    f("setup", counts(E_DRAW + PH_SETUP)); f("spans", counts(E_DRAW + PH_SPAN));
    f("pixels", counts(E_DRAW + PH_PIX)); f("drain", counts(E_DRAW + PH_DRAIN));
    f("total", counts(E_TOTAL)); f("elapsed", el);
    writeline(output, ol);
    stop <= true;
    wait;
  end process;
end architecture;
