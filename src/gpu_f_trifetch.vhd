-- gpu_trifetch: the triangle records of one instance, fetched and classified one a
-- cycle into an 8-deep queue (architecture §7b; ruling R59).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Equals the head of engine.draw_instances' triangle loop: the record (indices in the
-- mirror order (i0, i2, i1)), skipped when a vertex is outside the formats, when none
-- is in front of the near plane, or when a line triangle is not wholly in front; to be
-- clipped when one or two are in front; the shade of the mirror side, darkened by
-- PATCH_DARK[tone][patch] for a grass patch and held at 0. Boundary: the queue head
-- (head, head_v) in record order; pop takes it.
--
-- go starts the instance's records (after every flag of its vertices is written).
-- A record is read when the queue and the reads in flight hold fewer than 8; its word
-- arrives 4 cycles after the read is decided, the flags (ok, front) of its three vertices are read from
-- the flag array the same cycle and it is classified into the queue. So a run of
-- skipped records is consumed one a cycle without a gap, and the sequencer always
-- finds the next record classified when it asks. last_v: no record is left.
-- The flag reads are asynchronous (distributed RAM): ROM word, three flag reads and
-- the classification sit between the ROM's output register and the queue register.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity gpu_trifetch is
  generic (G_FLAT : boolean := false);
  port (
    clk    : in  std_logic;
    go     : in  std_logic;
    model  : in  unsigned(G_MODEL_ID_BITS - 1 downto 0);
    mirror : in  std_logic;
    tone   : in  unsigned(1 downto 0);
    -- the flag array: three read ports
    fa0, fa1, fa2 : out unsigned(8 downto 0) := (others => '0');
    fd0, fd1, fd2 : in  std_logic_vector(1 downto 0);       -- (ok, front)
    head   : out tri_t;
    head_v : out std_logic;
    pop    : in  std_logic;
    last_v : out std_logic                                   -- every record handed out
  );
end entity;

architecture rtl of gpu_trifetch is
  constant DEPTH : natural := 8;
  type q_t is array (0 to DEPTH - 1) of triw_t;
  signal q : q_t := (others => (others => '0'));
  attribute ram_style : string;
  attribute ram_style of q : signal is "distributed";
  signal rp, wp : natural range 0 to DEPTH - 1 := 0;
  signal cnt : natural range 0 to DEPTH := 0;              -- in the queue
  signal infl : natural range 0 to 4 := 0;                 -- reads in flight
  signal nxt, nt : natural range 0 to 255 := 0;            -- next record, records
  signal tbase : unsigned(9 downto 0) := (others => '0');
  signal r_re : std_logic := '0';
  signal r_a : unsigned(9 downto 0) := (others => '0');
  signal r_d : std_logic_vector(47 downto 0) := (others => '0');
  signal vld : std_logic_vector(1 to 4) := (others => '0');
  signal mir : std_logic := '0';
  signal tn : unsigned(1 downto 0) := (others => '0');
  signal active : std_logic := '0';
  signal handed : natural range 0 to 255 := 0;
  signal i0, i1, i2 : unsigned(8 downto 0) := (others => '0');
begin
  u_rom : entity work.gpu_mem_mtri generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => r_re, ra0 => r_a, rd0 => r_d);

  -- the record arriving this cycle, in the mirror order
  i0 <= unsigned(r_d(47 downto 39));
  i1 <= unsigned(r_d(29 downto 21)) when mir = '1' else unsigned(r_d(38 downto 30));
  i2 <= unsigned(r_d(38 downto 30)) when mir = '1' else unsigned(r_d(29 downto 21));
  fa0 <= i0; fa1 <= i1; fa2 <= i2;

  head <= tri_unpack(q(rp));
  head_v <= '1' when cnt > 0 else '0';
  last_v <= '1' when active = '0' or (handed = nt) else '0';

  process (clk)
    variable t : tri_t;
    variable fr : natural range 0 to 3;
    variable sh, pd : integer;
    variable fl : unsigned(3 downto 0);
    variable c, f : natural range 0 to DEPTH + 3;
    variable issue : boolean;
  begin
    if rising_edge(clk) then
      r_re <= '0';
      c := cnt;
      f := infl;
      if go = '1' then
        tbase <= to_unsigned(G_MREC_TBASE(to_integer(model)), 10);
        nt <= G_MREC_NT(to_integer(model));
        nxt <= 0;
        handed <= 0;
        mir <= mirror;
        tn <= tone;
        active <= '1';
        c := 0; f := 0;
        rp <= 0; wp <= 0;
        vld <= (others => '0');
      else
        -- classify the record the ROM gives now
        if vld(4) = '1' then
          fl := unsigned(r_d(6 downto 3));
          t.idx := i0 & i1 & i2;
          t.tex := unsigned(r_d(20 downto 15));
          t.flags := fl;
          if mir = '1' then sh := to_integer(unsigned(r_d(10 downto 7)));
          else sh := to_integer(unsigned(r_d(14 downto 11))); end if;
          pd := to_integer(unsigned(r_d(2 downto 0)));
          if pd /= 0 then
            sh := sh - G_PATCH_DARK(to_integer(tn), pd);
            if sh < 0 then sh := 0; end if;
          end if;
          t.shade := to_unsigned(sh, 4);
          fr := 0;
          if fd0(0) = '1' then fr := fr + 1; end if;
          if fd1(0) = '1' then fr := fr + 1; end if;
          if fd2(0) = '1' then fr := fr + 1; end if;
          t.skip := '0';
          if fd0(1) = '0' or fd1(1) = '0' or fd2(1) = '0' then t.skip := '1'; end if;
          if fr = 0 or (fr < 3 and fl(2) = '1') then t.skip := '1'; end if;   -- FLAG_LINE = 4
          if fr < 3 then t.clip := '1'; else t.clip := '0'; end if;
          q(wp) <= tri_pack(t);
          if wp = DEPTH - 1 then wp <= 0; else wp <= wp + 1; end if;
          c := c + 1;
          f := f - 1;
        end if;
        if pop = '1' and cnt > 0 then
          if rp = DEPTH - 1 then rp <= 0; else rp <= rp + 1; end if;
          c := c - 1;
          handed <= handed + 1;
        end if;
        -- issue the next read while there is room
        issue := active = '1' and nxt < nt and cnt + infl < DEPTH;
        if issue then
          r_re <= '1';
          r_a <= tbase + nxt;
          nxt <= nxt + 1;
          f := f + 1;
        end if;
        if issue then vld <= '1' & vld(1 to 3); else vld <= '0' & vld(1 to 3); end if;
      end if;
      cnt <= c;
      infl <= f;
    end if;
  end process;
end architecture;
