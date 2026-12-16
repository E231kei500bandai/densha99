-- console_input: the arcade console (architecture §6; rulings R2, R6, R7, R47).
--
-- Drafted with generative AI (Claude Opus, Stage 2 coder session) for the
-- CPE 487 final project. Starting point: none (no course lab debounces its
-- inputs or counts switch notches).
--
-- Inputs, as an 18-bit word: sw_raw(15..0), btnc_raw (16), btnu_raw (17).
--   * Two synchroniser flip-flops per input (architecture §1 rule 7).
--   * One debounce counter per input: q changes on the DEB_CYCLES-th consecutive
--     cycle in which the synchronised input differs from q; any shorter run
--     never appears. Pin to q is DEB_CYCLES + 2 cycles (10 ms + 50 ns).
--   * Snapshot on frame_tick: sw, btnc, btnu, p_notch (popcount of SW15..10),
--     b_notch (popcount of SW9..2), eb_armed (SW1 and not SW0), eb_dump (SW0 and not SW1)
--     and gap_mask are registered together and change only on the edge after
--     frame_tick; done is that edge's one-cycle pulse.
--   * gap_mask bit i: switch i is down while a switch later in its bank's sweep
--     (from the base SW10 towards SW15, from the base SW9 towards SW2) is up (R138).
--     Example: SW9, SW7, SW6 up is B3 with SW8 flagged. Bits 1..0 are always 0.
--   * LEDs (registered): the snapshot's switches; with strobe_en, a flagged
--     switch's LED follows blink, and on eb_dump LED9..0 all follow blink.
--     LD16/LD17 red: strobe_en and eb_dump and blink, lit one cycle in
--     2^RGB_DIM_LOG2 (25 % in the on-phase, 12.5 % overall; manual's 50 % limit).
-- Twin: tools/densha/console.py.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_const_pkg.all;

entity console_input is
  generic (
    DEB_CYCLES : positive := DEBOUNCE_CYCLES
  );
  port (
    clk        : in  std_logic;
    rst        : in  std_logic;
    sw_raw     : in  std_logic_vector(15 downto 0);
    btnc_raw   : in  std_logic;
    btnu_raw   : in  std_logic;
    frame_tick : in  std_logic;
    strobe_en  : in  std_logic;
    blink      : in  std_logic;
    sw         : out std_logic_vector(15 downto 0);
    btnc       : out std_logic;
    btnu       : out std_logic;
    p_notch    : out unsigned(2 downto 0);
    b_notch    : out unsigned(3 downto 0);
    eb_armed   : out std_logic;
    eb_dump    : out std_logic;
    gap_mask   : out std_logic_vector(15 downto 0);
    led        : out std_logic_vector(15 downto 0);
    led_rgb_r  : out std_logic_vector(1 downto 0);
    done       : out std_logic
  );
end entity;

architecture rtl of console_input is
  constant NIN : natural := 18;
  subtype cnt_t is integer range 0 to DEB_CYCLES - 1;     -- max 399 999 at 10 ms
  type cnt_arr_t is array (0 to NIN - 1) of cnt_t;

  signal raw, s1, s2, q : std_logic_vector(NIN - 1 downto 0) := (others => '0');
  signal cnt : cnt_arr_t := (others => 0);
  -- both synchroniser stages: keep them adjacent and out of logic optimisation (metastability)
  attribute ASYNC_REG : string;
  attribute ASYNC_REG of s1 : signal is "TRUE";
  attribute ASYNC_REG of s2 : signal is "TRUE";

  signal sw_s, gap_s : std_logic_vector(15 downto 0) := (others => '0');
  signal btnc_s, btnu_s, armed_s, dump_s, done_r : std_logic := '0';
  signal p_s : unsigned(2 downto 0) := (others => '0');
  signal b_s : unsigned(3 downto 0) := (others => '0');
  signal led_r : std_logic_vector(15 downto 0) := (others => '0');
  signal rgb_r : std_logic_vector(1 downto 0) := (others => '0');
  signal dim : unsigned(RGB_DIM_LOG2 - 1 downto 0) := (others => '0');

  function popcount(v : std_logic_vector; lo, hi : natural) return unsigned is
    variable n : unsigned(3 downto 0) := (others => '0');
  begin
    for i in lo to hi loop
      if v(i) = '1' then
        n := n + 1;
      end if;
    end loop;
    return n;
  end function;

  function gap_f(v : std_logic_vector(15 downto 0)) return std_logic_vector is
    variable g : std_logic_vector(15 downto 0) := (others => '0');
    variable later : std_logic;
  begin
    later := '0';
    for i in 15 downto 10 loop            -- from the far end towards the base SW10 (R138)
      if v(i) = '0' and later = '1' then
        g(i) := '1';
      end if;
      later := later or v(i);
    end loop;
    later := '0';
    for i in 2 to 9 loop                  -- from the far end towards the base SW9
      if v(i) = '0' and later = '1' then
        g(i) := '1';
      end if;
      later := later or v(i);
    end loop;
    return g;
  end function;
begin
  assert DEB_CYCLES >= 1 report "DEB_CYCLES must be at least 1" severity failure;

  raw <= btnu_raw & btnc_raw & sw_raw;

  -- synchronise and debounce
  process (clk)
  begin
    if rising_edge(clk) then
      if rst = '1' then
        s1  <= (others => '0');
        s2  <= (others => '0');
        q   <= (others => '0');
        cnt <= (others => 0);
      else
        s1 <= raw;
        s2 <= s1;
        for i in 0 to NIN - 1 loop
          if s2(i) = q(i) then
            cnt(i) <= 0;
          elsif cnt(i) = DEB_CYCLES - 1 then
            q(i)   <= s2(i);
            cnt(i) <= 0;
          else
            cnt(i) <= cnt(i) + 1;
          end if;
        end loop;
      end if;
    end if;
  end process;

  -- frame snapshot
  process (clk)
  begin
    if rising_edge(clk) then
      if rst = '1' then
        sw_s    <= (others => '0');
        gap_s   <= (others => '0');
        btnc_s  <= '0';
        btnu_s  <= '0';
        armed_s <= '0';
        dump_s  <= '0';
        p_s     <= (others => '0');
        b_s     <= (others => '0');
        done_r  <= '0';
      else
        done_r <= frame_tick;
        if frame_tick = '1' then
          sw_s    <= q(15 downto 0);
          btnc_s  <= q(16);
          btnu_s  <= q(17);
          p_s     <= resize(popcount(q, 10, 15), 3);
          b_s     <= popcount(q, 2, 9);
          armed_s <= q(1) and not q(0);         -- R138: at rest, SW1 up and SW0 down
          dump_s  <= not q(1) and q(0);         -- both flipped; one switch alone does nothing
          gap_s   <= gap_f(q(15 downto 0));
        end if;
      end if;
    end if;
  end process;

  -- LED bars and the RGB strobe
  process (clk)
    variable l : std_logic_vector(15 downto 0);
  begin
    if rising_edge(clk) then
      if rst = '1' then
        led_r <= (others => '0');
        rgb_r <= (others => '0');
        dim   <= (others => '0');
      else
        l := sw_s;
        if strobe_en = '1' then
          for i in 2 to 15 loop
            if gap_s(i) = '1' then
              l(i) := blink;
            end if;
          end loop;
          if dump_s = '1' then
            l(9 downto 0) := (others => blink);
          end if;
        end if;
        led_r <= l;
        dim <= dim + 1;
        if strobe_en = '1' and dump_s = '1' and blink = '1' and dim = 0 then
          rgb_r <= (others => '1');
        else
          rgb_r <= (others => '0');
        end if;
      end if;
    end if;
  end process;

  sw        <= sw_s;
  btnc      <= btnc_s;
  btnu      <= btnu_s;
  p_notch   <= p_s;
  b_notch   <= b_s;
  eb_armed  <= armed_s;
  eb_dump   <= dump_s;
  gap_mask  <= gap_s;
  led       <= led_r;
  led_rgb_r <= rgb_r;
  done      <= done_r;
end architecture;
