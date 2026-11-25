-- audio_pwm: the synthesiser and its 1-bit PWM (architecture §6, ruling R57).
--
-- Starting point: the course tone.vhd (Lab 5), a 16-bit phase accumulator stepped at
-- the sample rate whose top two bits pick the quadrant of a folded triangle.
-- What changed: 20-bit accumulators with per-voice 16-bit increments from a generated
-- package (src/audio_pkg.vhd); square waves from the top phase bit besides the
-- triangle; eight voices (two horn squares F#4 and B4, overspeed warble, power-cut
-- pip, one-shot gap blip / calibration chirp, LFSR hiss, jingle melody, jingle bass
-- triangle) with envelopes, sequencers and a three-jingle step ROM; event latches;
-- a mixer; a 10-bit PWM output instead of the I2S DAC of the lab's siren.
-- Drafted with generative AI (Claude Opus, Stage 4 coder session).
--
-- Twin: tools/densha/audio.py, which this file follows statement for statement.
-- One sample period is TICK_CYCLES cycles (1,024: FS = 39,062.5 Hz), counted by cnt:
--   cnt = 0        CONTROL: levels read, pending events taken; jingle start or stop;
--                  horn and hiss envelopes; sequencer clears; one-shot restart;
--                  LFSR step; bias ramp
--   cnt = 1..OSF   OSCILLATE: the four warning/melody squares are oversampled: their
--                  23-bit phases step OSF = 8 times per sample and +amp or -amp is
--                  summed each time (a box average over the sample period, so a
--                  square's harmonics above Nyquist alias far less); at cnt = 1 also
--                  the two horn phases and the bass phase (20 bits, once per sample)
--   cnt = OSF + 1  MIX: the voices; while the horn's envelope is above zero the three
--                  warning voices are muted: the overspeed warble, the power-cut pip
--                  and the gap-blip / calibration-chirp one-shot (ruling R62); the
--                  hiss and the jingle are not; a two-tap
--                  average of this and the last mix (a gentle low-pass that takes the
--                  remaining aliases near Nyquist down); plus the bias -> nxt.
--                  ADVANCE: sequencers, one-shot, jingle steps, melody envelope
--   cnt = TICK - 1 smp_out <= nxt; the next period plays it: aud_bit = '1' for the
--                  first smp_out cycles, or the whole period when smp_out = 1,023
--                  (the reset value: the pin released). Peak amplitudes sum to AMP_SUM = 503 of 511
--                  (asserted below), so the mix cannot clip; no multiplier anywhere.
-- Anti-pop (ruling R62): AUD_PWM is open-drain with a pull-up, so before
-- configuration and whenever released the filter input sits at full scale. In reset
-- aud_bit is '1' (released) and the sample is 1,023; after reset the bias ramps DOWN
-- from 1,023 to 512 in 1-LSB steps every BIAS_STEP = 4 samples (2,044 samples,
-- 52.3 ms), and the voices stay muted until it arrives, so no reset steps the filter.
-- Hiss: a 23-bit Galois LFSR, x^23 + x^18 + 1 (period 8,388,607 samples, 215 s).
-- Events (gap_blip, ok_chirp, jingle_go) are edge-detected every cycle and held
-- pending until the next cnt = 0, so a pulse of any length counts once.
-- aud_bit is a logic level only ('0' or '1'); densha_top makes the open-drain pin.
-- Phase accumulators wrap by design (unsigned modular add); nothing else wraps.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_pkg.all;
use work.audio_pkg.all;

entity audio_pwm is
  generic (
    TICK_CYCLES : positive := 1024     -- cycles per sample; shorter only in testbenches
  );
  port (
    clk     : in  std_logic;
    rst     : in  std_logic;
    snd     : in  snd_t;
    aud_bit : out std_logic
  );
end entity;

architecture rtl of audio_pwm is
  constant N_STEPS : natural := STEP_DUR'length;

  subtype ph_t  is unsigned(PH_BITS - 1 downto 0);     -- 20-bit phase
  subtype pho_t is unsigned(PHO_BITS - 1 downto 0);    -- 23-bit oversampled phase
  type pho_arr is array (0 to 3) of pho_t;             -- overspeed, power cut, one-shot, melody
  subtype acc_i is integer range -2048 to 2047;        -- sum of OSF values of +-80
  type acc_arr is array (0 to 3) of acc_i;
  subtype mix_i is integer range -1023 to 1023;        -- voice sum, |.| <= AMP_SUM

  signal cnt     : integer range 0 to TICK_CYCLES - 1 := 0;
  signal smp_out : unsigned(PWM_BITS - 1 downto 0) := (others => '1');
  signal aud_r   : std_logic := '1';
  signal ev_q    : std_logic_vector(2 downto 0) := (others => '0');   -- go, chirp, blip
  signal pend    : std_logic_vector(2 downto 0) := (others => '0');

  function tri(ph : ph_t) return integer is
    variable q : natural range 0 to 3;
    variable idx, m : natural range 0 to 1023;
  begin
    q := to_integer(ph(PH_BITS - 1 downto PH_BITS - 2));
    idx := to_integer(ph(PH_BITS - 3 downto PH_BITS - 12));
    if q = 0 or q = 2 then
      m := idx;
    else
      m := 1023 - idx;
    end if;
    if q >= 2 then
      return -to_integer(shift_right(to_unsigned(m, 10), BASS_SHIFT));
    end if;
    return to_integer(shift_right(to_unsigned(m, 10), BASS_SHIFT));
  end function;

  -- arithmetic shift right (floor), the twin's >>
  function asr(x : integer; bits, sh : natural) return integer is
  begin
    return to_integer(shift_right(to_signed(x, bits), sh));
  end function;
begin
  assert AMP_SUM = 2 * HORN_AMP + OS_AMP + PC_AMP + X1_AMP + HISS_AMP + MEL_AMP + BASS_AMP
    and AMP_SUM < BIAS
    report "audio_pwm: peak amplitudes must sum below the bias" severity failure;
  assert OSF * MEL_AMP <= 2047 and OSF = 2 ** OSF_LOG2
    report "audio_pwm: oversampled sum does not fit its accumulator" severity failure;
  assert BIAS_START = 2 ** PWM_BITS - 1 and BIAS + AMP_SUM < BIAS_START
    report "audio_pwm: the mix must never reach 1,023, which means released" severity failure;
  assert TICK_CYCLES >= OSF + 3 and TICK_CYCLES <= 2 ** PWM_BITS
    report "audio_pwm: TICK_CYCLES must be OSF + 3 .. 1024" severity failure;

  process (clk)
    -- horn
    variable henv : integer range 0 to HORN_AMP := 0;
    variable hpre : integer range 0 to 15 := 0;
    variable hph0, hph1 : ph_t := (others => '0');
    -- hiss
    variable nenv : integer range 0 to HISS_AMP := 0;
    variable npre : integer range 0 to 255 := 0;
    variable e_q  : std_logic := '0';
    variable lfsr : unsigned(LFSR_BITS - 1 downto 0) := to_unsigned(LFSR_SEED, LFSR_BITS);
    -- warnings
    variable os_lv, pc_lv : std_logic := '0';
    variable oseq, pseq : unsigned(SEQ_BITS - 1 downto 0) := (others => '0');
    variable xact, xkind : std_logic := '0';
    variable xcnt : integer range 0 to CHIRP_LEN := 0;
    variable xinc : integer range 0 to 2 ** INC_BITS - 1 := 0;
    -- jingle
    variable jact : std_logic := '0';
    variable jstep : integer range 0 to N_STEPS - 1 := 0;
    variable tleft : integer range 0 to 31 := 0;
    variable tpre : integer range 0 to JTICK - 1 := 0;
    variable menv : integer range 0 to MEL_AMP := 0;
    variable mpre : integer range 0 to 63 := 0;
    variable bph : ph_t := (others => '0');
    variable binc : integer range 0 to 2 ** INC_BITS - 1 := 0;
    variable bon : std_logic := '0';
    -- oscillators and mix
    variable ph : pho_arr := (others => (others => '0'));
    variable acc : acc_arr := (others => 0);
    variable tot_q : mix_i := 0;
    variable bias_v : integer range BIAS to BIAS_START := BIAS_START;
    variable bpre : integer range 0 to 3 := 0;
    variable nxt : integer range 0 to 2 ** PWM_BITS - 1 := BIAS_START;
    -- per-cycle temporaries
    variable rise, ev : std_logic_vector(2 downto 0);
    variable lsb, want, old_msb : std_logic;
    variable bnote, mnote : natural range 0 to 31;
    variable inc, amp : integer;
    variable v : acc_arr;
    variable tot : integer range -2047 to 2047;
    variable horn, noise, bass : integer range -255 to 255;

    -- one envelope step toward lim (the twin's _ramp)
    procedure ramp(variable env : inout integer; variable pre : inout integer;
                   period : positive; up : boolean; lim : integer) is
    begin
      if (up and env < lim) or (not up and env > lim) then
        if pre + 1 >= period then
          if up then env := env + 1; else env := env - 1; end if;
          pre := 0;
        else
          pre := pre + 1;
        end if;
      else
        pre := 0;
      end if;
    end procedure;

    procedure start_note is
    begin
      tleft := STEP_DUR(jstep);
      tpre := 0;
      menv := MEL_AMP;
      mpre := 0;
      ph(3) := (others => '0');
    end procedure;

    -- the oversampled squares' increment and amplitude for this sample
    procedure osc_param(k : natural; variable i : out integer; variable a : out integer) is
    begin
      case k is
        when 0 =>
          i := OS_INC(to_integer(oseq(OS_HALF_LOG2 downto OS_HALF_LOG2)));
          if os_lv = '1' then a := OS_AMP; else a := 0; end if;
        when 1 =>
          i := PC_INC;
          if pc_lv = '1' and to_integer(pseq) < PC_ON then a := PC_AMP; else a := 0; end if;
        when 2 =>
          i := xinc;
          if xact = '1' then a := X1_AMP; else a := 0; end if;
        when others =>
          if jact = '1' then i := NOTE_INC(mnote); else i := 0; end if;
          if jact = '1' and mnote /= 0 then a := menv; else a := 0; end if;
      end case;
    end procedure;
  begin
    if rising_edge(clk) then
      if rst = '1' then
        henv := 0; hpre := 0; hph0 := (others => '0'); hph1 := (others => '0');
        nenv := 0; npre := 0; e_q := '0'; lfsr := to_unsigned(LFSR_SEED, LFSR_BITS);
        os_lv := '0'; pc_lv := '0'; oseq := (others => '0'); pseq := (others => '0');
        xact := '0'; xkind := '0'; xcnt := 0; xinc := 0;
        jact := '0'; jstep := 0; tleft := 0; tpre := 0; menv := 0; mpre := 0;
        bph := (others => '0'); binc := 0; bon := '0';
        ph := (others => (others => '0')); acc := (others => 0);
        tot_q := 0; bias_v := BIAS_START; bpre := 0; nxt := BIAS_START;
        cnt <= 0;
        smp_out <= to_unsigned(BIAS_START, PWM_BITS);   -- 1,023: released
        aud_r <= '1';
        ev_q <= (others => '0');
        pend <= (others => '0');
      else
        rise := (snd.jingle_go & snd.ok_chirp & snd.gap_blip) and not ev_q;
        ev_q <= snd.jingle_go & snd.ok_chirp & snd.gap_blip;

        if cnt = 0 then
          ---------------------------------------------------------------- CONTROL
          ev := pend or rise;
          pend <= (others => '0');
          if ev(2) = '1' then
            if snd.jingle = J_NONE then
              jact := '0';
            else
              jact := '1';
              jstep := JSTART(jingle_t'pos(snd.jingle));
              start_note;
            end if;
          end if;
          if snd.horn = '1' then
            ramp(henv, hpre, HORN_ATK, true, HORN_AMP);
          else
            ramp(henv, hpre, HORN_REL, false, 0);
          end if;
          if snd.emg_hiss = '1' and e_q = '0' then
            nenv := HISS_AMP;
            npre := 0;
          elsif snd.emg_hiss = '1' then
            ramp(nenv, npre, HISS_DEC, false, HISS_SUS);
          else
            ramp(nenv, npre, HISS_REL, false, 0);
          end if;
          e_q := snd.emg_hiss;
          os_lv := snd.overspeed;
          if snd.overspeed = '0' then
            oseq := (others => '0');
          end if;
          pc_lv := snd.power_cut;
          if snd.power_cut = '0' then
            pseq := (others => '0');
          end if;
          if ev(1) = '1' then
            xact := '1'; xkind := '1'; xcnt := 0; xinc := CHIRP_INC0;
          elsif ev(0) = '1' then
            xact := '1'; xkind := '0'; xcnt := 0; xinc := BLIP_INC;
          end if;
          lsb := lfsr(0);
          lfsr := shift_right(lfsr, 1);
          if lsb = '1' then
            lfsr := lfsr xor to_unsigned(LFSR_TAPS, LFSR_BITS);
          end if;
          if bias_v > BIAS then
            ramp(bias_v, bpre, BIAS_STEP, false, BIAS);
          end if;
        else
          pend <= pend or rise;
          if cnt <= OSF then
            -------------------------------------------------------------- OSCILLATE
            if cnt = 1 then
              hph0 := hph0 + to_unsigned(HORN_INC(0), PH_BITS);      -- wraps by design
              hph1 := hph1 + to_unsigned(HORN_INC(1), PH_BITS);
              bnote := STEP_BASS(jstep);
              if jact = '1' and bnote /= 0 then want := '1'; else want := '0'; end if;
              if want = '1' then
                binc := NOTE_INC(bnote);
              end if;
              old_msb := bph(PH_BITS - 1);
              bph := bph + to_unsigned(binc, PH_BITS);
              if bph(PH_BITS - 1) /= old_msb then
                bon := want;                  -- on and off only at a zero crossing
              end if;
              acc := (others => 0);
            end if;
            mnote := STEP_MEL(jstep);
            for k in 0 to 3 loop
              osc_param(k, inc, amp);
              ph(k) := ph(k) + to_unsigned(inc, PHO_BITS);           -- wraps by design
              if ph(k)(PHO_BITS - 1) = '1' then
                acc(k) := acc(k) + amp;
              else
                acc(k) := acc(k) - amp;
              end if;
            end loop;
          elsif cnt = OSF + 1 then
            -------------------------------------------------------------- MIX
            for k in 0 to 3 loop
              v(k) := asr(acc(k), 12, OSF_LOG2);
            end loop;
            if hph0(PH_BITS - 1) = '1' then horn := henv; else horn := -henv; end if;
            if hph1(PH_BITS - 1) = '1' then horn := horn + henv; else horn := horn - henv; end if;
            if lfsr(0) = '1' then noise := nenv; else noise := -nenv; end if;
            if bon = '1' then bass := tri(bph); else bass := 0; end if;
            tot := horn + v(3) + bass + noise;
            if henv = 0 then                  -- the horn mutes the warning voices
              tot := tot + v(0) + v(1) + v(2);
            end if;
            if bias_v = BIAS then
              nxt := BIAS + asr(tot + tot_q, 12, 1);
            else
              nxt := bias_v;
            end if;
            tot_q := tot;
            -------------------------------------------------------------- ADVANCE
            if os_lv = '1' then
              oseq := oseq + 1;               -- 13-bit sequencer, wraps by design
            end if;
            if pc_lv = '1' then
              pseq := pseq + 1;
            end if;
            if xact = '1' then
              xcnt := xcnt + 1;
              if xkind = '1' then
                xinc := xinc + CHIRP_DINC;
              end if;
              if (xkind = '1' and xcnt = CHIRP_LEN) or (xkind = '0' and xcnt = BLIP_LEN) then
                xact := '0';
              end if;
            end if;
            if jact = '1' then
              ramp(menv, mpre, MEL_DEC, false, MEL_SUS);
              if tpre = JTICK - 1 then
                tpre := 0;
                tleft := tleft - 1;
                if tleft = 0 then
                  if STEP_LAST(jstep) = 1 then
                    jact := '0';
                  else
                    jstep := jstep + 1;
                    start_note;
                  end if;
                end if;
              else
                tpre := tpre + 1;
              end if;
            end if;
          end if;
        end if;

        if cnt = TICK_CYCLES - 1 then
          smp_out <= to_unsigned(nxt, PWM_BITS);
          cnt <= 0;
        else
          cnt <= cnt + 1;
        end if;
        if cnt < to_integer(smp_out) or smp_out = BIAS_START then
          aud_r <= '1';
        else
          aud_r <= '0';
        end if;
      end if;
    end if;
  end process;

  aud_bit <= aud_r;
end architecture;
